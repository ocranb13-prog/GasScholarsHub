# Gas Scholars Hub: Security Report and Runbook

Audit date: 15 Dec 2026. Scope: backend (FastAPI), Firestore rules, frontend, deployment config.
Re-run all automated checks any time: `cd backend && python -m scripts.security_check`

No software can be guaranteed unhackable. This report lists what was checked, what was fixed, what is
verified by tests, and what only YOU can do (Section 3) or what risk remains (Section 4).

## 1. Your checklist: status

| Item | Status | Where / how |
|---|---|---|
| Remove unused packages | Done | Prod `requirements.txt` has only what runs; pytest/bandit/pip-audit moved to `requirements-dev.txt`; Dockerfile installs prod only |
| Check Git for secrets | Done (tool + hook) | `scripts/security_check.py` scans files, tracked sensitive files and full Git history; `.githooks/pre-commit` blocks bad commits |
| Add rate limiting | Done | Firestore limiter on OTP, registration, bank list (works across all instances); per-IP flood limiter on every request; Firebase Auth throttles password guessing |
| Check user access | Done + tested | Role + scope checks on every endpoint; 87 tests incl. every admin route vs every non-admin role, and cross-station access |
| Hash passwords properly | Done | Passwords go straight to Firebase Auth (scrypt). We never store, log or return them. Policy: 12+ chars, letter + number, no common words |
| Hide API keys | Done | Secrets only in env vars / Secret Manager; frontend holds no secrets; `.gitignore`, `.dockerignore`, `.gcloudignore` exclude `.env` and credentials |
| Proper authentication | Done | Firebase ID token verified with revocation check on every request; role claim must match server record; suspended accounts blocked immediately |
| Update dependencies | Done | Starlette had 16 known CVEs; upgraded stack. `pip-audit`: no known vulnerabilities |
| Sanitise forms | Done | All bodies are strict models: unknown fields rejected, control characters stripped, lengths/format validated server-side. Frontend escapes all dynamic text |
| Protect against XSS | Done | Strict CSP (no inline scripts), `esc()` on all dynamic HTML, no eval / document.write / inline handlers (verified by scan) |
| Turn off debug mode | Done | `ENV` defaults to production; docs/openapi disabled; `debug=False`; no `--reload`; errors never leak stack traces |
| Full security audit | Done | This document, plus pip-audit, bandit, secret scan, 87 tests |
| Check environment variables | Done | App refuses to start in production without valid encryption key and https-only CORS origins |
| Check for exposed files | Done | Render publishes only the `frontend/` folder (public files only); Docker/gcloud ignore files keep `.env`, tests and keys out of builds; scan confirms none present |
| Protect admin routes | Done + tested | Router-level Super Admin guard on all `/admin/*`; last Super Admin cannot be suspended; frontend guard is UX only |
| Secure API endpoints | Done + tested | Test fails if any new endpoint is reachable without sign-in unless deliberately allow-listed |
| Check CORS | Done + tested | Exact https origins only, no wildcard, no credentials; also FIXED a bug: PUT was missing |
| Add security headers | Done + tested | API: nosniff, DENY framing, no-referrer, no-store, HSTS, CSP. Website (served by the app, `app/core/frontend.py`): CSP, HSTS, COOP `same-origin-allow-popups` (required for Google/Apple pop-ups), Permissions-Policy |
| Secure database access | Done | Default-deny rules, zero client writes, private station records, backend-only payouts, encrypted account numbers |

## 2. Vulnerabilities found and fixed

1. **Vulnerable dependencies**: Starlette 0.41.3 (16 advisories) and pytest in production. Upgraded and split.
2. **Rate-limit bypass**: client IP was read from the first `X-Forwarded-For` entry, which attackers control. Now read from the entry added by the trusted proxy.
3. **Data exposure in Firestore rules**: approved station documents (owner email/phone, licence numbers, payout code) were readable by anyone. Now private; a separate `stationPublic` collection holds only safe fields.
4. **Plaintext bank/MoMo numbers** in the database. Now encrypted (Fernet) with key from the environment; only the last 4 digits are stored in clear; full number is decrypted only to call Paystack.
5. **Mass assignment risk**: request bodies accepted unknown fields. Now rejected.
6. **CORS bug**: PUT blocked, which would have broken inventory/zone/settings updates.
7. **Insecure default**: debug/docs on by default. Now production by default.
8. **Lockout risk**: last Super Admin could be suspended. Now blocked.
9. **Inline scripts** prevented a strict CSP. Moved to external files.
10. **Build leakage**: `.env` could be uploaded to a build or baked into an image. Ignore files added.
11. **Website served from the API**: added with path-traversal protection, an extension allow-list, hidden-path blocking and symlink checks, all covered by tests (the backend source, `.env`, docs and config files return 404). Docker whitelist (`.dockerignore`) keeps non-runtime files out of the image. The app refuses to start in production if the website is missing.
12. **Social-login endpoint** (found by the test suite): it rate-limited before authenticating, so anonymous callers could cause database writes. Authentication now comes first.
13. **Sign-in pop-up vs COOP**: the strict `same-origin` opener policy would have silently broken Google/Apple login; set to `same-origin-allow-popups`.
15. **Account system update**: public sign-up can only create customers (unknown fields rejected, role set on the server); a phone number typed at sign-up is never trusted for sign-in until SMS-verified (prevents hijacking someone's number); privileged accounts exist only if a Super Admin creates them; temporary passwords are forced to change and block all other access until changed; suspension/deactivation ends sessions instantly and is enforced from both Firebase and the database; passwords are never stored or logged; ordinary Administrators get only explicitly granted permissions, and tests prove every Super-Admin-only route stays closed to them; an `assert` used as a runtime check was replaced with a real check.
14. **Duplicate accounts / account takeover paths**: social login can only create customers, requires a provider-verified email, and refuses any email that belongs to a staff account; phone sign-in reuses an existing customer account rather than creating a second one.

## 3. Actions only you can do (required before go-live)

1. **Rotate the Paystack secret key and the Arkesel key.** Both were pasted in a chat. Treat as compromised.
2. **Restrict the Firebase web API key** (Google Cloud Console, Credentials): limit to your domains (HTTP referrers) and to Identity Toolkit + Token Service APIs.
3. **Generate `PAYOUT_ENCRYPTION_KEY`**, store it in Secret Manager, and keep a secure backup. Losing it makes stored account numbers unreadable.
4. **Own everything under Scholars Hub accounts** (Firebase, Google Cloud, Paystack, Arkesel, domain) and enable 2-step verification on every one of those accounts.
5. **Enable Firebase App Check** (reCAPTCHA Enterprise) to block non-app clients from the Auth/Firestore endpoints.
6. **Enable MFA for Super Admins** (needs upgrading Firebase Auth to Identity Platform). Highest-value protection for the most powerful accounts.
7. **Add your website domain to Firebase Authorized domains.** (`ALLOWED_ORIGINS` is not needed: the website and API share one origin, so cross-origin access stays fully disabled.)
7b. **Verify client-IP detection on Render** with `/admin/diagnostics/client-ip` (docs/DEPLOY_RENDER.md step 7). Rate limiting depends on it.
7c. **Rotate the Firebase service-account key about every 90 days.** Render has no automatic Google credentials, so this key is a long-lived secret; it has only the two roles it needs.
8. **Enable a Firestore TTL policy** on `rateLimits.expireAt`; enable **Firestore daily backups / point-in-time recovery**.
9. **Billing budget alerts** on Google Cloud (abuse often shows up as a cost spike), and restrict the Maps key by referrer when added.
10. **Test the Firestore rules in the emulator** (`firebase emulators:start`) before launch. They could not be run in this environment.
11. Run `git config core.hooksPath .githooks` once after cloning.
12. Schedule `python -m scripts.security_check` weekly and before each deploy; update pinned dependencies monthly.

## 4. Residual risks (honest list)

- **Rules untested in an emulator here.** Reviewed by hand; test before launch (item 10).
- **CSP allows inline styles** (`style-src 'unsafe-inline'`) because pages use style attributes. Scripts remain fully locked down; style injection is low risk.
- **Social sign-in uses pop-ups**, which a user's browser may block (they get a clear message). Apple requires a paid Apple Developer account.
- **Third-party assets**: Firebase SDK (gstatic), Google sign-in script (apis.google.com) and Flaticon CSS/fonts load from external CDNs. The CSP limits them to those hosts, but they are not integrity-pinned or self-hosted. Self-hosting is a later improvement.
- **Per-instance flood limiter**: the global limiter is per Cloud Run instance. For serious DDoS protection put Cloud Armor / a load balancer in front.
- **Account enumeration**: registration reveals whether an email already exists. Accepted trade-off for usability; rate limited.
- **Arkesel/Paystack API behaviour** was coded from their documentation; confirm against live test calls.
- **Phase 4+ not yet built**: payment webhook signature verification, idempotent payment handling, receipts and delivery OTPs must receive the same audit when written.
- **Application-level logic bugs** can still exist in code that has not run against real Firebase. Run a staged pilot with real test accounts before opening to the public, and consider a professional penetration test before handling real money.
