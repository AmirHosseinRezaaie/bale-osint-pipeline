"""Interactive login isolated from every other phase."""
from __future__ import annotations

import re

from .config import save_token


def login(phone: str | None = None, save: bool = True) -> str:
    from bale import auth

    if not phone:
        phone = input("Bale phone number (international format, without +): ").strip()
    digits = re.sub(r"\D", "", phone or "")
    if not digits:
        raise ValueError("Invalid phone number.")
    result = auth.login(int(digits), lambda: input("Bale verification code: ").strip())
    token = result.access_token
    if save:
        save_token(token)
    return token
