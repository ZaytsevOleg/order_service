from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR

from advertising_support.models import (
    AdvertisingSupportRule,
)

from advertising_support.services.availability import (
    AvailableProduct,
)

from catalog.services.pricing import (
    money,
    calculate_discount_amount,
)


ZERO = Decimal("0")


class QuantityCalculationError(Exception):
    """Ошибка расчёта рекламной продукции."""


@dataclass(frozen=True)
class SelectedProduct:
    """Подобранная рекламная продукция."""

    available_product: AvailableProduct
    quantity: int

    @property
    def product(self):
        return self.available_product.product

    @property
    def product_id(self) -> str:
        return self.available_product.product_id

    @property
    def base_price(self) -> Decimal:
        return self.available_product.price_rub

    @property
    def base_amount(self) -> Decimal:
        return money(
            self.base_price * self.quantity
        )

    def discount_amount(
        self,
        discount_percent: Decimal,
    ) -> Decimal:

        return calculate_discount_amount(
            self.base_amount,
            discount_percent,
        )

    def final_amount(
        self,
        discount_percent: Decimal,
    ) -> Decimal:

        return money(
            self.base_amount
            - self.discount_amount(
                discount_percent
            )
        )


@dataclass(frozen=True)
class QuantityResult:
    """Результат подбора по количеству."""

    required_quantity: int
    items: tuple[SelectedProduct, ...]

    @property
    def selected_quantity(self) -> int:
        return sum(
            item.quantity
            for item in self.items
        )

    @property
    def missing_quantity(self) -> int:
        return max(
            0,
            self.required_quantity
            - self.selected_quantity,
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
    def is_fully_satisfied(self) -> bool:
        return self.missing_quantity == 0


@dataclass(frozen=True)
class AllocationState:
    """
    Промежуточное состояние распределения.

    При одинаковом количестве предпочитаем:
    1. Больше разных артикулов.
    2. Более равномерное распределение.
    """

    items: tuple[SelectedProduct, ...]
    diversity: int
    squared_quantity: int

    @property
    def score(self) -> tuple[int, int]:
        return (
            self.diversity,
            -self.squared_quantity,
        )


def calculate_required_quantity(
    *,
    source_quantity: Decimal,
    rule: AdvertisingSupportRule,
) -> int:
    """
    Рассчитывает норматив рекламной поддержки.
    """

    source_quantity = Decimal(
        str(source_quantity)
    )

    multiplier = Decimal(
        str(rule.quantity_multiplier)
    )

    multiple = int(
        rule.quantity_multiple
    )

    if source_quantity < ZERO:
        raise QuantityCalculationError(
            "Количество основных товаров "
            "не может быть отрицательным."
        )

    if multiplier <= ZERO:
        raise QuantityCalculationError(
            "Коэффициент должен быть больше нуля."
        )

    if multiple <= 0:
        raise QuantityCalculationError(
            "Кратность должна быть больше нуля."
        )

    required = (
        source_quantity * multiplier
    )

    required = int(
        required.to_integral_value(
            rounding=ROUND_FLOOR
        )
    )

    # Округляем вниз до установленной кратности.

    return (
        required // multiple
    ) * multiple


def get_allowed_quantities(
    rule: AdvertisingSupportRule,
) -> list[int]:
    """
    Получает допустимые количества из правила.
    """

    raw_values = rule.allowed_quantities

    if not isinstance(raw_values, list):
        raise QuantityCalculationError(
            "Допустимые количества должны "
            "быть списком."
        )

    multiple = int(
        rule.quantity_multiple
    )

    if multiple <= 0:
        raise QuantityCalculationError(
            "Некорректная кратность."
        )

    values = []

    for value in raw_values:

        if type(value) is not int or value <= 0:
            raise QuantityCalculationError(
                "Допустимые количества должны "
                "быть положительными целыми числами."
            )

        if value % multiple != 0:
            raise QuantityCalculationError(
                f"Количество {value} "
                f"не соответствует кратности "
                f"{multiple}."
            )

        values.append(value)

    values = sorted(set(values))

    if not values:
        raise QuantityCalculationError(
            "Не заданы допустимые количества."
        )

    return values


def allocate_samples(
    *,
    required_quantity: int,
    products: list[AvailableProduct],
    allowed_quantities: list[int],
) -> QuantityResult:
    """
    Подбирает пробники по количеству.

    Приоритеты:
    - максимальное выполнение норматива;
    - максимальное разнообразие;
    - равномерное распределение.
    """

    if required_quantity <= 0 or not products:
        return QuantityResult(
            required_quantity=required_quantity,
            items=(),
        )

    products = sorted(
        products,
        key=lambda product: (
            -product.available_quantity,
            product.product_id,
        ),
    )

    states: dict[int, AllocationState] = {
        0: AllocationState(
            items=(),
            diversity=0,
            squared_quantity=0,
        )
    }

    for product in products:

        options = [
            quantity
            for quantity in allowed_quantities
            if (
                quantity
                <= product.available_quantity
                and quantity
                <= required_quantity
            )
        ]

        if not options:
            continue

        # Вариант, при котором текущий товар
        # не включается в рекламную поддержку.

        next_states = states.copy()

        for total, state in states.items():

            for quantity in options:

                new_total = total + quantity

                if new_total > required_quantity:
                    continue

                new_state = AllocationState(
                    items=state.items + (
                        SelectedProduct(
                            available_product=product,
                            quantity=quantity,
                        ),
                    ),
                    diversity=state.diversity + 1,
                    squared_quantity=(
                        state.squared_quantity
                        + quantity * quantity
                    ),
                )

                existing = next_states.get(
                    new_total
                )

                if (
                    existing is None
                    or new_state.score
                    > existing.score
                ):
                    next_states[
                        new_total
                    ] = new_state

        states = next_states

    best_quantity = max(states)

    best_state = states[
        best_quantity
    ]

    return QuantityResult(
        required_quantity=required_quantity,
        items=best_state.items,
    )


def allocate_bags(
    *,
    required_quantity: int,
    products: list[AvailableProduct],
    quantity_multiple: int = 1,
) -> QuantityResult:
    """
    Подбирает пакеты конкретного артикула.
    """

    if required_quantity <= 0 or not products:
        return QuantityResult(
            required_quantity=required_quantity,
            items=(),
        )

    if len(products) != 1:
        raise QuantityCalculationError(
            "Для пакетов должен быть указан "
            "один конкретный товар."
        )

    if quantity_multiple <= 0:
        raise QuantityCalculationError(
            "Некорректная кратность."
        )

    product = products[0]

    quantity = min(
        required_quantity,
        product.available_quantity,
    )

    quantity = (
        quantity // quantity_multiple
    ) * quantity_multiple

    if quantity <= 0:
        return QuantityResult(
            required_quantity=required_quantity,
            items=(),
        )

    return QuantityResult(
        required_quantity=required_quantity,
        items=(
            SelectedProduct(
                available_product=product,
                quantity=quantity,
            ),
        ),
    )


def calculate_quantity_support(
    *,
    rule: AdvertisingSupportRule,
    source_quantity: Decimal,
    products: list[AvailableProduct],
) -> QuantityResult:
    """
    Основная точка входа для правил
    рекламной поддержки по количеству.
    """

    if (
        rule.calculation_type
        != AdvertisingSupportRule.CALCULATION_QUANTITY
    ):
        raise QuantityCalculationError(
            f"Правило '{rule.name}' "
            "не является количественным."
        )

    required_quantity = (
        calculate_required_quantity(
            source_quantity=source_quantity,
            rule=rule,
        )
    )

    if (
        rule.support_type
        == AdvertisingSupportRule.SUPPORT_SAMPLES
    ):

        return allocate_samples(
            required_quantity=required_quantity,
            products=products,
            allowed_quantities=(
                get_allowed_quantities(rule)
            ),
        )

    if (
        rule.support_type
        == AdvertisingSupportRule.SUPPORT_BAGS
    ):

        return allocate_bags(
            required_quantity=required_quantity,
            products=products,
            quantity_multiple=(
                rule.quantity_multiple
            ),
        )

    raise QuantityCalculationError(
        f"Неизвестный тип рекламной "
        f"поддержки: {rule.support_type}."
    )