import { sendReset } from "/shared/js/auth.js";
import { withLoading } from "/shared/js/ui.js";

const $ = (id) => document.getElementById(id);

$("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("error").textContent = "";
  const email = $("email").value.trim();
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
    $("error").textContent = "Enter the email address of your account.";
    return;
  }
  await withLoading($("submit"), async () => {
    try {
      await sendReset(email);
    } catch (e) {
      // Only a network problem or a rate limit is worth reporting. Never say whether the address has an account.
      if (e?.code === "auth/network-request-failed" || e?.code === "auth/too-many-requests") {
        $("error").textContent = "Could not send right now. Please wait a moment and try again.";
        return;
      }
    }
    $("form").classList.add("hidden");
    $("done").classList.remove("hidden");
    $("done").textContent = "If an account exists for that email address, a password reset link is on its way. Check your inbox and spam folder.";
  });
});
