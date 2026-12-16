from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone

from catalog.models import CurrencyRate


CENT = Decimal("0.01")
HUNDRED = Decimal("100")


class PricingError(Exception):
    """Ошибка расчёта стоимости товара."""


def money(value: Decimal) -> Decimal:
    """
    Округление денежной суммы до копеек.
    """

    return Decimal(str(value)).quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )


def get_currency_rate(
    currency_code: str = "YE",
    *,
    on_date: date | None = None,
) -> CurrencyRate:
    """
    Получает последний действующий курс валюты
    на указанную дату.
    """

    if on_date is None:
        on_date = timezone.localdate()

    currency_rate_row = (
        CurrencyRate.objects
        .filter(
            currency_code=currency_code,
            valid_from__lte=on_date,
        )
        .order_by(
            "-valid_from",
            "-id",
        )
        .first()
    )

    if currency_rate_row is None:
        raise PricingError(
            f"Не найден действующий курс "
            f"валюты {currency_code} "
            f"на дату {on_date}."
        )

    if currency_rate_row.rate <= 0:
        raise PricingError(
            f"Некорректный курс валюты "
            f"{currency_code}: "
            f"{currency_rate_row.rate}."
        )

    return currency_rate_row


def convert_to_rub(
    price: Decimal,
    currency_rate: Decimal,
) -> Decimal:
    """
    Пересчитывает цену из условных единиц
    в рубли.
    """

    price = Decimal(str(price))
    currency_rate = Decimal(str(currency_rate))

    if price < 0:
        raise PricingError(
            f"Некорректная цена: {price}."
        )

    if currency_rate <= 0:
        raise PricingError(
            f"Некорректный курс: {currency_rate}."
        )

    return money(
        price * currency_rate
    )


def calculate_discount_amount(
    amount: Decimal,
    discount_percent: Decimal,
) -> Decimal:
    """
    Рассчитывает сумму скидки в рублях.
    """

    amount = Decimal(str(amount))
    discount_percent = Decimal(
        str(discount_percent)
    )

    if amount < 0:
        raise PricingError(
            f"Некорректная сумма: {amount}."
        )

    if not Decimal("0") <= discount_percent <= HUNDRED:
        raise PricingError(
            f"Некорректный процент скидки: "
            f"{discount_percent}."
        )

    return money(
        amount * discount_percent / HUNDRED
    )