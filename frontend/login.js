import { passwordLogin, socialLogin, goHome, friendlyAuthError } from "/shared/js/auth.js";
import { withLoading, attachPasswordToggle } from "/shared/js/ui.js";

const $ = (id) => document.getElementById(id);
const errorBox = $("error");

attachPasswordToggle($("password"), $("togglePw"));

const params = new URLSearchParams(location.search);
if (params.get("denied")) errorBox.textContent = "Your account does not have access to that area.";
if (params.get("expired")) errorBox.textContent = "Your session has expired. Please log in again.";
if (params.get("changed")) {
  errorBox.className = "notice ok";
  errorBox.textContent = "Password changed. Please log in with your new password.";
}
if (params.get("signedout")) {
  errorBox.className = "notice ok";
  errorBox.textContent = "You have been signed out.";
}

$("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  errorBox.className = "form-error";
  errorBox.textContent = "";
  const identifier = $("identifier").value.trim();
  const password = $("password").value;
  if (!identifier || !password) {
    errorBox.textContent = "Enter your email address or username, and your password.";
    return;
  }

  await withLoading($("submit"), async () => {
    try {
      // One login for every user. We never ask who they are: the backend tells us their role,
      // and the answer decides which dashboard opens (or sends them to set a new password first).
      goHome(await passwordLogin(identifier, password));
    } catch (e) {
      errorBox.textContent = friendlyAuthError(e);
    }
  });
});

// Google and Apple use the same sign-in code as before (shared/js/auth.js). They are for customers:
// the backend refuses to turn a staff email into a customer account, and decides the role itself.
for (const [id, kind] of [["googleBtn", "google"], ["appleBtn", "apple"]]) {
  $(id).addEventListener("click", async (ev) => {
    errorBox.className = "form-error";
    errorBox.textContent = "";
    await withLoading(ev.currentTarget, async () => {
      try {
        goHome(await socialLogin(kind));
      } catch (e) {
        errorBox.textContent = e.message || "Could not sign in. Please try again.";
      }
    });
  });
}
