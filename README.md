# Gas Scholars Hub (GSH)

Nationwide LPG marketplace for Ghana. A subsidiary of Scholars Hub.
Full design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Status

- The website is served by the API from `/` (fixes the Render `{"detail":"Not Found"}` page). See docs/DEPLOY_RENDER.md.
- Phase 1 foundation: built and tested. Customer sign-in with Google, Apple and phone number: built (needs the Firebase/Apple setup in docs/LOGIN_SETUP.md).
- Security hardening pass: done. See [docs/SECURITY.md](docs/SECURITY.md) (read the "Actions only you can do" section before go-live).
- Phase 2 backend (stations, approval, catalogue, zones, inventory, staff, commission settings): built and tested. Phase 2 dashboards (admin stations/catalogue/settings views, station dashboard, station registration page) are next.

## Phase 1: foundation

- FastAPI backend: Firebase token verification (with revocation check), role + scope guards, customer phone OTP via Arkesel, Super Admin user management, append-only audit log, Firestore-backed rate limiting.
- Firestore security rules: default deny, no client writes anywhere.
- Shared glass design system using the logo palette, Flaticon UIcons.
- Real pages wired to the real API: staff login, customer OTP login, Super Admin console (overview, users, audit logs).

Not built yet (later phases): stations, inventory, orders, payments, pickups, deliveries, receipts, the other four dashboards.

## Folder layout

```
backend/    FastAPI app (app/), tests/, scripts/
frontend/   shared/ (css, js, assets) + admin/ + customer/ + login pages
firebase/   firestore.rules, firestore.indexes.json, firebase.json
docs/       ARCHITECTURE.md
```

## 1. Secrets (do this first)

1. **Rotate** the Paystack secret key and Arkesel key that were pasted in chat.
2. Put new values only in `backend/.env` (local) or Secret Manager (production). `.env` is git-ignored.

## 2. Backend setup

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt      # production deps + test/security tools
copy .env.example .env                   # then fill in values
# generate the payout encryption key and paste it into .env as PAYOUT_ENCRYPTION_KEY:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

In the Firebase console (project `gas-system-a8578`, which must be owned by a Scholars Hub account):

1. Enable **Authentication** with **Email/Password**. Phone OTP is handled by Arkesel + custom tokens, so Firebase's Phone provider is not required.
2. Create the **Firestore** database (production mode).
3. Project settings, Service accounts, **Generate new private key**. Save outside the repo and set `GOOGLE_APPLICATION_CREDENTIALS` in `.env`.

Deploy rules and indexes:

```bash
cd firebase
firebase deploy --only firestore
```

Create the first Super Admin (prompts for the password):

```bash
cd backend
python -m scripts.create_super_admin --email you@scholarshub.org --name "Your Name"
```

Run the API:

```bash
uvicorn app.main:app --reload --port 8000
# docs at http://localhost:8000/docs (development only)
```

Run the tests and every security check (secrets, dependency audit, static analysis):

```bash
pytest -q
python -m scripts.security_check
```

Enable the secret-blocking Git hook once:

```bash
git config core.hooksPath .githooks
```

## 3. Frontend

The website is plain HTML/CSS/JS (no build step) and is **served by the same FastAPI app**, so one command runs everything:

```bash
cd backend
uvicorn app.main:app --reload --port 8000
# open http://localhost:8000   (/, /login, /register, /admin)   API docs: http://localhost:8000/docs
```

(If you prefer a separate dev server, serve `frontend/` on port 5500; the pages then call the API on port 8000 and
`ALLOWED_ORIGINS` already defaults to that for development.)

## 4. Deploy to Render

One Docker web service serves the website and the API (`render.yaml`, root `Dockerfile`).
Follow [docs/DEPLOY_RENDER.md](docs/DEPLOY_RENDER.md). Do not skip step 7 (verify the client IP for rate limiting).
Firebase (Auth + Firestore) stays on Google: `cd firebase && firebase deploy --only firestore`.

## 5. Accounts and login

- **Welcome screen:** Login and Sign Up only. **One login page** for everyone (email or username + password); the backend identifies the role and opens the right dashboard.
- **Customers** sign up themselves (`/signup`) or use Google, Apple or phone (`/customer/login.html`). The role is always set to customer by the server.
- **Super Admin** creates every other account (Administrator, Station Admin, Sales Staff, Delivery Partner) from the console: search, edit, activate, suspend, deactivate, reset password, assign permissions and stations. Temporary passwords must be changed at first login.
- Full details, files changed, database changes and test results: [docs/UPDATE_REPORT_AUTH.md](docs/UPDATE_REPORT_AUTH.md). Google/Apple setup: [docs/LOGIN_SETUP.md](docs/LOGIN_SETUP.md).

## Phase 1 acceptance checklist

- [ ] `pytest` passes
- [ ] Super Admin can sign in at `/login.html` and sees the console
- [ ] A customer phone number receives an Arkesel code and can sign in (a customer is redirected with a "rolled out later" notice)
- [ ] A customer token calling `/admin/users` gets 403
- [ ] Suspending a user signs them out and blocks sign-in; reactivating restores access
- [ ] Every action above appears in Audit logs
- [ ] Firestore Rules emulator: client writes to any collection are denied

## Assumptions made (change before Phase 2)

Commission, delivery fee rules, exchange/deposit rules, settlement timing and the SMS Sender ID were not yet answered. The Sender ID defaults to `GasSchHub` and must be registered with Arkesel. Nothing in Phase 1 depends on the other four answers.
