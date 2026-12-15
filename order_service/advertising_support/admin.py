
from django import forms
from django.contrib import admin

from catalog.models import Product

from .models import (
    AdvertisingSupportRule,
    AdvertisingSupportCalculation,
    AdvertisingSupportItem,
)


class AdvertisingSupportRuleAdminForm(forms.ModelForm):

    source_categories = forms.MultipleChoiceField(
        label="Категории для расчёта",
        required=True,
        widget=forms.CheckboxSelectMultiple,
        help_text=(
            "Категории основных товаров, участвующих "
            "в расчёте рекламной поддержки."
        ),
    )

    target_category = forms.ChoiceField(
        label="Категория рекламной продукции",
        required=False,
        choices=[],
        help_text=(
            "Выберите категорию рекламной продукции. "
            "При выборе конкретного товара оставьте пустым."
        ),
    )

    class Meta:
        model = AdvertisingSupportRule
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        categories = (
            Product.objects
            .filter(is_active=True)
            .exclude(category="")
            .exclude(category__isnull=True)
            .order_by("category")
            .values_list("category", flat=True)
            .distinct()
        )

        category_choices = [
            (category, category)
            for category in categories
        ]

        self.fields["source_categories"].choices = (
            category_choices
        )

        self.fields["target_category"].choices = [
            ("", "---------"),
        ] + category_choices

@admin.register(AdvertisingSupportRule)
class AdvertisingSupportRuleAdmin(admin.ModelAdmin):

    form = AdvertisingSupportRuleAdminForm

    list_display = (
        "name",
        "brand",
        "support_type",
        "calculation_type",
        "normative_display",
        "quantity_multiple",
        "target_product",
        "is_active",
    )

    list_filter = (
        "brand",
        "support_type",
        "calculation_type",
        "is_active",
    )

    search_fields = (
        "name",
        "brand__name",
        "target_product__name",
        "target_product__article",
    )

    autocomplete_fields = (
        "brand",
        "target_product",
    )

    list_select_related = (
        "brand",
        "target_product",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    fieldsets = (
        (
            "Основное",
            {
                "fields": (
                    "name",
                    "brand",
                    "support_type",
                    "is_active",
                    "priority",
                )
            },
        ),
        (
            "Условия расчёта",
            {
                "fields": (
                    "calculation_type",
                    "source_categories",
                    "quantity_multiplier",
                    "amount_percent",
                    "quantity_multiple",
                    "allowed_quantities",
                )
            },
        ),
        (
            "Рекламная продукция",
            {
                "fields": (
                    "target_category",
                    "target_product",
                    "discount_percent",
                )
            },
        ),
        (
            "Служебная информация",
            {
                "classes": ("collapse",),
                "fields": (
                    "created_at",
                    "updated_at",
                ),
            },
        ),
    )

    @admin.display(description="Норматив")
    def normative_display(self, obj):
        if obj.calculation_type == obj.CALCULATION_AMOUNT:
            return f"{obj.amount_percent:g}%"

        return f"× {obj.quantity_multiplier:g}"


class AdvertisingSupportItemInline(admin.TabularInline):

    model = AdvertisingSupportItem

    extra = 0
    can_delete = False

    fields = (
        "rule",
        "product",
        "support_type",
        "quantity",
        "base_price",
        "base_amount",
        "discount_percent",
        "amount",
    )

    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(AdvertisingSupportCalculation)
class AdvertisingSupportCalculationAdmin(admin.ModelAdmin):

    list_display = (
        "order",
        "is_enabled",
        "base_amount",
        "support_amount",
        "compensation_amount",
        "calculated_at",
    )

    list_filter = (
        "is_enabled",
        "calculated_at",
    )

    search_fields = (
        "order__number",
        "order__customer__name",
    )

    readonly_fields = (
        "order",
        "is_enabled",
        "base_amount",
        "support_amount",
        "compensation_amount",
        "calculation_details",
        "calculated_at",
    )

    list_select_related = ("order",)

    inlines = (
        AdvertisingSupportItemInline,
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
