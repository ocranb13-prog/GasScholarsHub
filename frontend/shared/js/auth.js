import {
  onAuthStateChanged,
  signInWithEmailAndPassword,
  signInWithCustomToken,
  signInWithPopup,
  GoogleAuthProvider,
  OAuthProvider,
  signOut,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";
import { auth } from "./firebase.js";
import { api } from "./api.js";
import { ROLE_HOME, BUILT } from "./config.js";

function authReady() {
  return new Promise((resolve) => {
    const off = onAuthStateChanged(auth, (user) => { off(); resolve(user); });
  });
}

/** Ask the backend who we are. The backend, not the browser, decides the role. */
export const fetchMe = () => api("/auth/me");

export async function staffLogin(email, password) {
  await signInWithEmailAndPassword(auth, email, password);
  try {
    return await fetchMe();
  } catch (e) {
    await signOut(auth);
    throw e;
  }
}

export const requestCustomerOtp = (phone) =>
  api("/auth/customer/otp/request", { method: "POST", body: { phone }, authed: false });

export async function verifyCustomerOtp(phone, code) {
  const { token } = await api("/auth/customer/otp/verify", {
    method: "POST",
    body: { phone, code },
    authed: false,
  });
  await signInWithCustomToken(auth, token);
  return fetchMe();
}

const SOCIAL_ERRORS = {
  "auth/popup-closed-by-user": "Sign-in was cancelled.",
  "auth/cancelled-popup-request": "Sign-in was cancelled.",
  "auth/popup-blocked": "Your browser blocked the sign-in window. Allow pop-ups for this site and try again.",
  "auth/account-exists-with-different-credential":
    "An account with this email already exists using a different sign-in method. Use that method instead.",
  "auth/operation-not-allowed": "This sign-in method is not turned on yet.",
  "auth/unauthorized-domain": "This website address is not authorised for sign-in yet.",
  "auth/network-request-failed": "Network problem. Check your connection and try again.",
};

/** Customers only. kind = "google" | "apple". The backend (not the browser) decides the role. */
export async function socialLogin(kind) {
  let provider;
  if (kind === "apple") {
    provider = new OAuthProvider("apple.com");
    provider.addScope("email");
    provider.addScope("name");
  } else {
    provider = new GoogleAuthProvider();
    provider.setCustomParameters({ prompt: "select_account" });
  }

  try {
    await signInWithPopup(auth, provider);
  } catch (e) {
    throw new Error(SOCIAL_ERRORS[e?.code] || "Could not sign in. Please try again.");
  }

  try {
    await api("/auth/social/session", { method: "POST" });
    await auth.currentUser.getIdToken(true); // pick up the role the backend just assigned
    return await fetchMe();
  } catch (e) {
    await signOut(auth); // never leave a half-registered session behind
    throw e;
  }
}

export async function logout() {
  await signOut(auth);
  location.href = "/login.html";
}

/** Page guard. Redirects to login unless the signed-in backend-verified role is allowed. */
export async function requireRole(...roles) {
  const user = await authReady();
  if (!user) { location.replace("/login.html"); return new Promise(() => {}); }
  try {
    const me = await fetchMe();
    if (!roles.includes(me.role)) { location.replace("/login.html?denied=1"); return new Promise(() => {}); }
    return me;
  } catch {
    await signOut(auth);
    location.replace("/login.html?expired=1");
    return new Promise(() => {});
  }
}

export function goHome(me) {
  if (!BUILT.has(me.role)) return false;
  location.href = ROLE_HOME[me.role];
  return true;
}

export { authReady };
