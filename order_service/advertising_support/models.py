
from decimal import Decimal

from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import (
    MinValueValidator,
    MaxValueValidator,
)


class AdvertisingSupportRule(models.Model):

    SUPPORT_SAMPLES = "samples"
    SUPPORT_BAGS = "bags"

    SUPPORT_TYPE_CHOICES = [
        (SUPPORT_SAMPLES, "Пробники"),
        (SUPPORT_BAGS, "Пакеты"),
    ]

    CALCULATION_QUANTITY = "quantity"
    CALCULATION_AMOUNT = "amount"

    CALCULATION_TYPE_CHOICES = [
        (CALCULATION_QUANTITY, "По количеству"),
        (CALCULATION_AMOUNT, "Процент от суммы"),
    ]

    brand = models.ForeignKey(
        "catalog.Brand",
        on_delete=models.PROTECT,
        related_name="advertising_support_rules",
        verbose_name="Бренд",
    )

    name = models.CharField(
        max_length=255,
        verbose_name="Наименование правила",
    )

    support_type = models.CharField(
        max_length=20,
        choices=SUPPORT_TYPE_CHOICES,
        verbose_name="Вид рекламной поддержки",
    )

    calculation_type = models.CharField(
        max_length=20,
        choices=CALCULATION_TYPE_CHOICES,
        verbose_name="Метод расчёта",
    )

    # Условия расчёта

    source_categories = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Категории для расчёта",
        help_text=(
            "Категории основных товаров, "
            "участвующих в расчёте рекламной поддержки."
        ),
    )

    quantity_multiplier = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=Decimal("1.00"),
        validators=[
            MinValueValidator(Decimal("0.01")),
        ],
        verbose_name="Коэффициент количества",
    )

    allowed_quantities = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Допустимые количества",
        help_text=(
            "Допустимое количество единиц одного "
            "наименования. Например: [2, 4, 6, 12]. "
            "Пустой список — ограничение отсутствует."
        ),
    )

    amount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
        verbose_name="Процент от суммы заказа",
    )

    quantity_multiple = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        verbose_name="Кратность количества",
        help_text=(
            "Для пробников — 2, для пакетов — 1. "
            "Применяется к каждому наименованию."
        ),
    )

    allowed_quantities = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Допустимые количества",
        help_text=(
            "Допустимое количество одного наименования. "
            "Например: [2, 4, 6, 12]."
        ),
    )

    # Подбор рекламной продукции

    target_category = models.CharField(
        max_length=500,
        blank=True,
        default="",
        verbose_name="Категория рекламной продукции",
    )

    target_product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="advertising_support_rules",
        verbose_name="Конкретная номенклатура",
    )

    discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("99.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
        verbose_name="Скидка на рекламную продукцию, %",
    )

    # Управление правилом

    priority = models.PositiveIntegerField(
        default=100,
        verbose_name="Приоритет",
    )

    is_active = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="Активно",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Создано",
    )

    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Обновлено",
    )

    def clean(self):
        super().clean()

        quantities = self.allowed_quantities

        if not isinstance(quantities, list):
            errors["allowed_quantities"] = (
                "Необходимо указать список количеств."
            )

        elif any(
            type(q) is not int or q <= 0
            for q in quantities
        ):
            errors["allowed_quantities"] = (
                "Допускаются только положительные "
                "целые числа."
            )

        elif len(quantities) != len(set(quantities)):
            errors["allowed_quantities"] = (
                "Количество не должно повторяться."
            )

        elif self.quantity_multiple and any(
            q % self.quantity_multiple != 0
            for q in quantities
        ):
            errors["allowed_quantities"] = (
                "Все значения должны соответствовать "
                "установленной кратности."
            )

        elif (
            self.support_type == self.SUPPORT_SAMPLES
            and not quantities
        ):
            errors["allowed_quantities"] = (
                "Укажите допустимые количества пробников."
            )        

        errors = {}

        if self.target_product_id and self.target_category:
            errors["target_category"] = (
                "Укажите либо категорию, "
                "либо конкретную номенклатуру."
            )

        if not self.target_product_id and not self.target_category:
            errors["target_category"] = (
                "Необходимо указать категорию "
                "или конкретную номенклатуру."
            )

        if self.target_product_id:
            if self.target_product.brand_id != self.brand_id:
                errors["target_product"] = (
                    "Номенклатура должна принадлежать "
                    "выбранному бренду."
                )

        if (
            self.calculation_type == self.CALCULATION_AMOUNT
            and self.amount_percent <= 0
        ):
            errors["amount_percent"] = (
                "Процент должен быть больше нуля."
            )

        if self.support_type == self.SUPPORT_SAMPLES:
            if (
                self.quantity_multiple < 2
                or self.quantity_multiple % 2 != 0
            ):
                errors["quantity_multiple"] = (
                    "Количество пробников должно "
                    "быть кратно двум."
                )

        if self.support_type == self.SUPPORT_BAGS:
            if not self.target_product_id:
                errors["target_product"] = (
                    "Для пакетов необходимо указать "
                    "конкретную номенклатуру."
                )

        if errors:
            raise ValidationError(errors)

    class Meta:
        verbose_name = "Правило рекламной поддержки"
        verbose_name_plural = "Правила рекламной поддержки"
        ordering = ("brand", "priority", "name")

    def __str__(self):
        return f"{self.brand} — {self.name}"


class AdvertisingSupportCalculation(models.Model):

    order = models.OneToOneField(
        "sales.Order",
        on_delete=models.CASCADE,
        related_name="advertising_support",
        verbose_name="Заказ",
    )

    is_enabled = models.BooleanField(
        default=True,
        verbose_name="Рекламная поддержка включена",
    )

    base_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name="Базовая сумма расчёта",
    )

    support_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name="Стоимость рекламной продукции до скидки",
    )

    compensation_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name="Сумма компенсации",
    )

    calculation_details = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Детализация расчёта",
    )

    calculated_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Дата расчёта",
    )

    class Meta:
        verbose_name = "Расчёт рекламной поддержки"
        verbose_name_plural = "Расчёты рекламной поддержки"
        ordering = ("-calculated_at",)

    def __str__(self):
        return f"Рекламная поддержка — {self.order}"


class AdvertisingSupportItem(models.Model):

    calculation = models.ForeignKey(
        AdvertisingSupportCalculation,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Расчёт",
    )

    rule = models.ForeignKey(
        AdvertisingSupportRule,
        on_delete=models.PROTECT,
        related_name="calculated_items",
        verbose_name="Правило",
    )

    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.PROTECT,
        related_name="advertising_support_items",
        verbose_name="Номенклатура",
    )

    support_type = models.CharField(
        max_length=20,
        choices=AdvertisingSupportRule.SUPPORT_TYPE_CHOICES,
        verbose_name="Вид рекламной поддержки",
    )

    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        verbose_name="Количество",
    )

    base_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        verbose_name="Цена до скидки",
    )

    base_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        verbose_name="Сумма до скидки",
    )

    discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("99.00"),
        verbose_name="Скидка, %",
    )

    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        verbose_name="Сумма после скидки",
    )

    class Meta:
        verbose_name = "Позиция рекламной поддержки"
        verbose_name_plural = "Позиции рекламной поддержки"

        constraints = [
            models.UniqueConstraint(
                fields=("calculation", "rule", "product"),
                name="unique_advertising_support_item",
            ),
        ]

        ordering = ("support_type", "product__name")

    def __str__(self):
        return f"{self.product} × {self.quantity}"
