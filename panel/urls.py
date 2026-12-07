from django.urls import path
from django.views.static import serve

from . import views
from .settings import STATICFILES_DIRS

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("scanner/", views.scanner_results, name="scanner_results"),
    path("solicitudes/", views.trade_requests, name="trade_requests"),
    path("activos/<str:asset>/<str:section>/", views.update_asset, name="update_asset"),
    path("ajustes/", views.update_global, name="update_global"),
    path("static/panel.css", serve, {"path": "panel.css", "document_root": STATICFILES_DIRS[0]}),
    path("static/panel.js", serve, {"path": "panel.js", "document_root": STATICFILES_DIRS[0]}),
]
