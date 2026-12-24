// Public configuration only. NEVER put secret keys (Paystack secret, Arkesel key, service accounts) in frontend files.

// The website and the API are served by the SAME service, so API calls go to the same origin (no CORS, no URL to keep in sync).
// Only when the pages are opened from a separate dev server (Live Server on port 5500) do we point at the local API.
// window.GSH_API_BASE can override this if the API is ever hosted separately.
export const API_BASE =
  window.GSH_API_BASE ??
  (location.port === "5500" ? "http://localhost:8000" : location.origin);

// The Firebase web config is public by design; access is enforced by Auth, Firestore rules and the backend.
export const firebaseConfig = {
  apiKey: "AIzaSyAISmnX0iZtwlca0bDVXzvdkyIxzQnFbcg",
  authDomain: "gas-system-a8578.firebaseapp.com",
  projectId: "gas-system-a8578",
  storageBucket: "gas-system-a8578.firebasestorage.app",
  messagingSenderId: "675670282044",
  appId: "1:675670282044:web:1880c0462bd40f033dd839",
};

// Accounts created by a Super Admin sign in with an email OR a username. Firebase only understands emails, so a
// username maps to an internal address on a reserved ".invalid" domain (it can never receive mail, so a password-reset
// email to it can never reach anyone). The backend uses the same constant (app/services/accounts.py).
export const USERNAME_DOMAIN = "username.gsh.invalid";

/** "ama@x.com" stays an email; anything else is treated as a username. */
export function loginEmailFor(identifier) {
  const value = String(identifier || "").trim().toLowerCase();
  return value.includes("@") ? value : `${value}@${USERNAME_DOMAIN}`;
}

// Which dashboard each role opens is decided by the BACKEND (the "home" field returned by /auth/me), never here.
