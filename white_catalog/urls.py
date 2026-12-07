from django.urls import path, re_path
from . import api, views

app_name = "white_catalog"

urlpatterns = [
    path("", views.catalog_home, name="home"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("search/", views.barcode_search, name="barcode_search"),
    # Cart
    path("cart/", views.cart_view, name="cart"),
    path("cart/drawer/", views.cart_drawer, name="cart_drawer"),
    path("cart/add/", views.cart_add, name="cart_add"),
    path("cart/update/", views.cart_update, name="cart_update"),
    path("cart/clear/", views.cart_clear, name="cart_clear"),
    # Checkout & orders
    path("checkout/", views.checkout, name="checkout"),
    path("orders/", views.order_list, name="order_list"),
    path("orders/<str:order_number>/export/", views.export_order_excel, name="export_order"),
    path("orders/<str:order_number>/", views.order_confirm, name="order_confirm"),
    # Staff: browse the catalog as a customer to build an order on their behalf
    path("staff/login-as/<int:user_id>/", views.admin_login_as_customer, name="admin_login_as"),
    path("staff/stop-login-as/", views.admin_stop_impersonation, name="admin_stop_login_as"),
    # Product data export for customer site integration
    path("export/products/", views.export_products_excel, name="export_products"),
    path("export/store-import/", views.export_store_import_csv, name="export_store_import"),
    # JSON API for the desktop app (token-authenticated) — must come before the slug catch-alls
    path("api/export-meta/", api.export_meta, name="api_export_meta"),
    path("api/variants/import/", api.import_variants, name="api_import_variants"),
    path("api/orders/<str:order_number>/lines/", api.order_lines, name="api_order_lines"),
    # Standalone subcategory — must come before category_detail
    re_path(r"^product/(?P<subcategory_slug>[\w\-]+)/$", views.standalone_subcategory_detail, name="standalone_subcategory_detail"),
    re_path(r"^(?P<category_slug>[\w\-]+)/$", views.category_detail, name="category_detail"),
    re_path(r"^(?P<category_slug>[\w\-]+)/(?P<subcategory_slug>[\w\-]+)/$", views.subcategory_detail, name="subcategory_detail"),
]

