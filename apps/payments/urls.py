from django.urls import path

from apps.payments import views

app_name = "payments"

urlpatterns = [
    path("upi/<str:order_number>/", views.upi_payment_view, name="upi_payment"),
    path("upi/<str:order_number>/whatsapp/", views.upi_whatsapp_redirect, name="upi_whatsapp"),
    path("screenshot/<int:screenshot_id>/", views.view_payment_screenshot, name="view_screenshot"),
    path("checkout/<str:order_number>/", views.payment_checkout, name="payment_checkout"),
    path("callback/<str:order_number>/", views.razorpay_callback, name="razorpay_callback"),
    path("cancel/<str:order_number>/", views.razorpay_cancel_or_fail, name="razorpay_cancel"),
    path("webhook/razorpay/", views.razorpay_webhook, name="razorpay_webhook"),
    path("status/<str:order_number>/", views.payment_status, name="payment_status"),
]
