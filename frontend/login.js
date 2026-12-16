import { staffLogin, goHome } from "/shared/js/auth.js";
import { withLoading } from "/shared/js/ui.js";
import { auth } from "/shared/js/firebase.js";
import { signOut } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";

const errorBox = document.getElementById("error");
const params = new URLSearchParams(location.search);
if (params.get("denied")) errorBox.textContent = "Your account does not have access to that area.";
if (params.get("expired")) errorBox.textContent = "Your session has expired. Please sign in again.";

// Never reveal whether the email or the password was wrong.
const friendly = (e) => {
  if (e?.code?.startsWith?.("auth/")) {
    if (e.code === "auth/too-many-requests") return "Too many attempts. Please wait a few minutes and try again.";
    return "Incorrect email or password.";
  }
  return e?.message || "Something went wrong. Please try again.";
};

document.getElementById("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  errorBox.textContent = "";
  const email = document.getElementById("email").value.trim();
  const password = document.getElementById("password").value;
  if (!email || !password) { errorBox.textContent = "Enter your email and password."; return; }

  await withLoading(document.getElementById("submit"), async () => {
    try {
      const me = await staffLogin(email, password);
      if (me.role === "customer") {
        await signOut(auth);
        errorBox.textContent = "Customers sign in with their phone number.";
        return;
      }
      if (!goHome(me)) {
        await signOut(auth);
        errorBox.textContent = "Your dashboard is not available yet. It is being rolled out in a later phase.";
      }
    } catch (e) {
      errorBox.textContent = friendly(e);
    }
  });
});
