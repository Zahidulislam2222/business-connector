"""Addresses of the owner's pages. /mcp and the OAuth addresses belong to the MCP library (server/asgi.py)."""

from django.urls import path, re_path

from connector import views

PROVIDER = r"(?P<provider>hubspot|google|stripe)"
SIGN_IN = r"(?P<provider>hubspot|google)"

urlpatterns = [
    path("", views.simple("front"), name="front"),
    path("help", views.simple("help"), name="help"),
    path("privacy", views.simple("privacy"), name="privacy"),
    path("healthz", views.healthz),
    path("readyz", views.readyz),
    path("signin", views.sign_in, name="signin"),
    path("signout", views.sign_out, name="signout"),
    path("welcome/<str:token>", views.welcome, name="welcome"),
    path("home", views.home, name="home"),
    path("allow", views.allow, name="allow"),
    path("actions/<uuid:action_id>", views.action, name="action"),
    path("actions/<uuid:action_id>/approve", views.approve, name="approve"),
    path("actions/<uuid:action_id>/refuse", views.refuse, name="refuse"),
    path("activity", views.activity, name="activity"),
    path("connections", views.connections, name="connections"),
    path("connections/stripe/key", views.stripe_key, name="stripe_key"),
    re_path(rf"^connections/{SIGN_IN}/connect$", views.connect, name="connect"),
    re_path(rf"^connections/{SIGN_IN}/callback$", views.connected, name="connected"),
    re_path(rf"^connections/{PROVIDER}/disconnect$", views.disconnect, name="disconnect"),
    path("claude/<uuid:grant_id>/remove", views.remove_claude, name="remove_claude"),
]
handler404 = "connector.views.not_found"
handler500 = "connector.views.server_error"
