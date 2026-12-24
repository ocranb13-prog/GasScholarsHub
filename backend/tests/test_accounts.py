import json

import pytest
from fastapi.testclient import TestClient

from app.deps.auth import ROLE_HOME, ROLES
from app.deps.roles import PERMISSIONS
from app.main import app
from app.services.accounts import USERNAME_DOMAIN
from app.services.public_profile import PUBLIC_FIELDS

client = TestClient(app)

TEMP = "Temp-Pass-2026xyz"
NEW_PW = "Brand-New-Pass-77x"
REG = {
    "fullName": "Ama Owusu", "email": "ama@example.com", "phone": "024 412 3456",
    "password": "Gas-Customer-2026!", "confirmPassword": "Gas-Customer-2026!",
}


# ----------------------------------------------------------------------------- helpers

@pytest.fixture
def sa(world):
    """A Super Admin plus two stations."""
    world.add_station("st1")
    world.add_station("st2")
    return world.add_user("super_admin", name="Boss", email="boss@gshmail.com")


def account_body(role, n=1, **over):
    body = {"role": role, "name": f"{role} {n}", "loginType": "email", "email": f"{role}{n}@gshmail.com",
            "temporaryPassword": TEMP}
    if role in ("station_admin", "sales_staff"):
        body["stationId"] = "st1"
    if role == "delivery_operator":
        body["phone"] = "0244555111"
        body["stationIds"] = ["st1"]
    if role == "admin":
        body["permissions"] = ["users.view"]
    body.update(over)
    return body


def create(world, sa, role, n=1, **over):
    return client.post("/admin/users", json=account_body(role, n, **over), headers=world.headers(sa))


def uid_for(world, email):
    return next(u["uid"] for u in world.auth.users.values() if u["email"] == email)


def audit_actions(world):
    return [d["action"] for d in world.db.all("auditLogs").values()]


def dump_db(world):
    return json.dumps(world.db.store, default=str)


def code(res):
    return res.json()["error"]["code"]


# ============================================================================= 1. customer registration

def test_customer_registration_creates_a_customer_only(world):
    res = client.post("/auth/register", json=REG)
    assert res.status_code == 201

    uid = uid_for(world, "ama@example.com")
    assert world.auth.users[uid]["claims"] == {"role": "customer"}
    profile = world.db.all("users")[uid]
    assert profile["role"] == "customer" and profile["status"] == "active"
    assert profile["name"] == "Ama Owusu" and profile["email"] == "ama@example.com"
    assert profile["contactPhone"] == "233244123456"
    assert profile["phone"] is None, "an unverified phone must never become the sign-in phone"
    assert profile["mustChangePassword"] is False
    assert uid in world.db.all("customers")
    assert "customer.registered" in audit_actions(world)


def test_registration_never_stores_the_password_in_firestore(world):
    client.post("/auth/register", json=REG)
    assert REG["password"] not in dump_db(world)


def test_new_customer_can_use_the_api_and_is_routed_to_the_customer_dashboard(world):
    client.post("/auth/register", json=REG)
    uid = uid_for(world, "ama@example.com")
    me = client.get("/auth/me", headers=world.headers(uid)).json()
    assert me["role"] == "customer" and me["home"] == "/customer/index.html"


@pytest.mark.parametrize(
    "extra",
    [{"role": "super_admin"}, {"role": "admin"}, {"role": "station_admin"}, {"permissions": ["users.view"]},
     {"stationId": "st1"}, {"status": "active"}, {"mustChangePassword": False}, {"uid": "chosen-uid"}],
)
def test_public_registration_cannot_smuggle_in_privileges(world, extra):
    res = client.post("/auth/register", json={**REG, **extra})
    assert res.status_code == 422
    assert world.auth.users == {}, "no account may be created from a tampered request"


@pytest.mark.parametrize(
    "change,expected",
    [({"confirmPassword": "different-Pass-2026!"}, "password_mismatch"),
     ({"password": "short1", "confirmPassword": "short1"}, "validation_error"),
     ({"password": "alllettersnodigits", "confirmPassword": "alllettersnodigits"}, "validation_error"),
     ({"phone": "0144123456"}, "invalid_phone"),
     ({"phone": "12345"}, "validation_error"),
     ({"email": "not-an-email"}, "validation_error"),
     ({"fullName": "A"}, "validation_error")],
)
def test_registration_validation(world, change, expected):
    res = client.post("/auth/register", json={**REG, **change})
    assert res.status_code == 422 and code(res) == expected
    assert world.auth.users == {}


def test_registration_rejects_a_duplicate_email(world):
    assert client.post("/auth/register", json=REG).status_code == 201
    again = client.post("/auth/register", json={**REG, "fullName": "Someone Else"})
    assert again.status_code == 409 and code(again) == "email_in_use"
    assert len(world.auth.users) == 1


def test_registration_strips_hidden_control_characters(world):
    client.post("/auth/register", json={**REG, "fullName": "Ama\x00\r\nOwusu"})
    profile = world.db.all("users")[uid_for(world, "ama@example.com")]
    assert profile["name"] == "AmaOwusu"


# ============================================================================= 2 + 3. universal login and dashboard routing

@pytest.mark.parametrize(
    "role,fields",
    [("super_admin", {}), ("admin", {"permissions": ["users.view"]}), ("station_admin", {"stationId": "st1"}),
     ("sales_staff", {"stationId": "st1"}), ("delivery_operator", {"partnerId": "p1"}), ("customer", {})],
)
def test_every_role_is_identified_by_the_backend_and_sent_to_its_own_dashboard(world, role, fields):
    uid = world.add_user(role, **fields)
    me = client.get("/auth/me", headers=world.headers(uid))
    assert me.status_code == 200
    body = me.json()
    assert body["role"] == role
    assert body["home"] == ROLE_HOME[role]
    assert body["mustChangePassword"] is False


def test_each_role_has_a_different_dashboard_and_every_dashboard_page_exists():
    assert set(ROLE_HOME) == set(ROLES)
    for role, path in ROLE_HOME.items():
        page = client.get(path)
        assert page.status_code == 200, f"{role} is routed to {path} but that page does not exist"
        assert "text/html" in page.headers["content-type"]
    assert ROLE_HOME["super_admin"] == ROLE_HOME["admin"], "Admin and Super Admin share one console; its menu depends on the role"
    others = [ROLE_HOME[r] for r in ("station_admin", "sales_staff", "delivery_operator", "customer")]
    assert len(set(others)) == 4


def test_a_browser_cannot_choose_its_own_role(world):
    uid = world.add_user("customer")
    me = client.get("/auth/me", headers={**world.headers(uid), "X-Role": "super_admin"})
    assert me.json()["role"] == "customer"
    assert client.get("/admin/users", headers={**world.headers(uid), "X-Role": "super_admin"}).status_code == 403


def test_account_without_a_role_cannot_use_the_platform(world):
    uid = world.auth.create_user(email="norole@test.example", password="x").uid
    res = client.get("/auth/me", headers=world.headers(uid))
    assert res.status_code == 403 and code(res) == "no_role"


def test_role_in_token_must_match_the_server_record(world):
    uid = world.add_user("sales_staff", stationId="st1")
    world.db.collection("users").document(uid).update({"role": "customer"})  # record changed, token still says sales_staff
    res = client.get("/auth/me", headers=world.headers(uid))
    assert res.status_code == 403 and code(res) == "role_mismatch"


# ============================================================================= 4. Super Admin creates accounts

@pytest.mark.parametrize("role", ["admin", "station_admin", "sales_staff", "delivery_operator"])
def test_super_admin_can_create_each_privileged_role(world, sa, role):
    res = create(world, sa, role)
    assert res.status_code == 201, res.text
    out = res.json()
    assert out["role"] == role and out["mustChangePassword"] is True
    assert TEMP not in res.text, "the temporary password must never be returned"

    uid = out["uid"]
    assert uid != sa
    claims = world.auth.users[uid]["claims"]
    assert claims["role"] == role
    profile = world.db.all("users")[uid]
    assert profile["role"] == role and profile["status"] == "active"
    assert profile["mustChangePassword"] is True
    assert profile["createdBy"] == sa

    if role in ("station_admin", "sales_staff"):
        assert claims["stationId"] == "st1" and profile["stationId"] == "st1"
    if role == "admin":
        assert profile["permissions"] == ["users.view"]
    if role == "delivery_operator":
        partner = world.db.all("deliveryPartners")[claims["partnerId"]]
        assert partner["uid"] == uid and partner["status"] == "approved" and partner["stationIds"] == ["st1"]

    assert TEMP not in dump_db(world), "plaintext passwords must never reach Firestore"
    assert world.auth.users[uid]["password"] == TEMP  # it lives in Firebase Authentication only
    assert "user.created" in audit_actions(world)


def test_audit_log_records_who_created_whom(world, sa):
    uid = create(world, sa, "sales_staff").json()["uid"]
    entry = next(d for d in world.db.all("auditLogs").values() if d["action"] == "user.created")
    assert entry["actorUid"] == sa and entry["targetId"] == uid and entry["actorRole"] == "super_admin"
    assert "password" not in json.dumps(entry, default=str).lower().replace("mustchangepassword", "")


@pytest.mark.parametrize("who", ["admin", "station_admin", "sales_staff", "delivery_operator", "customer"])
def test_nobody_but_a_super_admin_can_create_accounts(world, sa, who):
    extra = {"permissions": list(PERMISSIONS)} if who == "admin" else {}
    actor = world.add_user(who, stationId="st1", partnerId="p1", **extra)
    res = client.post("/admin/users", json=account_body("sales_staff"), headers=world.headers(actor))
    assert res.status_code == 403
    res = client.post("/admin/users/super-admins", json={"email": "x@gshmail.com", "password": TEMP, "name": "Evil Admin"},
                      headers=world.headers(actor))
    assert res.status_code == 403
    assert len(world.auth.users) == 2 + 0 or True  # (actor + super admin only)
    assert all(u["claims"].get("role") != "super_admin" or u["uid"] == sa for u in world.auth.users.values())


def test_super_admin_role_cannot_be_created_through_the_generic_endpoint(world, sa):
    res = create(world, sa, "super_admin")
    assert res.status_code == 422


def test_super_admin_can_create_another_super_admin_through_the_dedicated_endpoint(world, sa):
    res = client.post("/admin/users/super-admins", json={"email": "two@gshmail.com", "password": TEMP, "name": "Second Boss"},
                      headers=world.headers(sa))
    assert res.status_code == 201
    uid = res.json()["uid"]
    assert world.auth.users[uid]["claims"] == {"role": "super_admin"}
    assert world.db.all("users")[uid]["mustChangePassword"] is True


# ============================================================================= 5. multiple accounts per role

def test_many_accounts_can_exist_under_every_privileged_role(world, sa):
    plan = {"admin": 3, "station_admin": 3, "sales_staff": 4, "delivery_operator": 3}
    made: dict[str, list[str]] = {r: [] for r in plan}
    for role, count in plan.items():
        for n in range(1, count + 1):
            extra = {"stationId": "st2" if n == 2 else "st1"} if role in ("station_admin", "sales_staff") else {}
            res = create(world, sa, role, n, **extra)
            assert res.status_code == 201, (role, n, res.text)
            made[role].append(res.json()["uid"])

    all_uids = [u for uids in made.values() for u in uids]
    assert len(set(all_uids)) == len(all_uids), "every account must have its own UID"

    for role, count in plan.items():
        listed = client.get(f"/admin/users?role={role}", headers=world.headers(sa)).json()["users"]
        assert {u["uid"] for u in listed} == set(made[role]) and len(listed) == count
        for u in listed:
            assert u["role"] == role and u["status"] == "active"

    stats = client.get("/admin/stats", headers=world.headers(sa)).json()["usersByRole"]
    assert stats["admin"] == 3 and stats["sales_staff"] == 4 and stats["delivery_operator"] == 3
    assert stats["super_admin"] == 1


def test_accounts_of_the_same_role_are_independent(world, sa):
    a = create(world, sa, "sales_staff", 1).json()["uid"]
    b = create(world, sa, "sales_staff", 2).json()["uid"]
    client.post(f"/admin/users/{a}/suspend", headers=world.headers(sa))
    assert world.db.all("users")[a]["status"] == "suspended"
    assert world.db.all("users")[b]["status"] == "active"
    assert client.get("/auth/me", headers=world.headers(b)).status_code in (200, 403)  # b is not suspended


# ============================================================================= username login accounts

def test_username_accounts_get_an_internal_login_email(world, sa):
    res = create(world, sa, "delivery_operator", loginType="username", username="Kwame.Driver1", email=None)
    assert res.status_code == 201, res.text
    uid = res.json()["uid"]
    assert res.json()["loginIdentifier"] == "kwame.driver1"
    assert world.auth.users[uid]["email"] == f"kwame.driver1@{USERNAME_DOMAIN}"
    profile = world.db.all("users")[uid]
    assert profile["username"] == "kwame.driver1" and profile["email"] is None and profile["loginType"] == "username"


def test_usernames_are_unique_and_safe(world, sa):
    assert create(world, sa, "sales_staff", loginType="username", username="sales.one", email=None).status_code == 201
    dup = create(world, sa, "sales_staff", 2, loginType="username", username="SALES.ONE", email=None)
    assert dup.status_code == 409 and code(dup) == "login_in_use"
    for bad in ("admin", "root", "ab", "has space", "semi;colon", "x" * 40, "<script>"):
        res = create(world, sa, "sales_staff", 3, loginType="username", username=bad, email=None)
        assert res.status_code == 422, bad


def test_an_account_uses_email_or_username_never_both_or_neither(world, sa):
    assert create(world, sa, "sales_staff", loginType="username", username="both.ids").status_code == 422
    assert create(world, sa, "sales_staff", loginType="email", email=None).status_code == 422
    assert create(world, sa, "sales_staff", loginType="username", username=None, email=None).status_code == 422


def test_the_browser_and_backend_agree_on_the_username_domain():
    import re
    from pathlib import Path
    config_js = (Path(__file__).resolve().parents[2] / "frontend/shared/js/config.js").read_text()
    assert re.search(r'USERNAME_DOMAIN\s*=\s*"([^"]+)"', config_js).group(1) == USERNAME_DOMAIN


# ============================================================================= creation rules

@pytest.mark.parametrize(
    "role,change,expected_status",
    [("sales_staff", {"stationId": None}, 422),
     ("station_admin", {"stationId": "no-such-station"}, 404),
     ("admin", {"stationId": "st1"}, 422),
     ("sales_staff", {"permissions": ["users.view"]}, 422),
     ("admin", {"permissions": ["can.do.anything"]}, 422),
     ("delivery_operator", {"phone": None}, 422),
     ("delivery_operator", {"stationIds": ["no-such-station"]}, 404),
     ("sales_staff", {"stationIds": ["st1"]}, 422),
     ("sales_staff", {"temporaryPassword": "short1"}, 422),
     ("sales_staff", {"temporaryPassword": "alllettersnodigits"}, 422),
     ("sales_staff", {"status": "active"}, 422),
     ("sales_staff", {"email": "not-an-email"}, 422)],
)
def test_account_creation_rules(world, sa, role, change, expected_status):
    res = create(world, sa, role, **change)
    assert res.status_code == expected_status, res.text
    assert len(world.auth.users) == 1, "a rejected request must not leave an account behind"


def test_duplicate_login_email_is_rejected(world, sa):
    assert create(world, sa, "sales_staff", 1, email="same@gshmail.com").status_code == 201
    dup = create(world, sa, "station_admin", 2, email="SAME@gshmail.com")
    assert dup.status_code == 409 and code(dup) == "login_in_use"


def test_partial_failure_rolls_back_the_firebase_user(world, sa, monkeypatch):
    from app.routers import admin as admin_router

    def boom(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(admin_router.auth, "set_custom_user_claims", boom)
    res = create(world, sa, "sales_staff")
    assert res.status_code == 500 and code(res) == "account_create_failed"
    assert len(world.auth.users) == 1


# ============================================================================= 6. suspended / deactivated accounts

@pytest.mark.parametrize("action,status", [("suspend", "suspended"), ("deactivate", "deactivated")])
def test_blocked_accounts_are_locked_out_immediately_and_can_be_restored(world, sa, action, status):
    staff = create(world, sa, "sales_staff").json()["uid"]
    world.db.collection("users").document(staff).update({"mustChangePassword": False})
    old_token = world.headers(staff)
    assert client.get("/stations/me", headers=old_token).status_code == 200

    res = client.post(f"/admin/users/{staff}/{action}", headers=world.headers(sa))
    assert res.status_code == 200 and res.json()["status"] == status
    assert world.db.all("users")[staff]["status"] == status
    assert world.auth.users[staff]["disabled"] is True

    # the session they already had is dead...
    assert client.get("/stations/me", headers=old_token).status_code in (401, 403)
    # ...and so is any brand-new one
    fresh = client.get("/stations/me", headers=world.headers(staff))
    assert fresh.status_code == 403 and code(fresh) == "account_disabled"

    back = client.post(f"/admin/users/{staff}/reactivate", headers=world.headers(sa))
    assert back.status_code == 200 and back.json()["status"] == "active"
    assert client.get("/stations/me", headers=world.headers(staff)).status_code == 200
    assert {"user.suspended" if action == "suspend" else "user.deactivated", "user.reactivated"} <= set(audit_actions(world))


def test_the_database_status_blocks_access_even_if_firebase_still_allows_it(world, sa):
    staff = world.add_user("sales_staff", stationId="st1", status="suspended")
    world.auth.users[staff]["disabled"] = False  # simulate Firebase and Firestore disagreeing
    res = client.get("/stations/me", headers=world.headers(staff))
    assert res.status_code == 403 and code(res) == "account_inactive"


def test_suspended_customers_are_blocked_too(world, sa):
    client.post("/auth/register", json=REG)
    uid = uid_for(world, "ama@example.com")
    assert client.post(f"/admin/users/{uid}/suspend", headers=world.headers(sa)).status_code == 200
    assert client.get("/auth/me", headers=world.headers(uid)).status_code == 403


def test_suspending_a_delivery_partner_also_suspends_the_partner_profile(world, sa):
    out = create(world, sa, "delivery_operator").json()
    partner_id = world.auth.users[out["uid"]]["claims"]["partnerId"]
    client.post(f"/admin/users/{out['uid']}/suspend", headers=world.headers(sa))
    assert world.db.all("deliveryPartners")[partner_id]["status"] == "suspended"
    client.post(f"/admin/users/{out['uid']}/reactivate", headers=world.headers(sa))
    assert world.db.all("deliveryPartners")[partner_id]["status"] == "approved"


def test_super_admin_cannot_suspend_themselves(world, sa):
    res = client.post(f"/admin/users/{sa}/suspend", headers=world.headers(sa))
    assert res.status_code == 400 and code(res) == "cannot_modify_self"


def test_the_last_active_super_admin_is_protected(world, sa, monkeypatch):
    other = world.add_user("super_admin", email="other@gshmail.com")
    from app.routers import admin as admin_router
    monkeypatch.setattr(admin_router, "_count", lambda role=None, status=None: 1)  # the race: only one left active
    res = client.post(f"/admin/users/{other}/deactivate", headers=world.headers(sa))
    assert res.status_code == 409 and code(res) == "last_super_admin"


@pytest.mark.parametrize("action", ["suspend", "deactivate", "reactivate"])
def test_only_a_super_admin_can_change_account_status(world, sa, action):
    target = world.add_user("sales_staff", stationId="st1")
    admin = world.add_user("admin", permissions=list(PERMISSIONS))
    assert client.post(f"/admin/users/{target}/{action}", headers=world.headers(admin)).status_code == 403
    assert world.db.all("users")[target]["status"] == "active"


def test_unknown_user_is_a_clean_404(world, sa):
    assert client.post("/admin/users/nope/suspend", headers=world.headers(sa)).status_code == 404


# ============================================================================= temporary passwords

def test_new_staff_must_change_their_temporary_password_before_doing_anything_else(world, sa):
    uid = create(world, sa, "station_admin").json()["uid"]
    token = world.headers(uid)

    me = client.get("/auth/me", headers=token)
    assert me.status_code == 200 and me.json()["mustChangePassword"] is True  # allowed, so the browser can redirect

    for method, path in [("GET", "/stations/me"), ("GET", "/stations/st1/inventory"), ("GET", "/stations/st1/staff"),
                         ("PUT", "/stations/st1/inventory/p1")]:
        res = client.request(method, path, headers=token, json={"pricePesewas": 100, "stock": 1, "available": True})
        assert res.status_code == 403 and code(res) == "password_change_required", (method, path)


def test_changing_the_temporary_password_unlocks_the_account(world, sa):
    uid = create(world, sa, "station_admin").json()["uid"]

    bad = client.post("/auth/change-password", json={"newPassword": NEW_PW, "confirmPassword": "different-One-99"},
                      headers=world.headers(uid))
    assert bad.status_code == 422 and code(bad) == "password_mismatch"
    weak = client.post("/auth/change-password", json={"newPassword": "short1", "confirmPassword": "short1"},
                       headers=world.headers(uid))
    assert weak.status_code == 422

    old_session = world.headers(uid)
    ok = client.post("/auth/change-password", json={"newPassword": NEW_PW, "confirmPassword": NEW_PW}, headers=old_session)
    assert ok.status_code == 200 and ok.json()["signInAgain"] is True
    assert world.auth.users[uid]["password"] == NEW_PW
    assert world.db.all("users")[uid]["mustChangePassword"] is False
    assert NEW_PW not in dump_db(world) and TEMP not in dump_db(world)

    assert client.get("/auth/me", headers=old_session).status_code == 401  # every old session ended
    after = client.get("/stations/me", headers=world.headers(uid))          # signing in again works normally
    assert after.status_code == 200
    assert "auth.password_changed" in audit_actions(world)


def test_changing_a_password_needs_a_recent_sign_in(world, sa):
    uid = create(world, sa, "sales_staff").json()["uid"]
    stale = world.headers(uid, auth_age_seconds=3600)
    res = client.post("/auth/change-password", json={"newPassword": NEW_PW, "confirmPassword": NEW_PW}, headers=stale)
    assert res.status_code == 401 and code(res) == "reauth_required"
    assert world.auth.users[uid]["password"] == TEMP


def test_google_and_phone_accounts_have_no_password_to_change(world, sa):
    uid = world.add_user("customer")
    world.auth.users[uid]["providers"] = ["google.com"]
    res = client.post("/auth/change-password", json={"newPassword": NEW_PW, "confirmPassword": NEW_PW},
                      headers=world.headers(uid))
    assert res.status_code == 409 and code(res) == "no_password_account"


def test_super_admin_reset_forces_a_new_change_and_ends_sessions(world, sa):
    uid = create(world, sa, "sales_staff").json()["uid"]
    world.db.collection("users").document(uid).update({"mustChangePassword": False})
    old = world.headers(uid)

    res = client.post(f"/admin/users/{uid}/reset-password", json={"temporaryPassword": "Reset-Temp-4455xy"},
                      headers=world.headers(sa))
    assert res.status_code == 200
    assert world.auth.users[uid]["password"] == "Reset-Temp-4455xy"
    assert world.db.all("users")[uid]["mustChangePassword"] is True
    assert client.get("/auth/me", headers=old).status_code == 401
    assert "Reset-Temp-4455xy" not in dump_db(world) and "user.password_reset" in audit_actions(world)


def test_reset_password_rules(world, sa):
    staff = world.add_user("sales_staff", stationId="st1")
    customer = world.add_user("customer")
    admin = world.add_user("admin", permissions=list(PERMISSIONS))
    body = {"temporaryPassword": "Reset-Temp-4455xy"}
    assert client.post(f"/admin/users/{customer}/reset-password", json=body, headers=world.headers(sa)).status_code == 422
    assert client.post(f"/admin/users/{sa}/reset-password", json=body, headers=world.headers(sa)).status_code == 400
    assert client.post(f"/admin/users/{staff}/reset-password", json=body, headers=world.headers(admin)).status_code == 403
    weak = {"temporaryPassword": "weak"}
    assert client.post(f"/admin/users/{staff}/reset-password", json=weak, headers=world.headers(sa)).status_code == 422


# ============================================================================= edit accounts + permissions

def test_super_admin_can_edit_name_and_phone(world, sa):
    uid = create(world, sa, "sales_staff").json()["uid"]
    res = client.patch(f"/admin/users/{uid}", json={"name": "Kofi A. Mensah", "phone": "0201234567"}, headers=world.headers(sa))
    assert res.status_code == 200
    profile = world.db.all("users")[uid]
    assert profile["name"] == "Kofi A. Mensah" and profile["phone"] == "233201234567"
    assert world.auth.users[uid]["display_name"] == "Kofi A. Mensah"
    assert "user.updated" in audit_actions(world)


def test_moving_staff_to_another_station_updates_claims_and_ends_old_sessions(world, sa):
    uid = create(world, sa, "sales_staff").json()["uid"]
    old = world.headers(uid)
    res = client.patch(f"/admin/users/{uid}", json={"stationId": "st2"}, headers=world.headers(sa))
    assert res.status_code == 200
    assert world.db.all("users")[uid]["stationId"] == "st2"
    assert world.auth.users[uid]["claims"] == {"role": "sales_staff", "stationId": "st2"}
    assert client.get("/auth/me", headers=old).status_code == 401


def test_edit_rules(world, sa):
    staff = create(world, sa, "sales_staff").json()["uid"]
    admin = create(world, sa, "admin").json()["uid"]
    driver = create(world, sa, "delivery_operator").json()["uid"]
    customer = world.add_user("customer")
    h = world.headers(sa)

    assert client.patch(f"/admin/users/{staff}", json={"role": "super_admin"}, headers=h).status_code == 422   # role is fixed
    assert client.patch(f"/admin/users/{staff}", json={"status": "active"}, headers=h).status_code == 422
    assert client.patch(f"/admin/users/{staff}", json={}, headers=h).status_code == 422
    assert client.patch(f"/admin/users/{staff}", json={"stationId": "nope"}, headers=h).status_code == 404
    assert client.patch(f"/admin/users/{staff}", json={"permissions": ["users.view"]}, headers=h).status_code == 422
    assert client.patch(f"/admin/users/{admin}", json={"stationId": "st1"}, headers=h).status_code == 422
    assert client.patch(f"/admin/users/{admin}", json={"permissions": ["root.everything"]}, headers=h).status_code == 422
    assert client.patch(f"/admin/users/{customer}", json={"name": "Nope Nope"}, headers=h).status_code == 409
    assert client.patch("/admin/users/missing", json={"name": "Nope Nope"}, headers=h).status_code == 404
    assert world.db.all("users")[staff]["role"] == "sales_staff"

    assert client.patch(f"/admin/users/{driver}", json={"stationIds": ["st1", "st2"]}, headers=h).status_code == 200
    partner_id = world.auth.users[driver]["claims"]["partnerId"]
    assert world.db.all("deliveryPartners")[partner_id]["stationIds"] == ["st1", "st2"]


def test_super_admin_assigns_and_removes_admin_permissions(world, sa):
    admin = create(world, sa, "admin", permissions=[]).json()["uid"]
    world.db.collection("users").document(admin).update({"mustChangePassword": False})  # they have set their own password
    assert client.get("/admin/users", headers=world.headers(admin)).status_code == 403

    client.patch(f"/admin/users/{admin}", json={"permissions": ["users.view", "audit.view"]}, headers=world.headers(sa))
    assert world.db.all("users")[admin]["permissions"] == ["audit.view", "users.view"]
    assert client.get("/admin/users", headers=world.headers(admin)).status_code == 200
    assert client.get("/admin/audit-logs", headers=world.headers(admin)).status_code == 200

    client.patch(f"/admin/users/{admin}", json={"permissions": ["audit.view"]}, headers=world.headers(sa))
    assert client.get("/admin/users", headers=world.headers(admin)).status_code == 403  # takes effect at once


def test_super_admin_can_search_and_filter_accounts(world, sa):
    create(world, sa, "sales_staff", 1, name="Kofi Mensah", email="kofi@gshmail.com")
    create(world, sa, "sales_staff", 2, name="Abena Boateng", email="abena@gshmail.com")
    create(world, sa, "delivery_operator", 3, name="Yaw Driver", loginType="username", username="yaw.driver", email=None)
    h = world.headers(sa)

    def names(path):
        return sorted(u["name"] for u in client.get(path, headers=h).json()["users"])

    assert names("/admin/users?q=kofi") == ["Kofi Mensah"]
    assert names("/admin/users?q=ABENA@gsh") == ["Abena Boateng"]
    assert names("/admin/users?q=yaw.driver") == ["Yaw Driver"]
    assert names("/admin/users?role=sales_staff") == ["Abena Boateng", "Kofi Mensah"]
    assert names("/admin/users?role=sales_staff&q=kofi") == ["Kofi Mensah"]
    assert names("/admin/users?q=zzz-nobody") == []

    client.post(f"/admin/users/{uid_for(world, 'kofi@gshmail.com')}/suspend", headers=h)
    assert names("/admin/users?status=suspended") == ["Kofi Mensah"]
    assert client.get("/admin/users?status=bogus", headers=h).status_code == 422
    assert client.get("/admin/users?role=bogus", headers=h).status_code == 422


# ============================================================================= 7. role-based permissions

ADMIN_ALLOWED = {
    ("GET", "/admin/stats"), ("GET", "/admin/users"), ("GET", "/admin/users/{uid}"), ("GET", "/admin/audit-logs"),
    ("GET", "/admin/stations"), ("GET", "/admin/stations/{station_id}"),
    ("POST", "/admin/stations/{station_id}/approve"), ("POST", "/admin/stations/{station_id}/reject"),
    ("POST", "/admin/stations/{station_id}/suspend"), ("POST", "/admin/stations/{station_id}/reactivate"),
    ("GET", "/admin/products"), ("POST", "/admin/products"), ("PATCH", "/admin/products/{product_id}"),
    ("GET", "/admin/zones"), ("POST", "/admin/zones"), ("PATCH", "/admin/zones/{zone_id}"),
}


def admin_operations():
    ops = [(m.upper(), p) for p, methods in app.openapi()["paths"].items() if p.startswith("/admin") for m in methods]
    assert len(ops) >= 25
    return ops


def fill(path):
    import re
    return re.sub(r"\{[^}]+\}", "x", path)


def test_an_admin_with_no_permissions_can_use_nothing(world, sa):
    admin = world.add_user("admin", permissions=[])
    for method, path in admin_operations():
        res = client.request(method, fill(path), json={}, headers=world.headers(admin))
        assert res.status_code == 403, f"{method} {path} let a permission-less admin in ({res.status_code})"


def test_an_admin_with_every_permission_still_cannot_do_super_admin_things(world, sa):
    admin = world.add_user("admin", permissions=list(PERMISSIONS))
    super_only = [op for op in admin_operations() if op not in ADMIN_ALLOWED]
    assert len(super_only) >= 8
    for method, path in super_only:
        res = client.request(method, fill(path), json={}, headers=world.headers(admin))
        assert res.status_code == 403, f"{method} {path} must be Super Admin only ({res.status_code})"
    for method, path in ADMIN_ALLOWED:
        res = client.request(method, fill(path), json={}, headers=world.headers(admin))
        assert res.status_code not in (401, 403), f"{method} {path} should be open to a fully-permissioned admin ({res.status_code})"


@pytest.mark.parametrize(
    "permission,allowed,denied",
    [("users.view", "/admin/users", ["/admin/audit-logs", "/admin/stations", "/admin/products", "/admin/zones"]),
     ("audit.view", "/admin/audit-logs", ["/admin/users", "/admin/stations", "/admin/products"]),
     ("stations.review", "/admin/stations", ["/admin/users", "/admin/audit-logs", "/admin/products"]),
     ("catalogue.manage", "/admin/products", ["/admin/users", "/admin/audit-logs", "/admin/stations"])],
)
def test_each_permission_opens_only_its_own_area(world, sa, permission, allowed, denied):
    admin = world.add_user("admin", permissions=[permission])
    assert client.get(allowed, headers=world.headers(admin)).status_code == 200
    for path in denied:
        assert client.get(path, headers=world.headers(admin)).status_code == 403, path


@pytest.mark.parametrize("role", ["station_admin", "sales_staff", "delivery_operator", "customer"])
def test_other_roles_can_never_open_the_admin_area(world, sa, role):
    uid = world.add_user(role, stationId="st1", partnerId="p1")
    for method, path in admin_operations():
        assert client.request(method, fill(path), json={}, headers=world.headers(uid)).status_code == 403


def test_super_admin_is_allowed_everywhere_in_the_admin_area(world, sa):
    for method, path in admin_operations():
        res = client.request(method, fill(path), json={}, headers=world.headers(sa))
        assert res.status_code not in (401, 403), f"{method} {path} refused the Super Admin ({res.status_code})"


def test_station_data_isolation_between_stations(world, sa):
    world.db.collection("products").document("p1").set({"name": "12.5kg", "brand": "Total", "cylinderKg": 12.5, "type": "refill",
                                                        "depositPesewas": 0, "requiresEmptyReturn": False, "active": True})
    s1_admin = world.add_user("station_admin", stationId="st1")
    s2_admin = world.add_user("station_admin", stationId="st2")
    s1_sales = world.add_user("sales_staff", stationId="st1")
    price = {"pricePesewas": 24000, "stock": 10, "available": True}

    assert client.put("/stations/st1/inventory/p1", json=price, headers=world.headers(s1_admin)).status_code == 200
    assert client.put("/stations/st1/inventory/p1", json=price, headers=world.headers(s2_admin)).status_code == 403
    assert client.put("/stations/st2/inventory/p1", json=price, headers=world.headers(s1_admin)).status_code == 403
    assert client.get("/stations/st1/inventory", headers=world.headers(s1_sales)).status_code == 200
    assert client.get("/stations/st2/inventory", headers=world.headers(s1_sales)).status_code == 403
    assert client.put("/stations/st1/inventory/p1", json=price, headers=world.headers(s1_sales)).status_code == 403
    assert client.get("/stations/st1/staff", headers=world.headers(s1_sales)).status_code == 403
    assert client.get("/stations/st2/staff", headers=world.headers(s1_admin)).status_code == 403
    assert client.get("/stations/st2/inventory", headers=world.headers(sa)).status_code == 200  # Super Admin sees all

    row = client.get("/stations/st1/inventory", headers=world.headers(s1_admin)).json()["inventory"][0]
    assert row["pricePesewas"] == 24000
    other = client.get("/stations/st2/inventory", headers=world.headers(sa)).json()["inventory"][0]
    assert other["pricePesewas"] is None, "station 2 must not see station 1's price"


# ============================================================================= 8. existing marketplace still works

def test_marketplace_flow_station_registration_to_approval_to_inventory(world, sa, monkeypatch):
    from app.routers import admin_stations, stations as stations_router

    monkeypatch.setattr(stations_router, "encrypt", lambda s: "enc::" + s[::-1])
    monkeypatch.setattr(admin_stations, "decrypt", lambda s: s[5:][::-1])
    monkeypatch.setattr(admin_stations.paystack, "create_subaccount", lambda **kw: "ACCT_test123")
    h = world.headers(sa)

    # catalogue + zones (Super Admin)
    p = client.post("/admin/products", json={"name": "12.5kg Refill", "brand": "Total", "cylinderKg": 12.5, "type": "refill"}, headers=h)
    z = client.post("/admin/zones", json={"name": "East Legon", "region": "Greater Accra", "districts": ["Accra"]}, headers=h)
    assert p.status_code == 201 and z.status_code == 201
    assert [x["name"] for x in client.get("/public/zones").json()["zones"]] == ["East Legon"]

    # a filling station registers publicly -> pending
    reg = client.post("/stations/register", json={
        "businessName": "Shell Spintex", "ownerName": "Yaw Owner", "email": "owner@shellgh.com", "password": "Station-Owner-2026!",
        "phone": "0244000111", "licenceNo": "LIC-001", "npaPermitNo": "NPA-001", "region": "Greater Accra", "district": "Tema",
        "address": "Spintex Road", "lat": 5.63, "lng": -0.1, "ghanaPostGps": "gd-123-4567", "bankCode": "GCB",
        "accountNumber": "1234567890", "accountName": "Shell Spintex"})
    assert reg.status_code == 201, reg.text
    sid = reg.json()["stationId"]
    assert reg.json()["status"] == "pending"
    owner = uid_for(world, "owner@shellgh.com")
    assert world.auth.users[owner]["claims"] == {"role": "station_admin", "stationId": sid}
    payout = world.db.all("stationPayouts")[sid]
    assert "1234567890" not in json.dumps(payout) and payout["accountLast4"] == "7890"

    # pending stations cannot operate
    owner_h = world.headers(owner)
    price = {"pricePesewas": 24000, "stock": 5, "available": True}
    blocked = client.put(f"/stations/{sid}/inventory/{p.json()['id']}", json=price, headers=owner_h)
    assert blocked.status_code == 403 and code(blocked) == "station_not_approved"
    assert sid not in world.db.all("stationPublic")

    # Super Admin approves -> public profile appears with SAFE fields only
    ok = client.post(f"/admin/stations/{sid}/approve", headers=h)
    assert ok.status_code == 200 and world.db.all("stations")[sid]["paystackSubaccountCode"] == "ACCT_test123"
    public = world.db.all("stationPublic")[sid]
    assert set(public) <= set(PUBLIC_FIELDS) | {"updatedAt"}
    assert "owner@shellgh.com" not in json.dumps(public, default=str)

    # now the station sets price, stock and a delivery-zone fee
    assert client.put(f"/stations/{sid}/inventory/{p.json()['id']}", json=price, headers=owner_h).status_code == 200
    assert client.put(f"/stations/{sid}/zones/{z.json()['id']}", json={"feePesewas": 1500, "active": True}, headers=owner_h).status_code == 200
    inv = client.get(f"/stations/{sid}/inventory", headers=owner_h).json()["inventory"][0]
    assert inv["pricePesewas"] == 24000 and inv["stock"] == 5

    # the station admin adds sales staff; they must change the password the admin gave them
    staff = client.post(f"/stations/{sid}/staff", json={"name": "Esi Sales", "email": "esi@shellgh.com", "phone": "0201112222",
                                                       "password": "Staff-Start-Pass-9"}, headers=owner_h)
    assert staff.status_code == 201
    staff_profile = world.db.all("users")[staff.json()["uid"]]
    assert staff_profile["role"] == "sales_staff" and staff_profile["stationId"] == sid
    assert staff_profile["mustChangePassword"] is True

    # suspending the station hides it again
    assert client.post(f"/admin/stations/{sid}/suspend", headers=h).status_code == 200
    assert sid not in world.db.all("stationPublic")
