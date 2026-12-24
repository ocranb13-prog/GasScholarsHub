import os

# Must run before `app` is imported. No real credentials are used or needed by these tests.
os.environ["ENV"] = "development"
os.environ["FIREBASE_PROJECT_ID"] = "gsh-test-project"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:5500"
os.environ["GLOBAL_RATE_LIMIT_PER_MINUTE"] = "100000"  # don't trip the flood limiter during the test run
os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)


# ----------------------------------------------------------------------------------------------------------------
# End-to-end fixture: the REAL app running against an in-memory Firestore + Firebase Auth.
# ----------------------------------------------------------------------------------------------------------------
import sys
from datetime import datetime, timezone

import pytest

from tests.fakes import FakeAuth, FakeDB


class World:
    """Test helper: seeds accounts and builds Authorization headers for them."""

    def __init__(self, db, fauth):
        self.db, self.auth = db, fauth

    def add_user(self, role, name=None, status="active", email=None, **fields):
        uid = self.auth.create_user(email=email or f"{role}{len(self.auth.users) + 1}@test.example",
                                    password="Seeded-Pass-12345", display_name=name or role).uid
        claims = {"role": role}
        for key in ("stationId", "partnerId"):
            if fields.get(key):
                claims[key] = fields[key]
        self.auth.set_custom_user_claims(uid, claims)
        profile = {"uid": uid, "role": role, "status": status, "name": name or role, "email": email,
                   "permissions": [], "mustChangePassword": False, "createdAt": datetime.now(timezone.utc)}
        profile.update(fields)
        self.db.collection("users").document(uid).set(profile)
        if status != "active":
            self.auth.users[uid]["disabled"] = True
        return uid

    def add_station(self, station_id, status="approved", **fields):
        self.db.collection("stations").document(station_id).set(
            {"businessName": f"Station {station_id}", "status": status, "ownerName": "Owner", "phone": "233244000000",
             "region": "Greater Accra", "district": "Accra", "address": "1 Test Road", "ghanaPostGps": "GA-123-4567",
             "location": {"lat": 5.6, "lng": -0.18, "geohash": "s0000"}, "createdAt": datetime.now(timezone.utc),
             **fields}
        )

    def headers(self, uid, **token_opts):
        return {"Authorization": f"Bearer {self.auth.issue_token(uid, **token_opts)}"}


@pytest.fixture
def world(monkeypatch):
    import app.main  # noqa: F401  (loads every module so they can be patched)
    from app.core import firebase as fb_module
    from app.services import ratelimit

    fdb, fauth = FakeDB(), FakeAuth()
    fauth.install(monkeypatch)
    real_db, real_allow = fb_module.db, ratelimit.allow  # capture the originals BEFORE patching anything
    for name, module in list(sys.modules.items()):
        if not name.startswith("app.") or module is None:
            continue
        if getattr(module, "db", None) is real_db:
            monkeypatch.setattr(module, "db", lambda: fdb)
        if getattr(module, "allow", None) is real_allow:
            monkeypatch.setattr(module, "allow", lambda *a, **k: True)
    return World(fdb, fauth)
