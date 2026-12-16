from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from advertising_support.models import (
    AdvertisingSupportRule,
)

from advertising_support.services.availability import (
    get_available_products,
)

from advertising_support.services.quantity import (
    SelectedProduct,
    calculate_quantity_support,
)

from advertising_support.services.amount import (
    calculate_amount_support,
)

from advertising_support.services.compensation import (
    calculate_available_compensation,
    limit_support_by_compensation,
    distribute_compensation,
)

from catalog.services.pricing import (
    get_currency_rate,
    money,
)

from sales.models import Order

from sales.services.order_1c_payload import (
    prepare_order_rows,
)


ZERO = Decimal("0.00")


class AdvertisingSupportError(Exception):
    """Ошибка расчёта рекламной поддержки."""


@dataclass(frozen=True)
class RuleResult:

    rule: AdvertisingSupportRule
    source_quantity: Decimal
    source_amount: Decimal
    items: tuple[SelectedProduct, ...] = ()

    required_quantity: int | None = None
    budget: Decimal | None = None

    requested_compensation: Decimal = ZERO

    deductions: dict[int, Decimal] = field(
        default_factory=dict
    )

    @property
    def selected_quantity(self) -> int:
        return sum(
            item.quantity
            for item in self.items
        )

    @property
    def base_amount(self) -> Decimal:
        return money(
            sum(
                (
                    item.base_amount
                    for item in self.items
                ),
                ZERO,
            )
        )

    @property
    def compensation_amount(self) -> Decimal:
        return money(
            sum(
                self.deductions.values(),
                ZERO,
            )
        )

    @property
    def missing_quantity(self) -> int | None:

        if self.required_quantity is None:
            return None

        return max(
            0,
            self.required_quantity
            - self.selected_quantity,
        )

    @property
    def remaining_budget(self) -> Decimal | None:

        if self.budget is None:
            return None

        return money(
            self.budget - self.base_amount
        )


@dataclass(frozen=True)
class PreviewResult:

    order_id: str
    is_enabled: bool
    base_amount: Decimal

    currency_rate: Decimal | None = None
    currency_rate_date: str | None = None

    rules: tuple[RuleResult, ...] = ()

    deductions: dict[int, Decimal] = field(
        default_factory=dict
    )

    @property
    def support_amount(self) -> Decimal:
        return money(
            sum(
                (
                    result.base_amount
                    for result in self.rules
                ),
                ZERO,
            )
        )

    @property
    def compensation_amount(self) -> Decimal:
        return money(
            sum(
                self.deductions.values(),
                ZERO,
            )
        )

    @property
    def selected_quantity(self) -> int:
        return sum(
            result.selected_quantity
            for result in self.rules
        )

    @property
    def items(self) -> tuple[SelectedProduct, ...]:
        return tuple(
            item
            for result in self.rules
            for item in result.items
        )


class AdvertisingSupportEngine:

    @staticmethod
    def preview(order: Order) -> PreviewResult:

        order_amount = money(order.amount)

        # =============================================
        # 1. Проверяем настройку клиента
        # =============================================

        if not order.customer_id:
            raise AdvertisingSupportError(
                "В заказе не указан контрагент."
            )

        if not order.customer.calculate_advertising_support:

            return PreviewResult(
                order_id=str(order.pk),
                is_enabled=False,
                base_amount=order_amount,
            )

        # =============================================
        # 2. Подготавливаем строки заказа
        # =============================================

        rows, django_total = prepare_order_rows(order)

        if django_total != order_amount:
            raise AdvertisingSupportError(
                "Сумма строк не соответствует "
                "итоговой сумме заказа."
            )

        prepared_total = money(
            sum(
                (
                    row["final_amount"]
                    for row in rows
                ),
                ZERO,
            )
        )

        if prepared_total != order_amount:
            raise AdvertisingSupportError(
                "Нарушена сумма заказа после "
                "компенсации промоподарков."
            )

        paid_rows = [
            row
            for row in rows
            if not row["is_gift"]
        ]

        # Суммы после компенсации промоподарков.

        remaining_paid_amounts = {
            row["index"]: row["final_amount"]
            for row in paid_rows
        }

        # =============================================
        # 3. Определяем бренды в заказе
        # =============================================

        brand_ids = {
            row["item"].product.brand_id
            for row in paid_rows
            if row["item"].product.brand_id
        }

        rules = list(
            AdvertisingSupportRule.objects.filter(
                is_active=True,
                brand_id__in=brand_ids,
            )
            .select_related(
                "brand",
                "target_product",
            )
            .order_by(
                "priority",
                "id",
            )
        )

        if not rules:

            return PreviewResult(
                order_id=str(order.pk),
                is_enabled=True,
                base_amount=order_amount,
            )

        # =============================================
        # 4. Получаем актуальный курс
        # =============================================

        rate_row = get_currency_rate("YE")

        currency_rate = Decimal(
            str(rate_row.rate)
        )

        allocated_quantities = defaultdict(int)

        total_deductions = defaultdict(
            lambda: ZERO
        )

        rule_results = []

        # =============================================
        # 5. Последовательно обрабатываем правила
        # =============================================

        for rule in rules:

            source_categories = set(
                rule.source_categories
            )

            source_rows = [
                row
                for row in paid_rows
                if (
                    row["item"].product.brand_id
                    == rule.brand_id
                )
                and (
                    row["item"].product.category
                    in source_categories
                )
            ]

            if not source_rows:
                continue

            source_quantity = sum(
                (
                    row["quantity"]
                    for row in source_rows
                ),
                ZERO,
            )

            # Исходная сумма после клиентских скидок,
            # но до технической компенсации подарков.

            source_amount = money(
                sum(
                    (
                        row["original_amount"]
                        for row in source_rows
                    ),
                    ZERO,
                )
            )

            # =========================================
            # 6. Получаем доступную рекламную продукцию
            # =========================================

            products = get_available_products(
                order=order,
                rule=rule,
                currency_rate=currency_rate,
                allocated_quantities=allocated_quantities,
            )

            required_quantity = None
            budget = None

            # =========================================
            # 7. Выполняем подбор
            # =========================================

            if (
                rule.calculation_type
                == AdvertisingSupportRule.CALCULATION_QUANTITY
            ):

                selection = calculate_quantity_support(
                    rule=rule,
                    source_quantity=source_quantity,
                    products=products,
                )

                required_quantity = (
                    selection.required_quantity
                )

            elif (
                rule.calculation_type
                == AdvertisingSupportRule.CALCULATION_AMOUNT
            ):

                selection = calculate_amount_support(
                    rule=rule,
                    source_amount=source_amount,
                    products=products,
                )

                budget = selection.budget

            else:

                raise AdvertisingSupportError(
                    f"Неизвестный тип расчёта: {rule.name}"
                )

            # =========================================
            # 8. Проверяем доступную компенсацию
            # =========================================

            eligible_paid_amounts = {
                row["index"]: remaining_paid_amounts[
                    row["index"]
                ]
                for row in paid_rows
                if (
                    row["item"].product.brand_id
                    == rule.brand_id
                )
            }

            available_amount = (
                calculate_available_compensation(
                    paid_amounts=eligible_paid_amounts,
                )
            )

            compensation = (
                limit_support_by_compensation(
                    rule=rule,
                    items=selection.items,
                    available_amount=available_amount,
                )
            )

            deductions = distribute_compensation(
                paid_amounts=eligible_paid_amounts,
                compensation_amount=(
                    compensation.compensation_amount
                ),
            )

            # =========================================
            # 9. Учитываем результат текущего правила
            # =========================================

            for line_id, deduction in deductions.items():

                remaining_paid_amounts[line_id] -= deduction

                total_deductions[line_id] += deduction

            for item in compensation.items:

                allocated_quantities[
                    item.product_id
                ] += item.quantity

            rule_results.append(
                RuleResult(
                    rule=rule,
                    source_quantity=source_quantity,
                    source_amount=source_amount,
                    items=compensation.items,
                    required_quantity=required_quantity,
                    budget=budget,
                    requested_compensation=(
                        compensation.requested_amount
                    ),
                    deductions=deductions,
                )
            )

        # =============================================
        # 10. Формируем результат
        # =============================================

        result = PreviewResult(
            order_id=str(order.pk),
            is_enabled=True,
            base_amount=order_amount,
            currency_rate=currency_rate,
            currency_rate_date=(
                rate_row.valid_from.isoformat()
            ),
            rules=tuple(rule_results),
            deductions=dict(total_deductions),
        )

        # =============================================
        # 11. Контролируем неизменность суммы заказа
        # =============================================

        advertising_amount = money(
            sum(
                (
                    item.final_amount(
                        rule_result.rule.discount_percent
                    )
                    for rule_result in result.rules
                    for item in rule_result.items
                ),
                ZERO,
            )
        )

        final_total = money(
            prepared_total
            - result.compensation_amount
            + advertising_amount
        )

        if final_total != order_amount:

            raise AdvertisingSupportError(
                f"Нарушена итоговая сумма заказа: "
                f"{order_amount} != {final_total}"
            )

        return result