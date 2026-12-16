import pytest

from app.core.errors import AppError
from app.deps.auth import CurrentUser
from app.deps.roles import check_partner_scope, check_role, check_station_scope
from app.services.phone import normalize_gh_phone


def user(role, station_id=None, partner_id=None):
    return CurrentUser(uid="u1", role=role, station_id=station_id, partner_id=partner_id)


# ---------- phone ----------

@pytest.mark.parametrize(
    "raw",
    ["0244123456", "244123456", "+233244123456", "233 24 412 3456", "00233244123456", "024-412-3456"],
)
def test_phone_valid_formats(raw):
    assert normalize_gh_phone(raw) == "233244123456"


@pytest.mark.parametrize("raw", ["", "123", "0144123456", "02441234", "abcdefghij", "+44 7911 123456"])
def test_phone_invalid(raw):
    with pytest.raises(ValueError):
        normalize_gh_phone(raw)


# ---------- roles ----------

def test_check_role_allows_listed_role():
    check_role(user("super_admin"), ("super_admin",))


@pytest.mark.parametrize("role", ["station_admin", "sales_staff", "delivery_operator", "customer"])
def test_check_role_blocks_other_roles(role):
    with pytest.raises(AppError) as exc:
        check_role(user(role), ("super_admin",))
    assert exc.value.status == 403


# ---------- station scope ----------

def test_super_admin_can_access_any_station():
    check_station_scope(user("super_admin"), "station-9")


@pytest.mark.parametrize("role", ["station_admin", "sales_staff"])
def test_station_staff_only_own_station(role):
    check_station_scope(user(role, station_id="s1"), "s1")
    with pytest.raises(AppError) as exc:
        check_station_scope(user(role, station_id="s1"), "s2")
    assert exc.value.code == "wrong_station"


@pytest.mark.parametrize("role", ["customer", "delivery_operator"])
def test_other_roles_never_pass_station_scope(role):
    with pytest.raises(AppError):
        check_station_scope(user(role, station_id="s1"), "s1")


def test_station_staff_without_station_is_blocked():
    with pytest.raises(AppError):
        check_station_scope(user("sales_staff", station_id=None), "s1")


# ---------- partner scope ----------

def test_delivery_operator_only_own_partner_profile():
    check_partner_scope(user("delivery_operator", partner_id="p1"), "p1")
    with pytest.raises(AppError):
        check_partner_scope(user("delivery_operator", partner_id="p1"), "p2")
    with pytest.raises(AppError):
        check_partner_scope(user("customer"), "p1")
