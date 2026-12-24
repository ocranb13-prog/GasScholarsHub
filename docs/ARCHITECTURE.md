# Gas Scholars Hub (GSH) — System Architecture

**Your Gas. Your Doorstep. Your Convenience.** — A subsidiary of Scholars Hub

Status: Phase 0 (architecture). No application code is written until this is approved.

---

## 0. Security notice (act before Phase 1)

Credentials were pasted into a chat. Treat them as exposed:

1. **Rotate the Paystack secret key** (`sk_test_...`) and the **Arkesel API key** in their dashboards now. Even test keys should not live in chat history.
2. Secrets live **only** in backend environment variables / Google Secret Manager. Never in frontend files, never in Git.
3. The Firebase web config (apiKey, projectId, etc.) is designed to be public. It is not a secret, but access is controlled by Firestore Security Rules and App Check.
4. The sample Arkesel OTP snippet used a different placeholder key; the real key is read from the environment.
5. Ownership: the Firebase project, Google Cloud project, Paystack merchant, Arkesel account, domain and repo must be created under a Scholars Hub organisational email, not a personal one.

---

## 1. Complete system architecture

```
 Customer PWA   Station Dashboard   Sales Console   Delivery App   Super Admin
      \               |                  |               |             /
       \______________|__________________|_______________|____________/
                                   |  HTTPS (Firebase ID token)
                         +---------v----------+
                         |   FastAPI backend   |   Google Cloud Run
                         |  (single codebase)  |
                         +--+-----+------+----+
                            |     |      |
          +-----------------+     |      +------------------+
          |                       |                         |
   Firebase Auth            Firestore                 External APIs
   (custom claims)     (single database)      Paystack | Arkesel | Google Maps
                                |
                        Cloud Storage (receipts PDF, KYC docs, station photos)
                        Cloud Scheduler + Tasks (expiry, reminders, reconciliation)
```

**Principles**

- **One backend, one database, one codebase.** Every station is a row in `stations`, not a separate system. All five dashboards call the same FastAPI API.
- **Backend is the authority.** Frontends never write to sensitive collections. Firestore rules deny client writes to orders, payments, inventory, roles and receipts. Only the backend (Admin SDK) writes them.
- **Roles are server-issued.** Roles are Firebase **custom claims** set only by the backend. The backend re-checks the role and the station/partner scope on every request.
- **Payments are confirmed only by backend verification** (Paystack webhook signature plus a server-to-server `verify` call).
- **Idempotency everywhere.** Payments, pickups, deliveries and confirmations use unique keys and Firestore transactions.

**Hosting (cost-conscious)**

| Part | Service | Reason |
|---|---|---|
| Frontends | Firebase Hosting (5 sites or one site with role routes) | Free tier, CDN, SSL |
| Backend | Cloud Run (FastAPI, scale-to-zero) | Pay per use, matches your Python stack |
| Data | Firestore | Realtime listeners for order status |
| Auth | Firebase Auth | Custom claims, custom tokens |
| Files | Cloud Storage | Receipts, KYC, photos |
| Jobs | Cloud Scheduler + Cloud Tasks | No always-on servers |
| Secrets | Secret Manager | No keys in code |

---

## 2. Recommended project folder structure

```
gsh/
├── README.md
├── docs/ (ARCHITECTURE.md, API.md, RUNBOOK.md)
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/        (config.py, security.py, firebase.py, errors.py, logging.py)
│   │   ├── deps/        (auth.py, roles.py, scope.py)
│   │   ├── models/      (pydantic schemas per domain)
│   │   ├── routers/
│   │   │   ├── auth.py        customers.py     stations.py
│   │   │   ├── catalog.py     inventory.py     orders.py
│   │   │   ├── payments.py    webhooks.py      pickups.py
│   │   │   ├── deliveries.py  receipts.py      admin.py
│   │   │   └── notifications.py  maps.py
│   │   ├── services/    (paystack.py, arkesel.py, maps.py, receipts.py,
│   │   │                 commission.py, geo.py, audit.py)
│   │   └── jobs/        (expire_orders.py, reconcile_payments.py)
│   ├── tests/
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .env.example     (names only, no values)
├── frontend/
│   ├── shared/          (css/tokens.css, css/glass.css, js/api.js, js/auth.js,
│   │                     js/ui.js, assets/ (logo, Flaticon icons))
│   ├── customer/
│   ├── station/
│   ├── sales/
│   ├── delivery/
│   └── admin/
├── firebase/
│   ├── firestore.rules
│   ├── firestore.indexes.json
│   └── firebase.json
└── .github/workflows/   (lint, test, deploy)
```

Each file stays focused and small. No giant single-file implementations. The five frontends share one design system and one API client.

---

## 3. Firestore database design

All timestamps are server timestamps. All money is stored as **integer pesewas** (GHS × 100), never floats.

| Collection | Key fields |
|---|---|
| `users/{uid}` | role, status, name, phone, email, stationId?, partnerId?, createdAt |
| `customers/{uid}` | phone (verified), addresses[] {label, lat, lng, ghanaPostGps, notes}, defaultAddressIdx |
| `stations/{stationId}` | name, ownerUid, status (`pending/approved/suspended/rejected`), licenceNo, npaPermitNo, location {lat, lng, geohash}, ghanaPostGps, region, district, serviceAreas[] (district/radius), openingHours, phone, paystackSubaccountCode, payoutDetails (ref), approvedBy/At |
| `stationStaff/{id}` | stationId, uid, role (`manager/sales`), status |
| `deliveryPartners/{partnerId}` | uid, name, phone, vehicleType, plate, licenceDoc, status (`pending/approved/suspended`), stationIds[] (linked), online, lastLocation |
| `products/{productId}` | cylinderSize (6kg/12.5kg/14.5kg/15kg…), type (`refill/exchange/new`), brand, active (platform catalogue) |
| `stationInventory/{stationId_productId}` | stationId, productId, stock, price (pesewas), deliveryFee rules, available |
| `orders/{orderId}` | customerUid, stationId, items[], fulfilment (`pickup/delivery`), address snapshot, subtotal, deliveryFee, platformFee, total, status, paymentStatus, idempotencyKey, createdAt |
| `orderEvents/{id}` | orderId, from, to, actorUid, actorRole, at (append-only status log) |
| `payments/{paymentId}` | orderId, paystackReference (unique), amount, status, verifiedAt, split {stationAmount, platformAmount}, channel |
| `webhookEvents/{eventId}` | provider, eventId, processedAt (dedupe) |
| `pickups/{orderId}` | pickupCode (hashed), qrToken, status, collectedBy (staff uid), collectedAt |
| `deliveries/{orderId}` | partnerId, status, assignedAt, otpHash (delivery confirmation), deliveredAt, proof |
| `receipts/{receiptNo}` | orderId, pdfPath, issuedAt |
| `notifications/{id}` | toUid, channel (`sms/inapp`), template, status, providerRef |
| `auditLogs/{id}` | actorUid, action, target, before/after, at |
| `settings/platform` | commission rules, delivery fee defaults, feature flags |

**Key indexes:** orders by (stationId, status, createdAt), orders by (customerUid, createdAt), deliveries by (partnerId, status), stations by (status, region, district), stations by geohash for nearby search.

**Duplicate prevention:** `payments.paystackReference` is the document ID. `pickups/{orderId}` and `deliveries/{orderId}` are keyed by order, so only one can exist. State changes use transactions that check the current state first.

---

## 4. Authentication and role-permission design

**Roles:** `super_admin`, `station_admin`, `sales_staff`, `delivery_operator`, `customer`.

| Role | Sign-in | Scope enforced by backend |
|---|---|---|
| Customer | Phone number + Arkesel OTP | Own data only |
| Station Admin | Email/password (+ optional OTP) | Own `stationId` only, and only when station is `approved` |
| Sales Staff | Email/password, invited by Station Admin | Own station, orders and pickups only |
| Delivery Operator | Phone + OTP or email/password | Own `partnerId`, only when `approved`, only assigned deliveries |
| Super Admin | Email/password + mandatory 2FA, Scholars Hub accounts only | Platform-wide |

**Mechanics**

- The backend sets custom claims `{role, stationId?, partnerId?}`. Claims are never read from request bodies.
- Each endpoint declares allowed roles via a dependency (`require_role(...)`) plus a scope check (`require_station_scope`).
- Unapproved stations and partners get a token but the API returns 403 on operational endpoints.
- Suspending a user revokes refresh tokens, so access ends quickly.
- Firestore rules: clients may read only their own scoped data and never write protected collections. The backend uses the Admin SDK.
- Rate limiting on OTP and login endpoints. App Check enabled.
- The first Super Admin is created by a one-off secure script, never via a public form.

---

## 5. How all five dashboards use the same backend

Same API, same data, different role views:

| Dashboard | Main capabilities |
|---|---|
| **Customer** | Find nearby stations with stock, place order, pay, track, receive receipt, pickup QR/code, delivery OTP |
| **Station Admin** | Manage inventory and prices, staff, delivery partners linked, orders, sales and payout reports |
| **Sales Staff** | Live order queue, confirm stock, validate pickup code/QR, hand over cylinder |
| **Delivery Operator** | Assigned jobs, accept/decline, navigate, confirm delivery with customer OTP |
| **Super Admin** | Approve stations and partners, commission settings, all orders, payments, disputes, audit logs, analytics |

Realtime updates use Firestore listeners on the order status field (read-only for clients). Every state change goes through `POST /orders/{id}/transition`-style endpoints that validate the actor, role, scope and current state.

---

## 6. Station registration and approval workflow

1. Owner registers (email + phone verification) and submits: business name, licence/NPA permit, location pin (Maps), GhanaPostGPS address, service areas, photos, contact, payout details.
2. Station is created as `pending`. It cannot appear in search or take orders.
3. Super Admin reviews documents and may request corrections, then **approves or rejects**. Approval is audit-logged.
4. On approval the backend creates a **Paystack subaccount** for the station and stores its code. Station can then set inventory and go live.
5. Suspension is available at any time and hides the station and blocks operations immediately.
6. Delivery partners follow the same pattern (`pending` → `approved`) and are linked to stations by the station or Super Admin. Stations only define **service areas by district/radius**, never "whole region" by default.

---

## 7. Customer registration and OTP workflow

1. Customer enters their phone number (Ghana format normalised to `233…`).
2. Backend calls Arkesel OTP **generate**, rate-limited per number and IP.
3. Customer enters the code. Backend calls Arkesel OTP **verify**.
4. On success the backend creates or finds the user and returns a **Firebase custom token**. The client signs in with it.
5. Profile (name, saved addresses) is completed afterwards.
6. Delivery handover uses a second, order-specific OTP that is sent to the customer by SMS. The driver enters it to close the delivery.

---

## 8. Google Maps and GhanaPostGPS integration plan

**Google Maps (Maps JS, Places, Geocoding):**
- Station registration: drop a pin, store lat/lng and a geohash.
- Customer: nearby search is a geohash query in Firestore, filtered to approved stations in stock whose service area covers the customer, with distance from Maps or Haversine.
- Delivery: customer pins the address. Distance-based delivery fee is calculated server-side.
- Restrict the API key by HTTP referrer and by API. Set a billing budget alert. **Billing must be enabled under the Scholars Hub Google Cloud project.**

**GhanaPostGPS:**
- Phase 1: capture the digital address (e.g. `AK-039-5028`) as a validated text field (format check) alongside the map pin, which is the authoritative location.
- Phase 2: automatic lookup/resolution **only if** Ghana Post provides API access to Scholars Hub. I will not assume a public API exists. This needs confirmation with Ghana Post / GhanaPostGPS.

---

## 9. Paystack payment and commission architecture

I will only use documented Paystack features: **Initialize Transaction, Verify Transaction, Webhooks, Subaccounts and Split payments**. Availability for your Ghana merchant account (mobile money, card, split settlement) must be **confirmed with Paystack** before launch.

**Flow**

1. Customer creates an order. The backend computes all prices from `stationInventory` (never trusts the client amount) and stores the order as `pending_payment`.
2. Backend calls Paystack **initialize** with a unique reference, the amount, the customer email/phone and the station's **subaccount** (so the split happens at Paystack). The commission is set using Paystack's transaction charge or flat fee option.
3. Customer pays on the Paystack checkout.
4. **Webhook** hits the backend. The backend verifies the `x-paystack-signature` HMAC with the secret key, dedupes using `webhookEvents`, then calls **verify** server-side and checks amount, currency and reference match the order.
5. Only then, inside a transaction, the order becomes `paid`, stock is reserved and notifications and the receipt are triggered.
6. The frontend "success" redirect **never** marks anything paid. It only shows "confirming…" until the backend state changes.
7. A scheduled job reconciles stale `pending_payment` orders by calling verify, and expires unpaid orders (releasing reserved stock).

**Commission:** configured in `settings/platform` (percentage and/or flat per cylinder, delivery fee share). Each payment record stores the split used at the time. Refunds and disputes are handled by Super Admin via the Paystack refund API, with audit logging.

---

## 10. Arkesel SMS architecture

A single `services/arkesel.py` wrapper used by all routers:

- OTP generate and verify (customer sign-in, delivery confirmation).
- Transactional SMS from templates: order confirmed, ready for pickup (with code), rider assigned, out for delivery, delivered, station approved/rejected, low stock alert.
- Registered **Sender ID** (e.g. `GasSchHub`). Registration needs Arkesel approval, which takes time.
- Every send is logged in `notifications` with provider response. Failures retry through Cloud Tasks with backoff, with no duplicate sends (dedupe key = template + order + event).
- Balance check job warns Super Admin when SMS credit is low.
- API key via Secret Manager. Numbers normalised to `233…`.

---

## 11. Order, pickup and delivery workflows

**Order states:** `pending_payment → paid → accepted → ready_for_pickup → collected → completed`
and for delivery: `paid → accepted → assigned → out_for_delivery → delivered → completed`
Side exits: `cancelled`, `expired`, `refund_pending`, `refunded`, `disputed`.

**Pickup**
1. Order paid, station accepts, stock confirmed, status `ready_for_pickup`.
2. Customer gets a pickup QR and a short code (stored hashed, single use, expiring).
3. Sales staff scans/enters it. A transaction flips the pickup to `collected` exactly once. A second scan is rejected as already used.
4. Stock is decremented, the order completes and the receipt is issued.

**Delivery**
1. Paid order with delivery fulfilment. Station accepts and assigns, or offers to approved partners serving that area.
2. A partner accepts (first accept wins, via transaction). Status `assigned`.
3. Partner marks `out_for_delivery`. Customer is notified by SMS.
4. At the door the customer reads out a **delivery OTP**. The partner submits it and a transaction marks `delivered` once only.
5. For exchanges, the empty-cylinder return is recorded at handover.

Cancellation and refund rules (before acceptance, after acceptance, after dispatch) are set by Scholars Hub policy and enforced in the transition logic. Every transition writes an `orderEvents` entry.

---

## 12. Receipt generation architecture

- Triggered by the backend after a verified payment and again at completion (final receipt).
- Server-side PDF (ReportLab, already in your stack) with the GSH logo, receipt number (`GSH-YYYYMM-######`, sequential through a Firestore counter transaction), station, items, fees, commission-free customer view, payment reference, date and a QR to a verification page.
- Stored in Cloud Storage with a private path. Customers get a short-lived signed URL and an SMS link.
- One receipt per order (key = order), so retries never duplicate it.

---

## 13. Development phases

| Phase | Scope |
|---|---|
| **1. Foundation** | Repo, environments, Firebase/GCP setup, design system (logo colours, glass UI, Flaticon), auth, roles, Firestore rules, audit log |
| **2. Stations and catalogue** | Station registration, Super Admin approval, Paystack subaccounts, products, inventory, staff |
| **3. Customer discovery and ordering** | Customer OTP sign-in, Maps, nearby search, cart, order creation |
| **4. Payments** | Paystack initialize, webhook, verify, reconciliation, commission |
| **5. Pickup flow and receipts** | Sales console, QR/code pickup, receipt PDFs, SMS |
| **6. Delivery** | Partner onboarding and approval, assignment, tracking, delivery OTP |
| **7. Admin, reporting and hardening** | Analytics, disputes/refunds, exports, rate limits, load and security testing, backups |
| **8. Pilot and launch** | Pilot with a few stations, go-live checklist, monitoring |

Every phase ships with tests (unit tests for state machines, payment verification, role/scope checks; Firestore rules emulator tests), error handling and mobile-first responsive layouts.

---

## 14. External services, credentials and approvals required

| Item | Needed from | Notes |
|---|---|---|
| Scholars Hub Google/Firebase org account | Scholars Hub | Owner of everything below |
| Firebase project (`gas-system-a8578`) | Transfer ownership to Scholars Hub account | Enable Auth, Firestore, Storage, App Check, Hosting. **Blaze plan (billing)** required for Cloud Run and external API calls |
| Google Cloud: Cloud Run, Secret Manager, Scheduler | Scholars Hub billing | Budget alerts |
| Google Maps Platform key | Billing enabled | Restrict key |
| Paystack live merchant account | Business verification (CAC docs, ID, settlement account) | Live keys only after approval. Confirm subaccount/split availability |
| Arkesel account + Sender ID | Sender ID approval, SMS credits | OTP and SMS |
| Domain and DNS | Scholars Hub | e.g. gasscholarshub.com |
| GhanaPostGPS access | Ghana Post | Only for Phase 2 auto-lookup |
| Regulatory | Confirm with a Ghanaian lawyer or NPA | LPG sale/delivery licensing, Data Protection Act registration, terms and privacy policy |
| Flaticon | Account/licence | Attribution or a premium licence as required |

---

## Essential missing information (only what the brief does not answer)

1. **Commission model:** percentage, flat fee per cylinder, or both? What share of delivery fees goes to the platform?
2. **Delivery fee rule:** fixed per station, per distance, or per zone? And do delivery partners belong to stations, or the platform, or both?
3. **Cylinder exchange rules:** are customers required to hand over an empty cylinder on exchange, and is a cylinder deposit charged on "new" cylinders?
4. **Settlement timing:** does the station receive its split instantly at Paystack, or do you prefer to settle payouts yourselves on a schedule?
5. **Sender ID name** you want registered with Arkesel.

Once these are answered and the architecture is approved, I begin Phase 1.

---

## UI direction (from the logo and your reference)

- **Palette (from the logo):** deep navy `#0B2E83`, cylinder blue `#1747B8`, flame yellow `#FFC20E`, leaf green `#1E9B3C`, white `#FFFFFF`.
- **Style:** glass cards (translucent surfaces, backdrop blur, soft borders), rounded 16–24px corners, a slim icon sidebar, rounded top navigation with search and profile, KPI stat cards, revenue charts.
- **Roles of colour:** navy for structure and primary actions, yellow for highlights and calls to action, green for success and "available" states.
- **Typography:** one clean sans-serif (Inter or Plus Jakarta Sans). Icons from Flaticon, used consistently.
- **Responsive:** sidebar collapses to a bottom bar on mobile. Customer app is a PWA.
