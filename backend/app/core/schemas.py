import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, model_validator

# ASCII control characters (null bytes, newlines, escape codes...) have no place in names, addresses or notes.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Fields whose value must reach Firebase exactly as typed (stripping would break sign-in).
_VERBATIM_KEYS = {"password", "confirmPassword", "newPassword", "temporaryPassword"}

_WEAK = ("password", "12345678", "qwertyuiop", "gasscholars", "scholarshub")


def _clean(value):
    if isinstance(value, str):
        return _CONTROL.sub("", value)
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {k: (v if k in _VERBATIM_KEYS else _clean(v)) for k, v in value.items()}
    return value


class StrictModel(BaseModel):
    """Base for every request body.

    * extra="forbid": unknown fields are rejected (no mass-assignment, e.g. a client sending "role": "super_admin").
    * strips surrounding whitespace on text fields.
    * removes control characters before validation.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _sanitize(cls, data):
        return _clean(data) if isinstance(data, dict) else data


def _check_strength(value: str) -> str:
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("Password must contain at least one letter and one number.")
    lowered = value.lower()
    if any(w in lowered for w in _WEAK) or len(set(value)) < 5:
        raise ValueError("Password is too easy to guess. Choose something less predictable.")
    return value


# Passwords are never trimmed or altered; Firebase hashes them (scrypt) and we never store them.
StrongPassword = Annotated[
    str,
    StringConstraints(strip_whitespace=False, min_length=12, max_length=128),
    AfterValidator(_check_strength),
]


# A password typed a second time (confirmation). Never trimmed; compared with the first by the endpoint.
PasswordText = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=128)]
