from django.urls import path

from . import views


urlpatterns = [
    path(
        "",
        views.order_list,
        name="order_list",
    ),

    path(
        "create/",
        views.order_create,
        name="order_create",
    ),

    path(
        "<uuid:order_id>/",
        views.order_detail,
        name="order_detail",
    ),

    path(
        "api/order/<uuid:order_id>/sync-status/",
        views.order_sync_status,
        name="order_sync_status",
    ),

    path(
        "api/customer/<str:customer_id>/options/",
        views.customer_options,
        name="customer_options",
    ),
    path(
        "api/customer/<str:customer_id>/products/",
        views.customer_products,
        name="customer_products",
    ),
    path(
        "api/customer/<str:customer_id>/promotions/",
        views.customer_promotions,
        name="customer_promotions",
    ),
    path(
        "api/customer/<str:customer_id>/promotions/evaluate/",
        views.evaluate_promotions,
        name="evaluate_promotions",
    ),
    path(
        "api/customer/<str:customer_id>/promotions/apply/",
        views.apply_promotion,
        name="apply_promotion",
    ),
    path(
        "api/customer/<str:customer_id>/shipping-options/",
        views.shipping_options,
        name="shipping_options",
    ),
    path(
        "api/customers/",
        views.available_customers,
        name="available_customers",
    ),
    path(
        "api/draft/",
        views.create_order_draft,
        name="create_order_draft",
    ),
    path(
        "api/draft/<uuid:order_id>/items/",
        views.save_draft_items,
        name="save_draft_items",
    ),
    path(
        "api/draft/<uuid:order_id>/promotions/",
        views.save_draft_promotions,
        name="save_draft_promotions",
    ),
    path(
        "api/draft/<uuid:order_id>/shipping/",
        views.save_draft_shipping,
        name="save_draft_shipping",
    ),
    path(
        "api/draft/<uuid:order_id>/confirm/",
        views.confirm_order_draft,
        name="confirm_order_draft",
    ),
    path(
        "<uuid:order_id>/edit/",
        views.order_draft_edit,
        name="order_draft_edit",
    ),
    path(
        "api/draft/<uuid:order_id>/state/",
        views.order_draft_state,
        name="order_draft_state",
    ),    
]