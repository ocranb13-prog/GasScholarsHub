import { requestCustomerOtp, verifyCustomerOtp, socialLogin, goHome } from "/shared/js/auth.js";
import { withLoading, toast } from "/shared/js/ui.js";

const $ = (id) => document.getElementById(id);
let phone = "";

function finish(me) {
  if (!goHome(me)) {
    $("error").textContent = "";
    $("codeError").textContent = "You're signed in. The customer app is being rolled out in a later phase.";
    $("error").textContent = "You're signed in. The customer app is being rolled out in a later phase.";
  }
}

async function social(kind, button) {
  $("error").textContent = "";
  await withLoading(button, async () => {
    try {
      finish(await socialLogin(kind));
    } catch (e) {
      $("error").textContent = e.message;
    }
  });
}

$("googleBtn").addEventListener("click", (ev) => social("google", ev.currentTarget));
$("appleBtn").addEventListener("click", (ev) => social("apple", ev.currentTarget));

$("phoneForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("error").textContent = "";
  phone = $("phone").value.trim();
  if (!phone) { $("error").textContent = "Enter your mobile number."; return; }

  await withLoading($("sendBtn"), async () => {
    try {
      await requestCustomerOtp(phone);
      $("shownPhone").textContent = phone;
      $("chooser").classList.add("hidden");
      $("codeForm").classList.remove("hidden");
      $("code").focus();
      toast("Code sent. Check your messages.");
    } catch (e) {
      $("error").textContent = e.message;
    }
  });
});

$("codeForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("codeError").textContent = "";
  const code = $("code").value.trim();
  if (!/^\d{4,8}$/.test(code)) { $("codeError").textContent = "Enter the numeric code from the SMS."; return; }

  await withLoading($("verifyBtn"), async () => {
    try {
      finish(await verifyCustomerOtp(phone, code));
    } catch (e) {
      $("codeError").textContent = e.message;
    }
  });
});

$("backBtn").addEventListener("click", () => {
  $("codeForm").classList.add("hidden");
  $("chooser").classList.remove("hidden");
  $("code").value = "";
});
