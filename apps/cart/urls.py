from django.urls import path

from apps.cart import views

app_name = "cart"

urlpatterns = [
    path("", views.cart_detail, name="cart_detail"),
    path("add/<int:product_id>/", views.add_to_cart, name="add_to_cart"),
    path("buy-now/<int:product_id>/", views.buy_now_view, name="buy_now"),
    path("update/<int:item_id>/", views.update_cart_item, name="update_cart_item"),
    path("remove/<int:item_id>/", views.remove_cart_item, name="remove_cart_item"),
    path("coupon/apply/", views.apply_coupon_view, name="apply_coupon"),
    path("coupon/remove/", views.remove_coupon_view, name="remove_coupon"),
]
