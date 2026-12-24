import {
  onAuthStateChanged,
  signInWithEmailAndPassword,
  signInWithCustomToken,
  signInWithPopup,
  sendPasswordResetEmail,
  sendEmailVerification,
  GoogleAuthProvider,
  OAuthProvider,
  signOut,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";
import { auth } from "./firebase.js";
import { api } from "./api.js";
import { loginEmailFor } from "./config.js";

export function authReady() {
  return new Promise((resolve) => {
    const off = onAuthStateChanged(auth, (user) => { off(); resolve(user); });
  });
}

/** Ask the backend who we are. The backend, not the browser, decides the role and the dashboard. */
export const fetchMe = () => api("/auth/me");

/** Plain-language messages. Never reveals whether the email/username or the password was the wrong part. */
export function friendlyAuthError(e) {
  const c = e?.code || "";
  if (c === "auth/user-disabled") return "This account is not active. Please contact your administrator.";
  if (c === "auth/too-many-requests") return "Too many attempts. Please wait a few minutes and try again.";
  if (c === "auth/network-request-failed") return "Network problem. Check your connection and try again.";
  if (c.startsWith("auth/")) return "Incorrect email/username or password.";
  return e?.message || "Something went wrong. Please try again.";
}

/** ONE login for everyone: email or username + password. */
export async function passwordLogin(identifier, password) {
  await signInWithEmailAndPassword(auth, loginEmailFor(identifier), password);
  try {
    return await fetchMe();
  } catch (e) {
    await signOut(auth);
    throw e;
  }
}
export const staffLogin = passwordLogin; // older name, kept so nothing else breaks

/** Public customer sign-up. The browser sends NO role: the backend always creates a customer. */
export async function signUpCustomer({ fullName, email, phone, password, confirmPassword }) {
  await api("/auth/register", {
    method: "POST",
    authed: false,
    body: { fullName, email, phone, password, confirmPassword },
  });
  await signInWithEmailAndPassword(auth, loginEmailFor(email), password);
  sendEmailVerification(auth.currentUser).catch(() => {}); // helpful, never blocks sign-up
  return fetchMe();
}

export async function sendReset(email) {
  // Firebase gives the same answer whether or not the address exists, so this cannot be used to probe for accounts.
  await sendPasswordResetEmail(auth, String(email).trim().toLowerCase());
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

/**
 * Page guard. Signed in? Backend-verified role allowed? Temporary password already changed?
 * Anything else goes back to the login page. (This is convenience only: the backend re-checks every request.)
 */
export async function requireRole(...roles) {
  const user = await authReady();
  if (!user) { location.replace("/login.html"); return new Promise(() => {}); }
  try {
    const me = await fetchMe();
    if (me.mustChangePassword) { location.replace("/change-password.html"); return new Promise(() => {}); }
    if (!roles.includes(me.role)) { location.replace("/login.html?denied=1"); return new Promise(() => {}); }
    return me;
  } catch {
    await signOut(auth);
    location.replace("/login.html?expired=1");
    return new Promise(() => {});
  }
}

/** Send the signed-in person to THEIR dashboard, exactly as the backend says. */
export function goHome(me) {
  location.href = me.mustChangePassword ? "/change-password.html" : me.home;
  return true;
}
