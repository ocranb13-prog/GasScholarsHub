# Deploying to Render (one service: website + API)

One Render **Web Service (Docker)** serves everything:

| URL | What it is |
|---|---|
| `/` | The GSH homepage |
| `/login` | Staff and delivery-partner sign-in |
| `/register` | Customer sign-in (Google, Apple or phone; the account is created on first use) |
| `/admin` | Super Admin console |
| `/health` | Health check |
| `/auth/...`, `/admin/...`, `/stations/...`, `/customers/...`, `/public/...` | The existing API (unchanged) |
| `/docs` | API docs. **Development only**, switched off in production |

Firebase (Auth + Firestore) stays on Google.

## Fixing the live `{"detail":"Not Found"}` page

**Cause:** the service ran the API only. The Docker build copied just the `backend` folder, so the website files were not in the image, and `/` had no route.

**Fix (already in the code):** the root `Dockerfile` copies `backend/app` **and** `frontend`, and FastAPI serves the website after all API routes. The app now also **refuses to start in production** if the website is missing, so this can never again show "Live" while serving 404.

Do these on your existing Render service (Settings):

1. **Root Directory: leave it blank.** If it says `backend`, the build can only see that folder and the website will be missing again. This is the most likely thing to go wrong.
2. **Dockerfile Path:** `./Dockerfile` (the old `backend/Dockerfile` no longer exists).
3. **Docker Build Context Directory:** `.` (the repository root).
4. **Health Check Path:** `/health`.
5. **Environment:** remove `ALLOWED_ORIGINS` (or leave it empty). The website and API share one origin, so nothing cross-origin is needed.
6. Push the new code to GitHub, then **Manual Deploy, Clear build cache & deploy**.
7. Open your Render URL: you should see the GSH homepage. Check `/health` and `/login` too.

If the deploy fails with `COPY frontend: not found`, step 1 or 3 is wrong.

## First-time setup (new service)

### 1. Code on GitHub
Private repository under a Scholars Hub GitHub organisation (2-step verification on).
```bash
git init && git add . && git commit -m "GSH"
git config core.hooksPath .githooks     # blocks commits containing secrets
```
Run `cd backend && python -m scripts.security_check` before pushing.

### 2. Firebase service-account key (least privilege)
Google Cloud Console (project `gas-system-a8578`), IAM & Admin, Service accounts, **Create service account** `gsh-render-api`, roles:
- **Cloud Datastore User**
- **Firebase Authentication Admin**

Keys, Add key, Create new key, JSON. Paste it into Render once (step 4), then delete your local copy.

### 3. Create the service
Render, New, **Blueprint** (uses `render.yaml`) or **Web Service** with the settings above. Provide:
- `PAYOUT_ENCRYPTION_KEY`: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. **Back it up** in a password manager.
- `ARKESEL_API_KEY`, `PAYSTACK_SECRET_KEY`: **new, rotated** keys (not the ones pasted in chat).

### 4. Secret File
Service, Environment, **Secret Files**, Add: filename `firebase-service-account.json`, paste the JSON. It is mounted at `/etc/secrets/firebase-service-account.json`, which `GOOGLE_APPLICATION_CREDENTIALS` points to. Save and redeploy.

### 5. Firebase side
- Authentication, Settings, **Authorized domains**: add your Render hostname (for example `gsh.onrender.com`) and any custom domain. Without this, Google/Apple pop-ups fail.
- Deploy rules and indexes: `cd firebase && firebase deploy --only firestore`
- Enable Google/Apple per `docs/LOGIN_SETUP.md`.
- Create the first Super Admin from your own computer:
  `cd backend && python -m scripts.create_super_admin --email you@scholarshub.org --name "Your Name"`

### 6. Verify client-IP detection (required, 2 minutes)
Sign in as Super Admin, then in the browser console:
```js
const { auth } = await import("/shared/js/firebase.js");
copy(await auth.currentUser.getIdToken());
```
```bash
curl -H "Authorization: Bearer TOKEN" https://YOUR-SERVICE.onrender.com/admin/diagnostics/client-ip
curl -H "Authorization: Bearer TOKEN" -H "X-Forwarded-For: 6.6.6.6" https://YOUR-SERVICE.onrender.com/admin/diagnostics/client-ip
```
`detectedIp` must be **your real public IP in both** responses. If it shows `6.6.6.6` or an internal address, change `TRUSTED_PROXY_HOPS` (try 2) and retest.

### 7. Custom domain (recommended)
Add it to the service, then add it to Firebase **Authorized domains**.

## How the website is served (security notes)
- API routes always take priority; the website is a fallback registered last.
- Only files inside `frontend/` with allow-listed extensions (html, css, js, images, fonts) are served. Dotfiles, `..` paths, Markdown, source maps, Python files and everything outside `frontend/` return 404. This is covered by automated tests.
- Website pages carry a strict Content-Security-Policy (no inline scripts), HSTS, anti-framing, and `Cross-Origin-Opener-Policy: same-origin-allow-popups` (needed for Google/Apple pop-ups). JSON API responses keep the stricter `default-src 'none'`.
- Website files are not counted against the per-IP API flood limiter (many Ghanaian mobile users share one carrier IP). API calls are.

## Ongoing
- Rotate the Firebase service-account key about every 90 days.
- Turn on Render 2-step verification; limit team access.
- Run `python -m scripts.security_check` before every deploy; update dependencies monthly.
- Free Render instances sleep, which makes the first request (and OTP) very slow: use a paid instance.
