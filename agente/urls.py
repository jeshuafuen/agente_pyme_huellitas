from django.urls import path

from . import views

app_name = "agente"

urlpatterns = [
    path("", views.landing, name="landing"),
    path("privacidad/", views.privacidad, name="privacidad"),
    path("api/chat/", views.api_chat, name="api_chat"),
]
