// Public configuration only. NEVER put secret keys (Paystack secret, Arkesel key, service accounts) in frontend files.

// Set window.GSH_API_BASE before this script loads (e.g. in a hosting-specific inline script) to override.
export const API_BASE =
  window.GSH_API_BASE ||
  (["localhost", "127.0.0.1"].includes(location.hostname)
    ? "http://localhost:8000"
    : "https://gsh-api.onrender.com");

// The Firebase web config is public by design; access is enforced by Auth, Firestore rules and the backend.
export const firebaseConfig = {
  apiKey: "AIzaSyAISmnX0iZtwlca0bDVXzvdkyIxzQnFbcg",
  authDomain: "gas-system-a8578.firebaseapp.com",
  projectId: "gas-system-a8578",
  storageBucket: "gas-system-a8578.firebasestorage.app",
  messagingSenderId: "675670282044",
  appId: "1:675670282044:web:1880c0462bd40f033dd839",
};

// Where each role lands after sign-in. Only dashboards listed in BUILT exist so far.
export const ROLE_HOME = {
  super_admin: "/admin/index.html",
  station_admin: "/station/index.html",
  sales_staff: "/sales/index.html",
  delivery_operator: "/delivery/index.html",
  customer: "/customer/index.html",
};
export const BUILT = new Set(["super_admin"]);
