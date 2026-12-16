import re

_GPS = re.compile(r"^([A-Z]{2,3})(\d{3,4})(\d{4})$")


def normalize_ghanapost_gps(raw: str) -> str:
    """'ak 039 5028' / 'AK0395028' -> 'AK-039-5028'. Raises ValueError if the format is wrong.
    This validates FORMAT only; it does not prove the address exists (no public lookup API is assumed)."""
    cleaned = re.sub(r"[\s-]", "", (raw or "").upper())
    m = _GPS.match(cleaned)
    if not m:
        raise ValueError("Invalid GhanaPostGPS address")
    return "-".join(m.groups())


def in_ghana(lat: float, lng: float) -> bool:
    """Rough bounding box of Ghana, to catch swapped or wrong coordinates."""
    return 4.5 <= lat <= 11.3 and -3.4 <= lng <= 1.3
