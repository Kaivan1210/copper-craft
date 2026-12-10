from django.urls import path

from apps.orders import views

app_name = "orders"

urlpatterns = [
    path("", views.order_list, name="order_list"),
    path("checkout/", views.checkout_view, name="checkout"),
    path("<str:order_number>/", views.order_detail, name="order_detail"),
    path("<str:order_number>/invoice/", views.order_invoice, name="order_invoice"),
    path("<str:order_number>/cancel/", views.order_cancel, name="order_cancel"),
]
