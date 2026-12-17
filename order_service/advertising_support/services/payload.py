from decimal import Decimal

from advertising_support.models import (
    AdvertisingSupportCalculation,
)

from catalog.services.pricing import money


ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")


class AdvertisingSupportPayloadError(ValueError):
    """Ошибка применения рекламной поддержки."""


def apply_advertising_support(order, rows):
    """
    Применяет ранее сохранённую рекламную поддержку
    к подготовленным товарным строкам заказа.

    Не рассчитывает поддержку.
    Не изменяет данные в PostgreSQL.
    Не выполняет запросы в 1С.
    """

    calculation = (
        AdvertisingSupportCalculation.objects
        .filter(order=order)
        .first()
    )

    # Для старых заказов и обычного предварительного
    # формирования payload сохраняем прежнее поведение.

    if calculation is None:
        return rows

    # Локальный импорт предотвращает циклическую
    # зависимость между engine и order_1c_payload.

    from advertising_support.services.engine import (
        AdvertisingSupportEngine,
    )

    details = calculation.calculation_details

    if details.get("version") != 1:
        raise AdvertisingSupportPayloadError(
            "Неподдерживаемая версия расчёта "
            "рекламной поддержки."
        )

    # 1. Проверяем исходное состояние заказа.

    current_snapshot = (
        AdvertisingSupportEngine.get_order_snapshot(order)
    )

    if current_snapshot != details.get("order_snapshot"):
        raise AdvertisingSupportPayloadError(
            "Заказ изменился после расчёта "
            "рекламной поддержки."
        )

    if calculation.base_amount != money(order.amount):
        raise AdvertisingSupportPayloadError(
            "Сумма заказа не соответствует "
            "сохранённому расчёту."
        )

    # Работаем с копиями строк.

    rows = [row.copy() for row in rows]

    original_total = money(
        sum(
            (row["final_amount"] for row in rows),
            ZERO,
        )
    )

    support_items = list(
        calculation.items
        .select_related("product")
        .order_by("rule_id", "product_id", "id")
    )

    raw_deductions = details.get("deductions", {})

    # 2. Проверяем отключённую поддержку.

    if not calculation.is_enabled:

        if (
            support_items
            or raw_deductions
            or calculation.support_amount != ZERO
            or calculation.compensation_amount != ZERO
        ):
            raise AdvertisingSupportPayloadError(
                "Отключённая рекламная поддержка "
                "содержит ненулевой расчёт."
            )

        return rows

    # 3. Восстанавливаем сохранённую компенсацию.

    deductions = {
        int(key): Decimal(str(value))
        for key, value in raw_deductions.items()
    }

    deduction_total = money(
        sum(deductions.values(), ZERO)
    )

    if deduction_total != calculation.compensation_amount:
        raise AdvertisingSupportPayloadError(
            "Не совпадает сохранённая сумма компенсации."
        )

    rows_by_index = {
        row["index"]: row
        for row in rows
    }

    # 4. Уменьшаем стоимость платных товаров.

    for index, deduction in deductions.items():

        row = rows_by_index.get(index)

        if row is None:
            raise AdvertisingSupportPayloadError(
                f"Не найдена строка заказа {index}."
            )

        if row["is_gift"]:
            raise AdvertisingSupportPayloadError(
                "Нельзя применять компенсацию "
                "к промоподарку."
            )

        if (
            not deduction.is_finite()
            or deduction < ZERO
            or deduction != money(deduction)
        ):
            raise AdvertisingSupportPayloadError(
                f"Некорректная компенсация строки {index}."
            )

        final_amount = money(
            row["final_amount"] - deduction
        )

        if final_amount < CENT:
            raise AdvertisingSupportPayloadError(
                f"Недостаточная стоимость строки {index} "
                "для компенсации рекламной поддержки."
            )

        row["final_amount"] = final_amount

    # 5. Добавляем рекламные товарные строки.

    support_total = ZERO
    advertising_total = ZERO

    next_index = max(
        (row["index"] for row in rows),
        default=0,
    ) + 1

    for item in support_items:

        quantity = Decimal(str(item.quantity))
        base_price = item.base_price
        base_total = item.base_amount
        discount_percent = item.discount_percent
        final_amount = item.amount

        if quantity <= ZERO or base_price <= ZERO:
            raise AdvertisingSupportPayloadError(
                "Некорректное количество или цена "
                "рекламной продукции."
            )

        if (
            discount_percent
            != discount_percent.to_integral_value()
            or not ZERO <= discount_percent < HUNDRED
        ):
            raise AdvertisingSupportPayloadError(
                "Некорректный процент скидки "
                "рекламной продукции."
            )

        if money(base_price * quantity) != base_total:
            raise AdvertisingSupportPayloadError(
                "Некорректная базовая стоимость "
                "рекламной продукции."
            )

        discount_amount = money(
            base_total * discount_percent / HUNDRED
        )

        if (
            final_amount <= ZERO
            or final_amount != base_total - discount_amount
        ):
            raise AdvertisingSupportPayloadError(
                "Некорректная итоговая стоимость "
                "рекламной продукции."
            )

        rows.append({
            "index": next_index,
            "item": item,
            "quantity": quantity,
            "base_price": base_price,
            "base_total": base_total,
            "original_amount": final_amount,
            "final_amount": final_amount,
            "percent": int(discount_percent),
            "is_gift": False,
            "is_advertising": True,
        })

        support_total += base_total
        advertising_total += final_amount

        next_index += 1

    # 6. Контролируем итоговые суммы.

    if money(support_total) != calculation.support_amount:
        raise AdvertisingSupportPayloadError(
            "Не совпадает стоимость рекламной продукции."
        )

    if (
        money(advertising_total)
        != calculation.compensation_amount
    ):
        raise AdvertisingSupportPayloadError(
            "Стоимость рекламных строк не соответствует "
            "сумме компенсации."
        )

    final_total = money(
        sum(
            (row["final_amount"] for row in rows),
            ZERO,
        )
    )

    if final_total != original_total:
        raise AdvertisingSupportPayloadError(
            "Изменилась итоговая сумма заказа "
            "после добавления рекламной поддержки."
        )

    if final_total != money(order.amount):
        raise AdvertisingSupportPayloadError(
            "Итоговая сумма не соответствует Order.amount."
        )

    return rows