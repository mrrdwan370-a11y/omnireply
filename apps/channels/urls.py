from django.urls import path
from . import views

urlpatterns = [
    path("<str:ctype>/<str:token>/", views.webhook, name="webhook"),
    path("widget/<str:token>.js", views.widget_js, name="widget_js"),
    path("widget/<str:token>/send/", views.widget_send, name="widget_send"),
    path("widget/<str:token>/poll/", views.widget_poll, name="widget_poll"),
]
