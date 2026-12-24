/** Escape any dynamic text before putting it into innerHTML. Always use this. */
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

/** Flaticon UIcons (regular-rounded). Stylesheet is linked in each page <head>. */
export const icon = (name) => `<i class="fi fi-rr-${name}" aria-hidden="true"></i>`;

export function toast(message, type = "ok") {
  let box = document.getElementById("toasts");
  if (!box) {
    box = document.createElement("div");
    box.id = "toasts";
    document.body.appendChild(box);
  }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => el.remove(), 4500);
}

/** Disable a button and show a spinner while an async action runs. */
export async function withLoading(button, fn) {
  const original = button.innerHTML;
  button.disabled = true;
  button.innerHTML = '<span class="spinner"></span>';
  try {
    return await fn();
  } finally {
    button.disabled = false;
    button.innerHTML = original;
  }
}

export function formatDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-GH", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export const initials = (name) =>
  (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((s) => s[0].toUpperCase()).join("");

export const ROLE_LABELS = {
  super_admin: "Super Admin",
  admin: "Administrator",
  station_admin: "Station Admin",
  sales_staff: "Sales Staff",
  delivery_operator: "Delivery Partner",
  customer: "Customer",
};

/** Show/hide button for a password field. */
export function attachPasswordToggle(input, button) {
  button.type = "button";
  button.setAttribute("aria-label", "Show password");
  button.innerHTML = icon("eye");
  button.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.innerHTML = icon(show ? "eye-crossed" : "eye");
    button.setAttribute("aria-label", show ? "Hide password" : "Show password");
  });
}

/** Strong random password using the browser's cryptographic generator (no look-alike characters). */
export function generatePassword(length = 16) {
  const groups = ["ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnpqrstuvwxyz", "23456789", "!@#$%*-_"];
  const all = groups.join("");
  const pick = (chars) => {
    const limit = 256 - (256 % chars.length); // reject values that would bias the choice
    const buf = new Uint8Array(1);
    for (;;) {
      crypto.getRandomValues(buf);
      if (buf[0] < limit) return chars[buf[0] % chars.length];
    }
  };
  const out = groups.map(pick); // at least one of each kind
  while (out.length < length) out.push(pick(all));
  for (let i = out.length - 1; i > 0; i--) { // Fisher-Yates shuffle
    const buf = new Uint8Array(1);
    let j;
    do { crypto.getRandomValues(buf); } while (buf[0] >= 256 - (256 % (i + 1)));
    j = buf[0] % (i + 1);
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out.join("");
}
