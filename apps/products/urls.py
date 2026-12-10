from django.urls import path

from apps.products import views

app_name = "products"

urlpatterns = [
    path("", views.product_list, name="product_list"),
    path("wishlist/", views.wishlist_view, name="wishlist"),
    path("wishlist/toggle/<int:product_id>/", views.toggle_wishlist, name="toggle_wishlist"),
    path("wishlist/move-to-cart/<int:product_id>/", views.move_wishlist_to_cart, name="move_wishlist_to_cart"),
    path("category/<slug:category_slug>/", views.product_list, name="category_detail"),
    path("<slug:slug>/", views.product_detail, name="product_detail"),
]
