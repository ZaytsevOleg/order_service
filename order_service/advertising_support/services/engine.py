from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from django.db import transaction

from advertising_support.models import (
    AdvertisingSupportRule,
    AdvertisingSupportCalculation,
    AdvertisingSupportItem,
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

    @staticmethod
    @transaction.atomic
    def calculate_once(
        order: Order,
    ) -> AdvertisingSupportCalculation:
        """
        Рассчитывает рекламную поддержку один раз.

        При повторном вызове возвращает ранее
        сохранённый результат без перерасчёта.
        """

        # 1. Блокируем заказ на время расчёта.

        order = Order.objects.select_for_update().get(
            pk=order.pk
        )

        # 2. Проверяем наличие сохранённого расчёта.

        existing = (
            AdvertisingSupportCalculation.objects
            .filter(order=order)
            .first()
        )

        if existing is not None:

            current_snapshot = (
                AdvertisingSupportEngine
                .get_order_snapshot(order)
            )

            saved_snapshot = (
                existing.calculation_details.get(
                    "order_snapshot"
                )
            )

            if current_snapshot != saved_snapshot:
                raise AdvertisingSupportError(
                    "Заказ изменился после расчёта "
                    "рекламной поддержки."
                )

            return existing

        # Не рассчитываем поддержку для заказов,
        # которые уже были созданы в 1С.

        if order.one_c_order_id:
            raise AdvertisingSupportError(
                "Заказ уже создан в 1С."
            )

        # 3. Фиксируем исходное состояние заказа.

        order_snapshot = (
            AdvertisingSupportEngine
            .get_order_snapshot(order)
        )

        # 4. Выполняем расчёт.

        result = AdvertisingSupportEngine.preview(order)

        # 5. Подготавливаем детализацию правил.

        rules_details = []

        for rule_result in result.rules:

            rule = rule_result.rule

            rules_details.append({
                "rule_id": rule.pk,
                "rule_name": rule.name,
                "brand_id": str(rule.brand_id),
                "support_type": rule.support_type,
                "calculation_type": rule.calculation_type,
                "source_categories": rule.source_categories,
                "quantity_multiplier": str(
                    rule.quantity_multiplier
                ),
                "amount_percent": str(
                    rule.amount_percent
                ),
                "allowed_quantities": rule.allowed_quantities,
                "quantity_multiple": rule.quantity_multiple,
                "discount_percent": str(
                    rule.discount_percent
                ),
                "target_category": rule.target_category,
                "target_product_id": (
                    str(rule.target_product_id)
                    if rule.target_product_id
                    else None
                ),
                "source_quantity": str(
                    rule_result.source_quantity
                ),
                "source_amount": str(
                    rule_result.source_amount
                ),
                "required_quantity": (
                    rule_result.required_quantity
                ),
                "selected_quantity": (
                    rule_result.selected_quantity
                ),
                "missing_quantity": (
                    rule_result.missing_quantity
                ),
                "budget": (
                    str(rule_result.budget)
                    if rule_result.budget is not None
                    else None
                ),
                "remaining_budget": (
                    str(rule_result.remaining_budget)
                    if rule_result.remaining_budget is not None
                    else None
                ),
                "base_amount": str(
                    rule_result.base_amount
                ),
                "requested_compensation": str(
                    rule_result.requested_compensation
                ),
                "compensation_amount": str(
                    rule_result.compensation_amount
                ),
                "deductions": {
                    str(key): str(value)
                    for key, value
                    in rule_result.deductions.items()
                },
            })

        # 6. Сохраняем заголовок расчёта.

        calculation = (
            AdvertisingSupportCalculation.objects.create(
                order=order,
                is_enabled=result.is_enabled,
                base_amount=result.base_amount,
                support_amount=result.support_amount,
                compensation_amount=(
                    result.compensation_amount
                ),
                calculation_details={
                    "version": 1,
                    "order_snapshot": order_snapshot,
                    "currency_rate": (
                        str(result.currency_rate)
                        if result.currency_rate is not None
                        else None
                    ),
                    "currency_rate_date": (
                        result.currency_rate_date
                    ),
                    "selected_quantity": (
                        result.selected_quantity
                    ),
                    "deductions": {
                        str(key): str(value)
                        for key, value
                        in result.deductions.items()
                    },
                    "rules": rules_details,
                },
            )
        )

        # 7. Подготавливаем товарные строки.

        support_items = []

        for rule_result in result.rules:

            rule = rule_result.rule

            for item in rule_result.items:

                discount = rule.discount_percent
                final_amount = item.final_amount(discount)

                if (
                    discount != discount.to_integral_value()
                    or not ZERO <= discount < Decimal("100")
                    or final_amount <= ZERO
                ):
                    raise AdvertisingSupportError(
                        "Недопустимая скидка или сумма "
                        "рекламной продукции: "
                        f"{item.product_id}"
                    )

                support_items.append(
                    AdvertisingSupportItem(
                        calculation=calculation,
                        rule=rule,
                        product=item.product,
                        support_type=rule.support_type,
                        quantity=item.quantity,
                        base_price=item.base_price,
                        base_amount=item.base_amount,
                        discount_percent=discount,
                        amount=final_amount,
                    )
                )

        # 8. Проверяем итоговые суммы.

        support_total = money(
            sum(
                (item.base_amount for item in support_items),
                ZERO,
            )
        )

        compensation_total = money(
            sum(
                (item.amount for item in support_items),
                ZERO,
            )
        )

        if support_total != result.support_amount:
            raise AdvertisingSupportError(
                "Не совпадает стоимость "
                "рекламной продукции."
            )

        if compensation_total != result.compensation_amount:
            raise AdvertisingSupportError(
                "Не совпадает сумма компенсации."
            )

        # 9. Сохраняем товарные строки.

        AdvertisingSupportItem.objects.bulk_create(
            support_items
        )

        # 10. Проверяем неизменность заказа.

        if (
            AdvertisingSupportEngine.get_order_snapshot(order)
            != order_snapshot
        ):
            raise AdvertisingSupportError(
                "Заказ изменился во время расчёта "
                "рекламной поддержки."
            )

        return calculation

    @staticmethod
    def get_order_snapshot(order: Order) -> dict:
        """
        Фиксирует состояние заказа, влияющее
        на расчёт рекламной поддержки.
        """

        order = Order.objects.get(pk=order.pk)

        rows, django_total = prepare_order_rows(order)

        return {
            "customer_id": str(order.customer_id),
            "contract_id": str(order.contract_id),
            "warehouse_id": str(order.warehouse_id),
            "price_type_id": str(order.price_type_id),
            "agreement_price_type_id": (
                str(order.contract.agreement.price_type_id)
                if order.contract_id
                and order.contract.agreement_id
                else None
            ),
            "amount": str(money(order.amount)),
            "django_total": str(django_total),
            "items": [
                {
                    "index": row["index"],
                    "item_id": str(row["item"].pk),
                    "line_number": row["item"].line_number,
                    "product_id": str(
                        row["item"].product_id
                    ),
                    "quantity": str(row["quantity"]),
                    "base_price": str(row["base_price"]),
                    "base_total": str(row["base_total"]),
                    "original_amount": str(
                        row["original_amount"]
                    ),
                    "final_amount": str(
                        row["final_amount"]
                    ),
                    "percent": str(row["percent"]),
                    "is_gift": row["is_gift"],
                }
                for row in rows
            ],
        }
