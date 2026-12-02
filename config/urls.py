"""URLs del proyecto: panel de la dueña (/admin/) y sitio público de la tienda."""
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Huellitas · Panel de la tienda"
admin.site.site_title = "Panel Huellitas"
admin.site.index_title = "Administración de la tienda"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("agente.urls")),
]
