from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping, Sequence

from advertising_support.models import (
    AdvertisingSupportRule,
)

from advertising_support.services.quantity import (
    SelectedProduct,
    get_allowed_quantities,
)

from catalog.services.pricing import money


ZERO = Decimal("0.00")
CENT = Decimal("0.01")


class CompensationError(Exception):
    """Ошибка расчёта компенсации."""


@dataclass(frozen=True)
class CompensationResult:
    """Результат проверки рекламной поддержки."""

    items: tuple[SelectedProduct, ...]
    requested_amount: Decimal
    compensation_amount: Decimal
    available_amount: Decimal

    @property
    def is_reduced(self) -> bool:
        return (
            self.compensation_amount
            < self.requested_amount
        )


def calculate_compensation_amount(
    *,
    items: Sequence[SelectedProduct],
    discount_percent: Decimal,
) -> Decimal:
    """
    Рассчитывает остаточную стоимость
    рекламной продукции после скидки.
    """

    return money(
        sum(
            (
                item.final_amount(
                    discount_percent
                )
                for item in items
            ),
            ZERO,
        )
    )


def calculate_available_compensation(
    *,
    paid_amounts: Mapping[int, Decimal],
) -> Decimal:
    """
    Рассчитывает доступную сумму компенсации.

    paid_amounts содержит суммы платных строк
    после компенсации существующих промоподарков
    и ранее обработанных правил.
    """

    return money(
        sum(
            (
                max(
                    ZERO,
                    money(amount) - CENT,
                )
                for amount in paid_amounts.values()
            ),
            ZERO,
        )
    )


def limit_support_by_compensation(
    *,
    rule: AdvertisingSupportRule,
    items: Sequence[SelectedProduct],
    available_amount: Decimal,
) -> CompensationResult:
    """
    Ограничивает рекламную поддержку
    доступной суммой компенсации.

    Сохраняет допустимые количества пробников
    и кратность пакетов.
    """

    available_amount = money(
        available_amount
    )

    if available_amount < ZERO:
        raise CompensationError(
            "Доступная сумма компенсации "
            "не может быть отрицательной."
        )

    discount_percent = Decimal(
        str(rule.discount_percent)
    )

    if not ZERO <= discount_percent <= Decimal("100"):
        raise CompensationError(
            "Некорректный процент скидки."
        )

    requested_amount = (
        calculate_compensation_amount(
            items=items,
            discount_percent=discount_percent,
        )
    )

    selected = {
        item.product_id: item
        for item in items
    }

    if len(selected) != len(items):
        raise CompensationError(
            "Обнаружены повторяющиеся "
            "артикулы рекламной продукции."
        )

    if (
        rule.support_type
        == AdvertisingSupportRule.SUPPORT_SAMPLES
    ):
        allowed_quantities = (
            get_allowed_quantities(rule)
        )

    elif (
        rule.support_type
        == AdvertisingSupportRule.SUPPORT_BAGS
    ):
        allowed_quantities = None

    else:
        raise CompensationError(
            "Неизвестный тип рекламной поддержки."
        )

    multiple = int(rule.quantity_multiple)

    if multiple <= 0:
        raise CompensationError(
            "Некорректная кратность количества."
        )

    current_amount = requested_amount

    # =================================================
    # Уменьшаем рекламную поддержку,
    # если компенсация превышает доступную сумму.
    # =================================================

    while current_amount > available_amount:

        if not selected:
            break

        # Сначала уменьшаем позиции
        # с наибольшим количеством.
        #
        # Это позволяет дольше сохранять
        # разнообразие пробников.

        item = sorted(
            selected.values(),
            key=lambda row: (
                -row.quantity,
                row.product_id,
            ),
        )[0]

        if allowed_quantities is not None:

            smaller_quantities = [
                quantity
                for quantity in allowed_quantities
                if quantity < item.quantity
            ]

            new_quantity = max(
                smaller_quantities,
                default=0,
            )

        else:

            new_quantity = max(
                0,
                item.quantity - multiple,
            )

        if new_quantity > 0:

            selected[item.product_id] = (
                SelectedProduct(
                    available_product=(
                        item.available_product
                    ),
                    quantity=new_quantity,
                )
            )

        else:

            del selected[item.product_id]

        current_amount = (
            calculate_compensation_amount(
                items=tuple(selected.values()),
                discount_percent=discount_percent,
            )
        )

    result_items = tuple(
        sorted(
            selected.values(),
            key=lambda item: item.product_id,
        )
    )

    return CompensationResult(
        items=result_items,
        requested_amount=requested_amount,
        compensation_amount=current_amount,
        available_amount=available_amount,
    )


def distribute_compensation(
    *,
    paid_amounts: Mapping[int, Decimal],
    compensation_amount: Decimal,
) -> dict[int, Decimal]:
    """
    Распределяет компенсацию по платным строкам.

    Возвращает:
        {идентификатор строки: сумма компенсации}

    Исходные суммы не изменяются.
    """

    compensation_amount = money(
        compensation_amount
    )

    if compensation_amount < ZERO:
        raise CompensationError(
            "Сумма компенсации "
            "не может быть отрицательной."
        )

    available_amount = (
        calculate_available_compensation(
            paid_amounts=paid_amounts,
        )
    )

    if compensation_amount > available_amount:
        raise CompensationError(
            "Недостаточно средств "
            "для компенсации рекламной продукции."
        )

    remaining = compensation_amount

    result: dict[int, Decimal] = {}

    # Сначала используем строки
    # с наибольшей стоимостью.

    sorted_rows = sorted(
        paid_amounts.items(),
        key=lambda row: (
            -row[1],
            row[0],
        ),
    )

    for line_id, amount in sorted_rows:

        if remaining <= ZERO:
            break

        capacity = max(
            ZERO,
            money(amount) - CENT,
        )

        deduction = money(
            min(
                capacity,
                remaining,
            )
        )

        if deduction <= ZERO:
            continue

        result[line_id] = deduction

        remaining = money(
            remaining - deduction
        )

    if remaining != ZERO:
        raise CompensationError(
            "Не удалось полностью "
            "распределить компенсацию."
        )

    return result