import re

from my_app.backend.constans import (
    MAX_EMAIL_LENGTH,
    MAX_PASSWORD_LENGTH,
    MAX_USERNAME_LENGTH,
    MIN_PASSWORD_LENGTH,
    PASSWORD_REGEX_LOWER,
    PASSWORD_REGEX_NUM,
    PASSWORD_REGEX_UPPER,
    USERNAME_PATTERN,
)


def _validate_password_strength(password: str) -> bool:
    """
    Ellenőrzi, hogy a jelszó megfelel-e a biztonsági elvárásoknak:
    - Legalább 8 karakter hosszú
    - Tartalmaz kis- és nagybetűt, valamint számot
    """
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return False

    if not re.search(PASSWORD_REGEX_UPPER, password):
        return False
    if not re.search(PASSWORD_REGEX_LOWER, password):
        return False
    if not re.search(PASSWORD_REGEX_NUM, password):
        return False

    return True


def _is_valid_email(value: str) -> bool:
    if not value or any(ch.isspace() for ch in value):
        return False
    if "@" not in value:
        return False
    local, domain = value.split("@", 1)
    if not local or not domain or "." not in domain:
        return False
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return False
    return True


def is_valid_registration_input(
    email: object, username: object, password: object
) -> bool:
    if (
        not isinstance(email, str)
        or not isinstance(username, str)
        or not isinstance(password, str)
    ):
        return False

    if not email or not username or not password:
        return False

    if (
        len(email) > MAX_EMAIL_LENGTH
        or len(username) > MAX_USERNAME_LENGTH
        or len(password) > MAX_PASSWORD_LENGTH
    ):
        return False

    if not _is_valid_email(email):
        return False

    if not USERNAME_PATTERN.fullmatch(username):
        return False

    return _validate_password_strength(password)


def is_valid_login_input(identifier: object, password: object) -> bool:
    if not isinstance(identifier, str) or not isinstance(password, str):
        return False

    if not identifier or not password:
        return False

    if len(password) > MAX_PASSWORD_LENGTH:
        return False

    if "@" in identifier:
        if len(identifier) > MAX_EMAIL_LENGTH or not _is_valid_email(identifier):
            return False
    else:
        if len(identifier) > MAX_USERNAME_LENGTH or not USERNAME_PATTERN.fullmatch(
            identifier
        ):
            return False

    return True
