from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR
from typing import Mapping

from django.db.models import Sum

from catalog.models import (
    Product,
    Price,
    StockBalance,
)

from catalog.services.pricing import convert_to_rub

from sales.models import Order

from advertising_support.models import (
    AdvertisingSupportRule,
)


ZERO = Decimal("0")


class AvailabilityError(Exception):
    """Ошибка получения доступной продукции."""


@dataclass(frozen=True)
class AvailableProduct:
    """Доступная рекламная продукция."""

    product: Product
    available_quantity: int
    price_ye: Decimal
    price_rub: Decimal

    @property
    def product_id(self) -> str:
        return str(self.product.pk)

    @property
    def article(self) -> str:
        return self.product.article or ""

    @property
    def name(self) -> str:
        return self.product.name


def get_order_quantities(
    order: Order,
) -> dict[str, Decimal]:
    """
    Количество товаров, уже присутствующих
    в заказе, включая промоподарки.
    """

    rows = (
        order.items
        .values("product_id")
        .annotate(
            total_quantity=Sum("quantity")
        )
    )

    return {
        str(row["product_id"]): Decimal(
            str(row["total_quantity"] or ZERO)
        )
        for row in rows
    }


def get_available_products(
    *,
    order: Order,
    rule: AdvertisingSupportRule,
    currency_rate: Decimal,
    allocated_quantities: Mapping[
        str, Decimal
    ] | None = None,
) -> list[AvailableProduct]:
    """
    Получает доступную рекламную продукцию
    для конкретного правила.

    Учитывает:
    - бренд;
    - целевую категорию или товар;
    - вид цен документа;
    - свободный остаток;
    - товары в заказе;
    - ранее подобранную рекламную продукцию.
    """

    if not rule.is_active:
        return []

    if not order.warehouse_id:
        raise AvailabilityError(
            "В заказе не указан склад."
        )

    if not order.contract_id:
        raise AvailabilityError(
            "В заказе не указан договор."
        )

    agreement = order.contract.agreement

    if agreement is None:
        raise AvailabilityError(
            "В договоре не указано соглашение."
        )

    price_type_id = agreement.price_type_id

    if not price_type_id:
        raise AvailabilityError(
            "В соглашении не указан вид цен."
        )

    if currency_rate <= ZERO:
        raise AvailabilityError(
            "Некорректный курс валюты YE."
        )

    # =================================================
    # 1. Отбираем рекламную продукцию
    # =================================================

    products = Product.objects.filter(
        brand_id=rule.brand_id,
        is_active=True,
    )

    if rule.target_product_id:

        products = products.filter(
            pk=rule.target_product_id
        )

    elif rule.target_category:

        products = products.filter(
            category=rule.target_category
        )

    else:

        raise AvailabilityError(
            f"В правиле '{rule.name}' "
            "не указана рекламная продукция."
        )

    products = list(
        products.order_by("product_id")
    )

    if not products:
        return []

    product_ids = [
        product.pk
        for product in products
    ]

    # =================================================
    # 2. Получаем свободные остатки
    # =================================================

    stock_rows = (
        StockBalance.objects
        .filter(
            warehouse_id=order.warehouse_id,
            product_id__in=product_ids,
            quantity__gt=ZERO,
        )
        .values(
            "product_id",
            "quantity",
        )
    )

    stock_by_product = {
        str(row["product_id"]): Decimal(
            str(row["quantity"])
        )
        for row in stock_rows
    }

    # =================================================
    # 3. Получаем цены в условных единицах
    # =================================================

    price_rows = (
        Price.objects
        .filter(
            price_type_id=price_type_id,
            product_id__in=product_ids,
            price__gt=ZERO,
        )
        .values(
            "product_id",
            "price",
        )
    )

    prices_by_product = {
        str(row["product_id"]): Decimal(
            str(row["price"])
        )
        for row in price_rows
    }

    # =================================================
    # 4. Учитываем уже занятое количество
    # =================================================

    occupied_quantities = defaultdict(
        lambda: ZERO
    )

    for product_id, quantity in (
        get_order_quantities(order).items()
    ):
        occupied_quantities[product_id] += quantity

    for product_id, quantity in (
        allocated_quantities or {}
    ).items():

        occupied_quantities[
            str(product_id)
        ] += Decimal(str(quantity))

    # =================================================
    # 5. Формируем доступную продукцию
    # =================================================

    result: list[AvailableProduct] = []

    for product in products:

        product_id = str(product.pk)

        stock_quantity = stock_by_product.get(
            product_id,
            ZERO,
        )

        occupied_quantity = (
            occupied_quantities[product_id]
        )

        available_quantity = max(
            ZERO,
            stock_quantity - occupied_quantity,
        )

        available_quantity = int(
            available_quantity.to_integral_value(
                rounding=ROUND_FLOOR
            )
        )

        if available_quantity <= 0:
            continue

        price_ye = prices_by_product.get(
            product_id,
            ZERO,
        )

        if price_ye <= ZERO:
            continue

        price_rub = convert_to_rub(
            price=price_ye,
            currency_rate=currency_rate,
        )

        if price_rub <= ZERO:
            continue

        result.append(
            AvailableProduct(
                product=product,
                available_quantity=available_quantity,
                price_ye=price_ye,
                price_rub=price_rub,
            )
        )

    return result