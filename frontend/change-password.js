import { signOut } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";
import { auth } from "/shared/js/firebase.js";
import { api } from "/shared/js/api.js";
import { authReady, fetchMe, logout } from "/shared/js/auth.js";
import { withLoading, attachPasswordToggle } from "/shared/js/ui.js";

const $ = (id) => document.getElementById(id);

attachPasswordToggle($("newPassword"), $("toggleNew"));
attachPasswordToggle($("confirmPassword"), $("toggleConfirm"));

if (!(await authReady())) location.replace("/login.html");

try {
  const me = await fetchMe();
  if (me.mustChangePassword) $("forced").classList.remove("hidden");
} catch {
  await signOut(auth);
  location.replace("/login.html?expired=1");
}

$("cancel").addEventListener("click", (ev) => { ev.preventDefault(); logout(); });

$("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("error").textContent = "";
  const newPassword = $("newPassword").value;
  const confirmPassword = $("confirmPassword").value;

  if (newPassword.length < 12) return void ($("error").textContent = "Your password must be at least 12 characters.");
  if (!/[A-Za-z]/.test(newPassword) || !/\d/.test(newPassword)) {
    return void ($("error").textContent = "Your password needs both letters and numbers.");
  }
  if (newPassword !== confirmPassword) return void ($("error").textContent = "The two passwords do not match.");

  await withLoading($("submit"), async () => {
    try {
      await api("/auth/change-password", { method: "POST", body: { newPassword, confirmPassword } });
      // The server ended every session when the password changed, so sign in again with the new one.
      await signOut(auth);
      location.replace("/login.html?changed=1");
    } catch (e) {
      if (e.code === "reauth_required") {
        await signOut(auth);
        location.replace("/login.html?expired=1");
        return;
      }
      $("error").textContent = e.details?.[0]?.message || e.message;
    }
  });
});
