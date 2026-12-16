from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from advertising_support.models import (
    AdvertisingSupportRule,
)

from advertising_support.services.availability import (
    AvailableProduct,
)

from advertising_support.services.quantity import (
    SelectedProduct,
    get_allowed_quantities,
)

from catalog.services.pricing import money


ZERO = Decimal("0")
HUNDRED = Decimal("100")


class AmountCalculationError(Exception):
    """Ошибка стоимостного расчёта."""


@dataclass(frozen=True)
class AmountResult:
    """Результат подбора по бюджету."""

    budget: Decimal
    items: tuple[SelectedProduct, ...]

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
    def remaining_budget(self) -> Decimal:

        return money(
            max(
                ZERO,
                self.budget - self.base_amount,
            )
        )

    @property
    def utilization_percent(self) -> Decimal:

        if self.budget <= ZERO:
            return ZERO

        return money(
            self.base_amount
            / self.budget
            * HUNDRED
        )


def calculate_support_budget(
    *,
    source_amount: Decimal,
    rule: AdvertisingSupportRule,
) -> Decimal:
    """
    Рассчитывает бюджет рекламной поддержки
    на основании суммы основных товаров.
    """

    source_amount = Decimal(
        str(source_amount)
    )

    percent = Decimal(
        str(rule.amount_percent)
    )

    if source_amount < ZERO:
        raise AmountCalculationError(
            "Сумма основных товаров "
            "не может быть отрицательной."
        )

    if not ZERO < percent <= HUNDRED:
        raise AmountCalculationError(
            "Процент рекламной поддержки "
            "должен быть больше 0 и не больше 100."
        )

    return money(
        source_amount
        * percent
        / HUNDRED
    )


def allocate_samples_by_amount(
    *,
    budget: Decimal,
    products: list[AvailableProduct],
    allowed_quantities: list[int],
) -> AmountResult:
    """
    Подбирает пробники в рамках бюджета.

    Этапы:
    1. Максимальное разнообразие артикулов.
    2. Увеличение количества выбранных товаров.
    3. Использование оставшегося бюджета.
    """

    budget = money(budget)

    if budget <= ZERO or not products:
        return AmountResult(
            budget=budget,
            items=(),
        )

    allowed_quantities = sorted(
        set(allowed_quantities)
    )

    if (
        not allowed_quantities
        or any(
            type(q) is not int or q <= 0
            for q in allowed_quantities
        )
    ):
        raise AmountCalculationError(
            "Не заданы корректные "
            "допустимые количества."
        )

    min_quantity = allowed_quantities[0]

    # =================================================
    # 1. Отбираем подходящие товары
    # =================================================

    candidates = [
        product
        for product in products
        if (
            product.available_quantity
            >= min_quantity
            and product.price_rub > ZERO
        )
    ]

    candidates.sort(
        key=lambda product: (
            -product.available_quantity,
            product.product_id,
        )
    )

    selected: dict[str, SelectedProduct] = {}

    remaining = budget

    # =================================================
    # 2. Максимальное разнообразие
    # =================================================

    for product in candidates:

        amount = money(
            product.price_rub
            * min_quantity
        )

        if amount > remaining:
            continue

        selected[product.product_id] = (
            SelectedProduct(
                available_product=product,
                quantity=min_quantity,
            )
        )

        remaining = money(
            remaining - amount
        )

    # =================================================
    # 3. Постепенно увеличиваем количество
    # =================================================

    while remaining > ZERO:

        upgrades = []

        for item in selected.values():

            product = item.available_product

            possible_quantities = [
                quantity
                for quantity in allowed_quantities
                if (
                    item.quantity < quantity
                    <= product.available_quantity
                )
            ]

            if not possible_quantities:
                continue

            next_quantity = (
                possible_quantities[0]
            )

            additional_quantity = (
                next_quantity
                - item.quantity
            )

            additional_amount = money(
                product.price_rub
                * additional_quantity
            )

            if additional_amount > remaining:
                continue

            upgrades.append(
                (
                    item,
                    next_quantity,
                    additional_amount,
                )
            )

        if not upgrades:
            break

        # В первую очередь увеличиваем количество
        # у артикулов с наименьшим текущим количеством.
        #
        # При равенстве выбираем вариант,
        # наиболее полно использующий бюджет.

        upgrades.sort(
            key=lambda row: (
                row[0].quantity,
                -row[0].available_product.available_quantity,
                row[0].product_id,
            )
        )

        item, next_quantity, additional_amount = (
            upgrades[0]
        )

        selected[item.product_id] = (
            SelectedProduct(
                available_product=(
                    item.available_product
                ),
                quantity=next_quantity,
            )
        )

        remaining = money(
            remaining - additional_amount
        )

    # =================================================
    # 4. Формируем результат
    # =================================================

    items = tuple(
        sorted(
            selected.values(),
            key=lambda item: (
                item.product_id
            ),
        )
    )

    result = AmountResult(
        budget=budget,
        items=items,
    )

    if result.base_amount > budget:
        raise AmountCalculationError(
            "Превышен бюджет "
            "рекламной поддержки."
        )

    return result


def calculate_amount_support(
    *,
    rule: AdvertisingSupportRule,
    source_amount: Decimal,
    products: list[AvailableProduct],
) -> AmountResult:
    """
    Основная точка входа для стоимостных
    правил рекламной поддержки.
    """

    if (
        rule.calculation_type
        != AdvertisingSupportRule.CALCULATION_AMOUNT
    ):
        raise AmountCalculationError(
            f"Правило '{rule.name}' "
            "не является стоимостным."
        )

    if (
        rule.support_type
        != AdvertisingSupportRule.SUPPORT_SAMPLES
    ):
        raise AmountCalculationError(
            "Стоимостной подбор пока "
            "поддерживается только для пробников."
        )

    budget = calculate_support_budget(
        source_amount=source_amount,
        rule=rule,
    )

    return allocate_samples_by_amount(
        budget=budget,
        products=products,
        allowed_quantities=(
            get_allowed_quantities(rule)
        ),
    )