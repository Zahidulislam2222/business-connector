"""Django's check against forms that another website sends through the owner's browser."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.http import HttpRequest, HttpResponseForbidden
from django.middleware.csrf import CsrfViewMiddleware

from connector.sessions import brings_session

APP_PATHS = ("/api/v1/", "/app/token")


class FormCheck(CsrfViewMiddleware):
    """The check runs on every page, and on an address of the apps as soon as the request brings a browser session.

    The apps have no cookies. Such a request holds only what the app itself wrote and signed, so there is nothing
    that another website could make a browser add, and no form that could carry Django's secret. Files do not pass
    here: api/streams.py has the same rule.
    """

    def process_view(
        self, request: HttpRequest, callback: Callable[..., Any], callback_args: Any, callback_kwargs: Any
    ) -> HttpResponseForbidden | None:
        if request.path.startswith(APP_PATHS) and not brings_session(request.COOKIES):
            return None
        return super().process_view(request, callback, callback_args, callback_kwargs)
