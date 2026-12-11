from __future__ import annotations

from ._shared import passthrough


def format_login_response(data: dict) -> dict:
    return passthrough(data)


def format_logout_response(data: dict) -> dict:
    return passthrough(data)


def format_auth_me(data: dict) -> dict:
    return passthrough(data)


def format_password_change_response(data: dict) -> dict:
    return passthrough(data)


def format_mail_hook_response(data: dict) -> dict:
    return passthrough(data)
