import re

_GH_MOBILE = re.compile(r"^233[235]\d{8}$")


def normalize_gh_phone(raw: str) -> str:
    """Return a Ghana mobile number in 233XXXXXXXXX form, or raise ValueError.

    Accepts: 0244123456, 244123456, +233244123456, 233 24 412 3456, 00233244123456.
    """
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00233"):
        digits = digits[2:]
    if digits.startswith("233") and len(digits) == 12:
        number = digits
    elif digits.startswith("0") and len(digits) == 10:
        number = "233" + digits[1:]
    elif len(digits) == 9:
        number = "233" + digits
    else:
        raise ValueError("Invalid Ghana phone number")

    if not _GH_MOBILE.match(number):
        raise ValueError("Invalid Ghana mobile number")
    return number
