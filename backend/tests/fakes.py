"""A small in-memory stand-in for Firestore and Firebase Authentication.

It lets the tests run the REAL application code (routers, guards, validation, audit logging) end to end:
register, create accounts, suspend, change passwords, role checks, station isolation, without any Google credentials.
Only the Firebase SDK calls are replaced; none of GSH's own logic is.
"""
import copy
import itertools
import time
from datetime import datetime, timezone

from firebase_admin import auth as real_auth
from firebase_admin import firestore

_SENTINEL = firestore.SERVER_TIMESTAMP


def _resolve(data: dict) -> dict:
    return {k: (datetime.now(timezone.utc) if v is _SENTINEL else v) for k, v in copy.deepcopy(data).items()}


# ----------------------------------------------------------------------------- Firestore

class Snap:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = data

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return copy.deepcopy(self._data) if self._data is not None else None


class DocRef:
    def __init__(self, store, collection, doc_id):
        self._store, self._collection, self.id = store, collection, doc_id

    def _docs(self):
        return self._store.setdefault(self._collection, {})

    def get(self, transaction=None):
        return Snap(self.id, self._docs().get(self.id))

    def set(self, data, merge=False):
        data = _resolve(data)
        if merge and self.id in self._docs():
            self._docs()[self.id].update(data)
        else:
            self._docs()[self.id] = data

    def update(self, data):
        if self.id not in self._docs():
            raise KeyError(f"No document to update: {self._collection}/{self.id}")
        self._docs()[self.id].update(_resolve(data))

    def delete(self):
        self._docs().pop(self.id, None)


class Agg:
    def __init__(self, value):
        self.value = value


class Query:
    def __init__(self, store, collection, filters=(), order=None, max_items=None):
        self._store, self._collection = store, collection
        self._filters, self._order, self._max = list(filters), order, max_items

    def where(self, *args, filter=None, **kwargs):
        return Query(self._store, self._collection, [*self._filters, filter], self._order, self._max)

    def order_by(self, field, direction="ASCENDING"):
        return Query(self._store, self._collection, self._filters, (field, direction), self._max)

    def limit(self, n):
        return Query(self._store, self._collection, self._filters, self._order, n)

    def _matches(self, data):
        for f in self._filters:
            assert f.op_string == "==", f"fake supports == only, got {f.op_string}"
            if data.get(f.field_path) != f.value:
                return False
        return True

    def stream(self):
        docs = [(i, d) for i, d in self._store.setdefault(self._collection, {}).items() if self._matches(d)]
        if self._order:
            field, direction = self._order
            docs.sort(key=lambda kv: (kv[1].get(field) is None, kv[1].get(field)), reverse="DESC" in str(direction))
        if self._max is not None:
            docs = docs[: self._max]
        return [Snap(i, copy.deepcopy(d)) for i, d in docs]

    def count(self):
        n = len(self.stream())

        class _C:
            def get(self_inner):
                return [[Agg(n)]]

        return _C()


class CollectionRef(Query):
    def __init__(self, store, name, counter):
        super().__init__(store, name)
        self._counter = counter

    def document(self, doc_id=None):
        return DocRef(self._store, self._collection, doc_id or f"auto{next(self._counter)}")

    def add(self, data):
        ref = self.document()
        ref.set(data)
        return (None, ref)


class Batch:
    def __init__(self):
        self._ops = []

    def set(self, ref, data, merge=False):
        self._ops.append(lambda: ref.set(data, merge=merge))

    def update(self, ref, data):
        self._ops.append(lambda: ref.update(data))

    def commit(self):
        for op in self._ops:
            op()


class FakeDB:
    def __init__(self):
        self.store: dict = {}
        self._counter = itertools.count(1)

    def collection(self, name):
        return CollectionRef(self.store, name, self._counter)

    def batch(self):
        return Batch()

    def all(self, name):
        return self.store.get(name, {})


# ----------------------------------------------------------------------------- Firebase Auth

class _UserInfo:
    def __init__(self, provider_id):
        self.provider_id = provider_id


class _UserRecord:
    def __init__(self, rec):
        self.uid = rec["uid"]
        self.email = rec.get("email")
        self.disabled = rec.get("disabled", False)
        self.custom_claims = copy.deepcopy(rec.get("claims") or {})
        self.display_name = rec.get("display_name")
        self.provider_data = [_UserInfo(p) for p in rec.get("providers", [])]


class FakeAuth:
    def __init__(self):
        self.users: dict[str, dict] = {}
        self._ids = itertools.count(1)

    # ---- admin SDK surface used by the app
    def create_user(self, uid=None, email=None, password=None, display_name=None, phone_number=None,
                    email_verified=False, disabled=False):
        if email and any(u.get("email") == email for u in self.users.values()):
            raise real_auth.EmailAlreadyExistsError("exists", None, None)
        uid = uid or f"uid{next(self._ids)}"
        self.users[uid] = {
            "uid": uid, "email": email, "password": password, "display_name": display_name,
            "phone_number": phone_number, "disabled": disabled, "claims": {}, "revoked_at": 0,
            "providers": ["password"] if password else (["phone"] if phone_number else []),
        }
        return _UserRecord(self.users[uid])

    def get_user(self, uid):
        if uid not in self.users:
            raise real_auth.UserNotFoundError("missing", None, None)
        return _UserRecord(self.users[uid])

    def get_user_by_phone_number(self, number):
        for u in self.users.values():
            if u.get("phone_number") == number:
                return _UserRecord(u)
        raise real_auth.UserNotFoundError("missing", None, None)

    def set_custom_user_claims(self, uid, claims):
        self.users[uid]["claims"] = copy.deepcopy(claims)

    def update_user(self, uid, password=None, disabled=None, display_name=None, **_):
        u = self.users[uid]
        if password is not None:
            u["password"] = password
            if "password" not in u["providers"]:
                u["providers"].append("password")
        if disabled is not None:
            u["disabled"] = disabled
        if display_name is not None:
            u["display_name"] = display_name
        return _UserRecord(u)

    def delete_user(self, uid):
        self.users.pop(uid, None)

    def revoke_refresh_tokens(self, uid):
        self.users[uid]["revoked_at"] = time.time()  # every token issued before this instant is dead

    def create_custom_token(self, uid, claims=None):
        return f"custom:{uid}".encode()

    # ---- test helpers
    def issue_token(self, uid, auth_age_seconds=0, provider="password", **extra):
        """A pretend Firebase ID token for `uid`. auth_age_seconds = how long ago they typed their password."""
        now = time.time()
        return f"tok|{uid}|{now}|{int(now - auth_age_seconds)}|{provider}|{extra.get('email_verified', True)}"

    def verify_id_token(self, token, check_revoked=False):
        try:
            tag, uid, issued, auth_time, provider, verified = token.split("|")
            assert tag == "tok"
        except Exception:
            raise real_auth.InvalidIdTokenError("bad token")
        u = self.users.get(uid)
        if u is None:
            raise real_auth.UserNotFoundError("missing", None, None)
        if check_revoked:
            if u["disabled"]:
                raise real_auth.UserDisabledError("disabled", None, None)
            if float(issued) < u["revoked_at"]:
                raise real_auth.RevokedIdTokenError("revoked")
        return {
            "uid": uid, "email": u.get("email"), "email_verified": verified == "True",
            "auth_time": int(auth_time), "firebase": {"sign_in_provider": provider}, **u["claims"],
        }

    def install(self, monkeypatch):
        for name in ("create_user", "get_user", "get_user_by_phone_number", "set_custom_user_claims", "update_user",
                     "delete_user", "revoke_refresh_tokens", "create_custom_token", "verify_id_token"):
            monkeypatch.setattr(real_auth, name, getattr(self, name))
