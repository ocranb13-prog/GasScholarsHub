"""Helpers for staff/partner accounts created by a Super Admin.

Login identifier rules
  * An account signs in with EITHER a real email address OR a username, never both.
  * Firebase Authentication only understands emails, so a username account gets an internal login email
    `<username>@username.gsh.invalid`. `.invalid` is a reserved top-level domain that can never be registered,
    so a password-reset email sent to that address can never reach anyone. Those accounts reset passwords
    through the Super Admin instead of email.
  * The browser applies the same mapping (frontend/shared/js/config.js) so no lookup endpoint is needed and no
    email address is ever revealed for a username.
"""
import re

USERNAME_DOMAIN = "username.gsh.invalid"
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{3,31}$")

# Names that could be used to impersonate the platform or its staff.
RESERVED_USERNAMES = frozenset(
    {"admin", "administrator", "root", "superadmin", "super.admin", "support", "help", "security",
     "gsh", "gashub", "scholarshub", "system", "staff", "owner", "billing", "paystack", "arkesel"}
)

CREATABLE_ROLES = ("admin", "station_admin", "sales_staff", "delivery_operator")
STATION_ROLES = ("station_admin", "sales_staff")
ACCOUNT_STATUSES = ("active", "suspended", "deactivated")


def normalize_username(raw: str) -> str:
    username = (raw or "").strip().lower()
    if not USERNAME_PATTERN.match(username):
        raise ValueError("Username must be 4 to 32 characters: letters, numbers, dot, dash or underscore.")
    if username in RESERVED_USERNAMES:
        raise ValueError("That username is reserved. Choose another.")
    return username


def username_login_email(username: str) -> str:
    return f"{username}@{USERNAME_DOMAIN}"
