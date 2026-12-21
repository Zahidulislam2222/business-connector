"""Addresses of the owner's pages. The Claude and health addresses are in server/asgi.py."""

from django.urls import path, re_path

from connector import views

PROVIDER = r"(?P<provider>hubspot|google|stripe)"
SIGN_IN = r"(?P<provider>hubspot|google)"
BY_KEY = r"(?P<provider>hubspot|stripe)"

urlpatterns = [
    path("", views.simple("front"), name="front"),
    path("help", views.simple("help"), name="help"),
    path("privacy", views.simple("privacy"), name="privacy"),
    path("terms", views.simple("terms"), name="terms"),
    path("signin", views.sign_in, name="signin"),
    path("signout", views.sign_out, name="signout"),
    path("welcome/<str:token>", views.welcome, name="welcome"),
    path("home", views.home, name="home"),
    path("allow", views.allow, name="allow"),
    path("actions/<uuid:action_id>", views.action, name="action"),
    path("actions/<uuid:action_id>/approve", views.approve, name="approve"),
    path("actions/<uuid:action_id>/refuse", views.refuse, name="refuse"),
    path("actions/<uuid:action_id>/close", views.close, name="close"),
    path("activity", views.activity, name="activity"),
    path("connections", views.connections, name="connections"),
    re_path(rf"^connections/{BY_KEY}/key$", views.use_key, name="use_key"),
    re_path(rf"^connections/{SIGN_IN}/connect$", views.connect, name="connect"),
    re_path(rf"^connections/{SIGN_IN}/callback$", views.connected, name="connected"),
    re_path(rf"^connections/{PROVIDER}/disconnect$", views.disconnect, name="disconnect"),
    path("claude/<uuid:grant_id>/remove", views.remove_claude, name="remove_claude"),
]
handler404 = "connector.views.not_found"
handler500 = "connector.views.server_error"
