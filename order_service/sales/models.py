import uuid
from datetime import time
from django.conf import settings
from django.db import models

from catalog.models import (
    Contract,
    LegalEntity,
    LegalEntityDeliveryAddress,
    Product,
    PriceType,
    UserLegalEntityAccess,
)


class Order(models.Model):
    STATUS_DRAFT = 1
    STATUS_APPROVAL = 2
    STATUS_CONFIRMED = 3
    STATUS_SHIPPING = 4
    STATUS_COMPLETED = 5

    STATUS_CHOICES = [
        (STATUS_DRAFT, "Черновик"),
        (STATUS_APPROVAL, "На согласовании"),
        (STATUS_CONFIRMED, "Оформлен"),
        (STATUS_SHIPPING, "Отгрузка"),
        (STATUS_COMPLETED, "Завершен"),
    ]

    ONEC_MODE_RESERVE = "reserve"
    ONEC_MODE_FULL_SHIPMENT = "full_shipment"

    ONEC_MODE_CHOICES = [
        (ONEC_MODE_RESERVE, "Только резерв"),
        (ONEC_MODE_FULL_SHIPMENT, "Полная отгрузка"),
    ]

    PAYMENT_CASH = "cash"
    PAYMENT_CASHLESS = "cashless"

    PAYMENT_CHOICES = [
        (PAYMENT_CASH, "Наличные"),
        (PAYMENT_CASHLESS, "Безналичная оплата"),
    ]

    SHIPPING_PICKUP = "pickup"
    SHIPPING_DELIVERY = "delivery"

    SHIPPING_CHOICES = [
        (SHIPPING_PICKUP, "Самовывоз"),
        (SHIPPING_DELIVERY, "Доставка"),
    ]

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Пользователь",
    )

    customer = models.ForeignKey(
        LegalEntity,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Клиент",
    )

    contract = models.ForeignKey(
        Contract,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Договор",
    )

    price_type = models.ForeignKey(
        PriceType,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Тип цен",
    )

    delivery_address = models.ForeignKey(
        LegalEntityDeliveryAddress,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="Адрес доставки",
        blank=True,
        null=True,
    )

    number = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        db_index=True,
        verbose_name="Номер заказа 1С",
    )

    status = models.PositiveSmallIntegerField(
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        verbose_name="Статус",
    )

    onec_shipping_mode = models.CharField(
        max_length=20,
        choices=ONEC_MODE_CHOICES,
        default=ONEC_MODE_RESERVE,
        verbose_name="Режим отправки в 1С",
    )

    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_CHOICES,
        verbose_name="Форма оплаты",
    )

    shipping_type = models.CharField(
        max_length=20,
        choices=SHIPPING_CHOICES,
        verbose_name="Способ отгрузки",
    )

    transport_company = models.ForeignKey(
        "TransportCompany",
        verbose_name="Транспортная компания",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="orders",
    )

    shipping_date = models.DateField(
        blank=True,
        null=True,
        verbose_name="Дата отгрузки",
    )

    discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name="Скидка, %",
    )

    discount_mode = models.CharField(
        max_length=20,
        choices=UserLegalEntityAccess.DISCOUNT_MODE_CHOICES,
        default=UserLegalEntityAccess.DISCOUNT_MODE_ORDER,
        verbose_name="Режим предоставления скидки",
    )

    configured_discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name="Настроенная скидка, %",
        help_text=(
            "Процент скидки или товарного бонуса "
            "на момент оформления заказа."
        ),
    )

    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
        verbose_name="Сумма",
    )

    comment = models.TextField(
        blank=True,
        verbose_name="Комментарий",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Создан",
    )

    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Изменен",
    )

    sent_to_1c_at = models.DateTimeField(
        blank=True,
        null=True,
        verbose_name="Передан в 1С",
    )

    one_c_order_id = models.UUIDField(
        blank=True,
        null=True,
        unique=True,
        verbose_name="Идентификатор заказа в 1С",
    )

    one_c_order_date = models.DateTimeField(
        blank=True,
        null=True,
        verbose_name="Дата заказа в 1С",
    )

    current_step = models.PositiveSmallIntegerField(
        default=1,
        verbose_name="Текущий шаг оформления",
    )

    warehouse = models.ForeignKey(
        "catalog.Warehouse",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="Склад отгрузки",
    )

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Заказ"
        verbose_name_plural = "Заказы"

    def __str__(self):
        return self.number or str(self.pk)


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Заказ",
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="order_items",
        verbose_name="Товар",
    )

    line_number = models.PositiveIntegerField(
        verbose_name="Номер строки",
    )

    product_name = models.CharField(
        max_length=500,
        verbose_name="Название товара",
    )
    
    product_name_translation = models.CharField(
        max_length=500,
        blank=True,
        default="",
        verbose_name="Перевод названия товара",
    )

    article = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Артикул",
    )

    quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        verbose_name="Количество",
    )

    price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        verbose_name="Цена",
    )
    
    base_price = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Базовая цена до скидки",
    )

    discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name="Скидка, %",
    )

    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        verbose_name="Сумма",
    )

    promo_id = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name="Промоакция",
    )

    is_promo_product = models.BooleanField(
        default=False,
        verbose_name="Товар промоакции",
    )

    is_promo_gift = models.BooleanField(
        default=False,
        verbose_name="Подарок",
    )

    promo_name = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Название промоакции",
    )

    class Meta:
        ordering = ("line_number",)
        constraints = [
            models.UniqueConstraint(
                fields=("order", "line_number"),
                name="unique_order_line_number",
            ),
        ]
        verbose_name = "Строка заказа"
        verbose_name_plural = "Строки заказа"

    def __str__(self):
        return f"{self.order} — {self.product_name}"

class ShippingSettings(models.Model):
    delivery_working_days = models.PositiveSmallIntegerField(
        default=3,
        verbose_name="Рабочих дней до доставки",
    )

    delivery_cutoff_time = models.TimeField(
        default=time(13, 0),
        verbose_name="Время отсечения для доставки",
        help_text=(
            "Заказы после этого времени считаются "
            "принятыми следующим рабочим днём."
        ),
    )

    pickup_same_day_enabled = models.BooleanField(
        default=True,
        verbose_name="Разрешать самовывоз в день заказа",
    )

    pickup_same_day_cutoff = models.TimeField(
        default=time(13, 0),
        verbose_name="Время отсечения для самовывоза",
        help_text=(
            "После этого времени самовывоз "
            "доступен со следующего рабочего дня."
        ),
    )

    booking_horizon_days = models.PositiveSmallIntegerField(
        default=60,
        verbose_name="Горизонт выбора даты, дней",
    )

    class Meta:
        verbose_name = "Настройка отгрузки"
        verbose_name_plural = "Настройки отгрузки"

    def __str__(self):
        return "Настройки отгрузки"


class TransportCompany(models.Model):

    id_1c = models.UUIDField(
        "Идентификатор 1С",
        unique=True,
        db_index=True,
        null=True,
        blank=True,
    )

    name = models.CharField(
        "Наименование",
        max_length=255,
    )

    is_active = models.BooleanField(
        "Активна",
        default=True,
    )

    sort_order = models.PositiveIntegerField(
        "Порядок",
        default=100,
    )

    class Meta:
        verbose_name = "Транспортная компания"
        verbose_name_plural = "Транспортные компании"
        ordering = [
            "sort_order",
            "name",
        ]

    def __str__(self):
        return self.name

class WorkCalendarException(models.Model):
    DAY_TYPE_WORKING = "working"
    DAY_TYPE_NON_WORKING = "non_working"

    DAY_TYPE_CHOICES = [
        (
            DAY_TYPE_WORKING,
            "Рабочий день",
        ),
        (
            DAY_TYPE_NON_WORKING,
            "Нерабочий день",
        ),
    ]

    date = models.DateField(
        unique=True,
        verbose_name="Дата",
    )

    day_type = models.CharField(
        max_length=20,
        choices=DAY_TYPE_CHOICES,
        verbose_name="Тип дня",
    )

    name = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Название",
    )

    comment = models.TextField(
        blank=True,
        verbose_name="Комментарий",
    )

    class Meta:
        verbose_name = "Исключение производственного календаря"
        verbose_name_plural = "Исключения производственного календаря"
        ordering = ("date",)

    def __str__(self):
        return (
            f"{self.date:%d.%m.%Y} — "
            f"{self.get_day_type_display()}"
        )


class OrderLog(models.Model):

    LEVEL_INFO = "info"
    LEVEL_SUCCESS = "success"
    LEVEL_WARNING = "warning"
    LEVEL_ERROR = "error"

    LEVEL_CHOICES = [
        (
            LEVEL_INFO,
            "Информация",
        ),
        (
            LEVEL_SUCCESS,
            "Успешно",
        ),
        (
            LEVEL_WARNING,
            "Предупреждение",
        ),
        (
            LEVEL_ERROR,
            "Ошибка",
        ),
    ]


    EVENT_CREATED = "created"
    EVENT_UPDATED = "updated"
    EVENT_NOTIFICATION_SENT = "notification_sent"
    EVENT_NOTIFICATION_ERROR = "notification_error"

    EVENT_CONFIRM_STARTED = (
        "confirm_started"
    )

    EVENT_1C_REQUEST = (
        "1c_request"
    )

    EVENT_1C_SUCCESS = (
        "1c_success"
    )

    EVENT_1C_ERROR = (
        "1c_error"
    )

    EVENT_STATUS_CHANGED = (
        "status_changed"
    )


    EVENT_CHOICES = [
        (
            EVENT_CREATED,
            "Создание черновика",
        ),
        (
            EVENT_UPDATED,
            "Обновление черновика",
        ),
        (
            EVENT_CONFIRM_STARTED,
            "Начало оформления",
        ),
        (
            EVENT_1C_REQUEST,
            "Передача в 1С",
        ),
        (
            EVENT_1C_SUCCESS,
            "Заказ создан в 1С",
        ),
        (
            EVENT_1C_ERROR,
            "Ошибка передачи в 1С",
        ),
        (
            EVENT_STATUS_CHANGED,
            "Изменение статуса",
        ),
        (
            EVENT_NOTIFICATION_SENT, 
            "Уведомление отправлено"
        ),
        (
            EVENT_NOTIFICATION_ERROR, 
            "Ошибка отправки уведомления"
        ),
    ]


    order = models.ForeignKey(
        Order,
        verbose_name="Заказ",
        on_delete=models.CASCADE,
        related_name="logs",
    )


    created_at = models.DateTimeField(
        "Дата и время",
        auto_now_add=True,
        db_index=True,
    )


    event_type = models.CharField(
        "Событие",
        max_length=50,
        choices=EVENT_CHOICES,
        db_index=True,
    )


    level = models.CharField(
        "Уровень",
        max_length=20,
        choices=LEVEL_CHOICES,
        default=LEVEL_INFO,
    )


    message = models.TextField(
        "Сообщение",
    )


    details = models.JSONField(
        "Дополнительные данные",
        default=dict,
        blank=True,
    )


    user = models.ForeignKey(
        "auth.User",
        verbose_name="Пользователь",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )


    class Meta:
        verbose_name = "Событие заказа"
        verbose_name_plural = "Журнал заказа"

        ordering = [
            "-created_at",
        ]


    def __str__(self):

        return (
            f"{self.created_at:%d.%m.%Y %H:%M:%S}"
            f" — "
            f"{self.get_event_type_display()}"
        )



class OneCConnection(models.Model):
    name = models.CharField(
        "Название",
        max_length=150,
        default="1С УТ — основная база",
    )

    base_url = models.URLField(
        "Адрес OData",
        max_length=500,
        default=(
            "http://10.10.2.107/inter_trade11/"
            "ru/odata/standard.odata"
        ),
    )

    username = models.CharField(
        "Пользователь 1С",
        max_length=150,
    )

    encrypted_password = models.TextField(
        "Зашифрованный пароль",
        blank=True,
        editable=False,
    )

    timeout = models.PositiveIntegerField(
        "Тайм-аут, секунд",
        default=30,
    )

    is_active = models.BooleanField(
        "Активное подключение",
        default=True,
    )

    class Meta:
        verbose_name = "Подключение к 1С"
        verbose_name_plural = "Подключения к 1С"

    def __str__(self):
        return self.name


from django.db import models


class OrderNotification(models.Model):

    CHANNEL_EMAIL = "email"
    CHANNEL_BITRIX = "bitrix"

    CHANNEL_CHOICES = [
        (CHANNEL_EMAIL, "Email"),
        (CHANNEL_BITRIX, "Bitrix24"),
    ]

    RECIPIENT_MANAGER = "manager"
    RECIPIENT_OPERATOR = "operator"

    RECIPIENT_CHOICES = [
        (RECIPIENT_MANAGER, "Менеджер"),
        (RECIPIENT_OPERATOR, "Оператор"),
    ]

    STATUS_PENDING = "pending"
    STATUS_PROCESSING = "processing"
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    

    STATUS_CHOICES = [
        (STATUS_PENDING, "Ожидает"),
        (STATUS_PROCESSING, "Обрабатывается"),
        (STATUS_SENT, "Отправлено"),
        (STATUS_FAILED, "Ошибка"),
    ]

    order = models.ForeignKey(
        "sales.Order",
        on_delete=models.CASCADE,
        related_name="notifications",
    )

    recipient_type = models.CharField(
        max_length=20,
        choices=RECIPIENT_CHOICES,
    )

    recipient = models.CharField(
        max_length=255,
    )

    channel = models.CharField(
        max_length=10,
        choices=CHANNEL_CHOICES,
    )

    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )

    processing_started_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    attempts = models.PositiveIntegerField(default=0)

    last_error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    sent_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "Уведомление о заказе"
        verbose_name_plural = "Уведомления о заказах"

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "order",
                    "recipient_type",
                    "channel",
                ],
                name="unique_order_notification",
            ),
        ]

    def __str__(self):
        return (
            f"{self.order_id} | "
            f"{self.recipient_type} | "
            f"{self.channel} | "
            f"{self.status}"
        )    


class OrderSyncTask(models.Model):
    STATUS_PENDING = "pending"
    STATUS_PROCESSING = "processing"
    STATUS_SUCCESS = "success"
    STATUS_FAILED = "failed"

    STATUS_CHOICES = [
        (STATUS_PENDING, "Ожидает"),
        (STATUS_PROCESSING, "Выполняется"),
        (STATUS_SUCCESS, "Выполнена"),
        (STATUS_FAILED, "Ошибка"),
    ]

    order = models.OneToOneField(
        "sales.Order",
        on_delete=models.CASCADE,
        related_name="sync_task",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )

    attempts = models.PositiveIntegerField(default=0)

    last_error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    started_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    finished_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    next_retry_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "Задача синхронизации с 1С"
        verbose_name_plural = "Задачи синхронизации с 1С"
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.order_id}: {self.status}"