from django.urls import path

from apps.reviews import views

app_name = "reviews"

urlpatterns = [
    path("submit/<slug:slug>/", views.submit_review, name="submit_review"),
]
