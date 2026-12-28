from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from django.views.static import serve

from . import views
from .settings import STATICFILES_DIRS

urlpatterns = [
    path("entrar/", LoginView.as_view(template_name="login.html", redirect_authenticated_user=True), name="login"),
    path("salir/", LogoutView.as_view(), name="logout"),
    path("", views.dashboard, name="dashboard"),
    path("scanner/", views.scanner_results, name="scanner_results"),
    path("solicitudes/", views.trade_requests, name="trade_requests"),
    path("activos/<str:asset>/<str:section>/", views.update_asset, name="update_asset"),
    path("ajustes/mercado/", views.update_market, name="update_market"),
    path("ajustes/", views.update_global, name="update_global"),
    path("static/panel.css", login_not_required(serve), {"path": "panel.css", "document_root": STATICFILES_DIRS[0]}),
    path("static/panel.js", login_not_required(serve), {"path": "panel.js", "document_root": STATICFILES_DIRS[0]}),
]
