# Authentication and Access Update: Report

Applied in place to the existing GSH project. No new application, no database replaced, no collection deleted, no API removed, no existing marketplace code replaced.

## 1. What you get

- **Welcome screen:** logo, "Welcome to Gas Scholars Hub", **Login**, **Sign Up**. No role choices anywhere.
- **Sign Up (customers only):** full name, email, phone, password, confirm password. The server always creates a *customer*; the form cannot send a role, and any extra field is rejected.
- **One login page for everyone:** email **or username** + password, show/hide password, forgot password. After login the *backend* says who you are and which dashboard opens.
- **Super Admin creates every privileged account** (Administrator, Station Admin, Sales Staff, Delivery Partner), as many as needed per role, with search, filters, edit, activate / suspend / deactivate, password reset, permission assignment and station assignment.
- **Temporary passwords** must be changed at first login; the server blocks everything else until they are.
- **Audit log** records every account action.

### Dashboard routing (decided by the backend, `ROLE_HOME`)
| Role (internal name) | Opens |
|---|---|
| Super Admin (`super_admin`) | `/admin/index.html` (full console) |
| Administrator (`admin`, new) | `/admin/index.html` (menu limited to granted permissions) |
| Station Admin (`station_admin`) | `/station/index.html` (new) |
| Sales Staff (`sales_staff`) | `/sales/index.html` (new) |
| Delivery Partner (`delivery_operator`) | `/delivery/index.html` (new) |
| Customer (`customer`) | `/customer/index.html` (new) |

Internal role names were kept (they are already in your database, tokens and rules); the screens say "Delivery Partner".

## 2. Files responsible (found by inspection)

| Area | Files |
|---|---|
| Welcome screen | `frontend/index.html` |
| Login | `frontend/login.html`, `login.js`; `frontend/customer/login.*` (Google/Apple/phone) |
| Customer registration | none for email+password before; now `signup.html/js` + `POST /auth/register` |
| Authentication | `backend/app/deps/auth.py`, `routers/auth.py`, `frontend/shared/js/auth.js` |
| Role verification | `deps/auth.py`, `deps/roles.py` |
| Dashboard routing | `frontend/shared/js/config.js`, `auth.js` (now driven by `/auth/me`) |
| Super Admin dashboard / user management | `frontend/admin/*`, `routers/admin.py` |
| Firestore user profiles | `users` collection, written by `auth.py`, `admin.py`, `stations.py`, `customers.py` |

## 3. Modified files (22)

**Backend:** `app/core/frontend.py` (clean URLs `/signup`, `/register`) · `app/core/schemas.py` (verbatim password fields) · `app/deps/auth.py` (admin role, `ROLE_HOME`, forced password-change guard, richer `CurrentUser`) · `app/deps/roles.py` (permissions) · `app/routers/admin.py` (user & access management) · `app/routers/admin_catalogue.py` and `admin_stations.py` (permission-based instead of Super-Admin-only; commission settings stay Super Admin only) · `app/routers/auth.py` (register, change-password, role-aware `/auth/me`) · `app/routers/stations.py` (staff created by a station admin must change their starting password; consistent profile fields)

**Frontend:** `index.html` · `login.html` · `login.js` · `customer/login.html` · `admin/index.html` · `admin/admin.js` · `shared/css/glass.css` · `shared/js/auth.js` · `shared/js/config.js` · `shared/js/ui.js`

**Tests:** `tests/conftest.py` · `tests/test_frontend.py` · `tests/test_security.py`

## 4. New files (15 + 3 folders' worth)

`backend/app/services/accounts.py` · `backend/tests/fakes.py` · `backend/tests/test_accounts.py` · `frontend/index.js` · `signup.html` · `signup.js` · `forgot-password.html` · `forgot-password.js` · `change-password.html` · `change-password.js` · `customer/index.html` · `station/index.html` · `sales/index.html` · `delivery/index.html` · `shared/js/dashboard.js` · `docs/UPDATE_REPORT_AUTH.md`

## 5. Database changes (Firestore)

No collection removed or renamed. No index or security-rule change was needed (rules already deny all client writes; every new query uses existing indexes).

`users/{uid}` gained these fields (old documents without them keep working; defaults apply):

| Field | Meaning |
|---|---|
| `username`, `loginType` (`email`/`username`) | how the account signs in |
| `permissions` (list) | delegated powers of an Administrator: `users.view`, `stations.review`, `catalogue.manage`, `audit.view` |
| `mustChangePassword` (bool) | temporary password still in use |
| `contactPhone` | phone typed at sign-up (unverified); `phone` stays reserved for SMS-verified numbers |
| `stationIds` | stations linked to a delivery partner |
| `createdBy`, `updatedAt/By`, `passwordResetAt/By`, `passwordChangedAt` | traceability |

- `status` now allows `deactivated` (besides `active`, `suspended`).
- `role` now allows `admin`.
- `deliveryPartners/{id}` documents are now created automatically when a Super Admin creates a Delivery Partner (status `approved`; set to `suspended` when the account is suspended).
- New audit actions: `user.created`, `user.updated`, `user.deactivated`, `user.reactivated`, `user.password_reset`, `auth.password_changed`.
- Passwords are **never** stored in Firestore (verified by tests that scan the entire database for the password text); they live only in Firebase Authentication.

## 6. Test results

**268 automated tests, all passing** (`cd backend && python -m scripts.security_check`: tests + dependency audit + static analysis + secret scan = ALL PASSED). The new `test_accounts.py` runs the real application code against an in-memory Firestore and Firebase Auth (`tests/fakes.py`).

| # | You asked to test | Result | Where |
|---|---|---|---|
| 1 | Customer registration | PASS: creates customer only, role injection rejected (8 attack variants), weak/mismatched passwords rejected, duplicate email rejected, password never stored, unverified phone kept separate | `test_accounts.py` section 1 |
| 2 | Universal login | PASS: one page with every requested control and no role selection; backend identifies the role for all 6 roles; browser cannot choose or fake a role; token/record role mismatch refused | sections 2-3, `test_frontend.py` |
| 3 | Automatic dashboard redirection | PASS: each role maps to its own dashboard, every dashboard page exists and loads, temporary-password accounts are sent to change-password first | `test_accounts.py`, `test_frontend.py` |
| 4 | Super Admin account creation | PASS: all 4 roles created with correct claims, records, partner profile, audit entry, no password returned or stored; username accounts; all creation rules; rollback if a step fails; nobody else can create accounts or Super Admins | section 4 |
| 5 | Multiple accounts per role | PASS: 3 admins, 3 station admins, 4 sales staff, 3 delivery partners created; each has its own UID; independent status; listed and counted correctly | section 5 |
| 6 | Suspended account restrictions | PASS: suspend and deactivate end sessions at once, block old and new tokens, database status blocks access even if Firebase disagrees, reactivation restores, customers and delivery partner profiles handled, self-suspension refused | section 6 |
| 7 | Role-based permissions | PASS: permission-less admin blocked from every admin route; fully-permissioned admin still blocked from all Super-Admin-only routes; each permission opens only its own area; other roles blocked from the whole admin area; station isolation between stations | section 7 |
| 8 | Existing marketplace still works | PASS: public station registration, pending-station blocking, approval (public profile exposes safe fields only), price/stock/zone-fee updates, staff creation, suspension hiding, products and zones, Google/Apple/phone sign-in tests all unchanged and passing | `test_accounts.py` last test + earlier suites |

Also verified outside pytest: all 13 JavaScript files pass a syntax check; no inline scripts or handlers; every dynamic value placed into HTML is escaped; the app was run in the production Docker layout over real HTTP (all 13 pages return 200, anonymous calls get 401, tampered sign-up is refused).

Bug found and fixed during the work: `assert` used as a runtime check (removed by `python -O`) replaced by a real check.

## 7. Design decisions and honest limits

- **Not tested against live Firebase.** The sandbox has no Google credentials. The fake mirrors the SDK calls the app makes, but your first real run should follow the checklist in section 8.
- **Username accounts** (for people without email, e.g. drivers) sign in with a username; internally this is `<username>@username.gsh.invalid`, a reserved domain that can never receive mail, so a reset email can never reach a stranger. They cannot use "Forgot password"; a Super Admin resets them.
- **Roles cannot be changed after creation** (create a new account instead), so claims and records can never drift apart. Station assignment can be changed and takes effect immediately.
- **Customers sign up with email+password, Google, Apple or phone**; Google/Apple/phone remain on the "other ways to sign in" page. A phone typed at sign-up is not trusted for sign-in until verified by SMS code (prevents claiming someone else's number).
- **Customer password policy is the same 12-character minimum** as staff. Say so if you want a lighter rule for customers.
- **Email verification** is requested at sign-up but not enforced.
- **Dashboards for station, sales, delivery and customer are real but intentionally minimal**: your real profile, station status (live from the API), phone verification, password change and sign-out-everywhere. Orders, payments and delivery screens are later phases and are labelled as such, not faked.
- **Search** scans the newest 500 matching accounts (Firestore has no "contains" search).
- **Administrators** share the Super Admin console but see only what their permissions allow, and the server enforces the same limits independently.

## 8. First real run (checklist)

1. Firebase console: enable **Email/Password** sign-in; add your Render hostname to **Authorized domains**.
2. Create the first Super Admin: `cd backend && python -m scripts.create_super_admin --email you@scholarshub.org --name "Your Name"`.
3. Log in at `/login`; open **Users & access**; create one account of each role; copy the credentials shown once.
4. Log in as each new account in a private window: you must be asked for a new password, then land on the right dashboard.
5. Suspend one account and confirm it is signed out and cannot log in; activate it again.
6. Sign up as a customer at `/signup`; confirm you land on the customer dashboard.
