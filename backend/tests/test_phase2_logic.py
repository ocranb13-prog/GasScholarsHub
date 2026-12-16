import pytest

from app.services.commission import calc_commission
from app.services.geo import encode_geohash
from app.services.validators import in_ghana, normalize_ghanapost_gps


# ---------- commission: percentage PLUS flat fee ----------

def test_commission_percent_plus_flat():
    # 2 cylinders, GHS 200.00 subtotal, 2.5% + GHS 1.00 per cylinder = 5.00 + 2.00
    assert calc_commission(20000, 2, 250, 100) == 700


def test_commission_rounds_half_up():
    assert calc_commission(1001, 1, 50, 0) == 5      # 5.005 -> 5
    assert calc_commission(1010, 1, 50, 0) == 5      # 5.05  -> 5
    assert calc_commission(1100, 1, 50, 0) == 6      # 5.5   -> 6


def test_commission_zero_config_is_zero():
    assert calc_commission(20000, 2, 0, 0) == 0


def test_commission_never_exceeds_subtotal():
    assert calc_commission(500, 10, 3000, 10000) == 500


@pytest.mark.parametrize("args", [(-1, 1, 0, 0), (1, -1, 0, 0), (1, 1, -1, 0), (1, 1, 0, -1)])
def test_commission_rejects_negative_inputs(args):
    with pytest.raises(ValueError):
        calc_commission(*args)


# ---------- geohash ----------

def test_geohash_known_vector():
    assert encode_geohash(57.64911, 10.40744, 11) == "u4pruydqqvj"


def test_geohash_accra_prefix_is_stable():
    a = encode_geohash(5.6037, -0.1870, 7)
    b = encode_geohash(5.6038, -0.1871, 7)
    assert a[:5] == b[:5] and len(a) == 7


# ---------- GhanaPostGPS ----------

@pytest.mark.parametrize("raw", ["AK-039-5028", "ak 039 5028", "AK0395028", " ak-039-5028 "])
def test_gps_normalises(raw):
    assert normalize_ghanapost_gps(raw) == "AK-039-5028"


def test_gps_four_digit_middle_block():
    assert normalize_ghanapost_gps("GA-1234-5678") == "GA-1234-5678"


@pytest.mark.parametrize("raw", ["", "AK-39-5028", "1234567", "AK-039-502", "A-039-5028", "<script>"])
def test_gps_rejects_bad_format(raw):
    with pytest.raises(ValueError):
        normalize_ghanapost_gps(raw)


# ---------- coordinates ----------

def test_in_ghana():
    assert in_ghana(5.6037, -0.1870)       # Accra
    assert in_ghana(6.6885, -1.6244)       # Kumasi
    assert not in_ghana(51.5, -0.12)       # London
    assert not in_ghana(-0.1870, 5.6037)   # swapped lat/lng
