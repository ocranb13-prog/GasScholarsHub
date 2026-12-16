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
  station_admin: "Station Admin",
  sales_staff: "Sales Staff",
  delivery_operator: "Delivery Operator",
  customer: "Customer",
};
