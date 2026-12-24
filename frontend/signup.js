import { signUpCustomer, goHome } from "/shared/js/auth.js";
import { withLoading, attachPasswordToggle } from "/shared/js/ui.js";

const $ = (id) => document.getElementById(id);
const errorBox = $("error");

attachPasswordToggle($("password"), $("togglePw"));
attachPasswordToggle($("confirmPassword"), $("toggleConfirm"));

$("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  errorBox.textContent = "";

  const form = {
    fullName: $("fullName").value.trim(),
    email: $("email").value.trim(),
    phone: $("phone").value.trim(),
    password: $("password").value,
    confirmPassword: $("confirmPassword").value,
  };

  // Friendly checks first; the backend repeats every one of them and is the real authority.
  if (form.fullName.length < 2) return void (errorBox.textContent = "Enter your full name.");
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email)) return void (errorBox.textContent = "Enter a valid email address.");
  if (form.phone.replace(/\D/g, "").length < 9) return void (errorBox.textContent = "Enter your phone number.");
  if (form.password.length < 12) return void (errorBox.textContent = "Your password must be at least 12 characters.");
  if (!/[A-Za-z]/.test(form.password) || !/\d/.test(form.password)) {
    return void (errorBox.textContent = "Your password needs both letters and numbers.");
  }
  if (form.password !== form.confirmPassword) return void (errorBox.textContent = "The two passwords do not match.");

  await withLoading($("submit"), async () => {
    try {
      // No role is sent. The server creates a customer account and nothing else.
      goHome(await signUpCustomer(form));
    } catch (e) {
      errorBox.textContent = e.details?.[0]?.message || e.message || "Could not create your account.";
    }
  });
});
