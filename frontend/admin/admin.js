import { requireRole, logout } from "/shared/js/auth.js";
import { api } from "/shared/js/api.js";
import { esc, icon, toast, withLoading, formatDate, initials, ROLE_LABELS } from "/shared/js/ui.js";

const $ = (id) => document.getElementById(id);
const TITLES = { overview: "Overview", users: "Users", audit: "Audit logs" };

let me;

/* ---------- navigation ---------- */
function showView(name) {
  for (const key of Object.keys(TITLES)) {
    $(`view-${key}`).classList.toggle("hidden", key !== name);
  }
  document.querySelectorAll(".nav-btn[data-view]").forEach((b) =>
    b.classList.toggle("active", b.dataset.view === name)
  );
  $("pageTitle").textContent = TITLES[name];
  if (name === "overview") loadStats();
  if (name === "users") loadUsers();
  if (name === "audit") loadAudit();
}

/* ---------- overview ---------- */
async function loadStats() {
  try {
    const s = await api("/admin/stats");
    const total = Object.values(s.usersByRole).reduce((a, b) => a + b, 0);
    const cards = [
      { label: "Total users", value: total, icon: "users", cls: "dark" },
      { label: "Customers", value: s.usersByRole.customer, icon: "smartphone", cls: "" },
      { label: "Station staff", value: s.usersByRole.station_admin + s.usersByRole.sales_staff, icon: "home", cls: "" },
      { label: "Delivery operators", value: s.usersByRole.delivery_operator, icon: "shield-check", cls: "accent" },
      { label: "Suspended accounts", value: s.suspendedUsers, icon: "ban", cls: "" },
    ];
    $("stats").innerHTML = cards.map((c) => `
      <div class="glass stat ${c.cls}">
        <div class="icon">${icon(c.icon)}</div>
        <div class="label">${esc(c.label)}</div>
        <div class="value">${esc(c.value)}</div>
      </div>`).join("");
  } catch (e) {
    toast(e.message, "bad");
  }
}

/* ---------- users ---------- */
const statusBadge = (s) => `<span class="badge ${s === "active" ? "ok" : "bad"}">${esc(s)}</span>`;

async function loadUsers() {
  const params = new URLSearchParams();
  if ($("roleFilter").value) params.set("role", $("roleFilter").value);
  if ($("statusFilter").value) params.set("status", $("statusFilter").value);
  $("usersBody").innerHTML = '<tr><td colspan="6" class="empty">Loading…</td></tr>';
  try {
    const { users } = await api(`/admin/users?${params}`);
    if (!users.length) {
      $("usersBody").innerHTML = '<tr><td colspan="6" class="empty">No users match these filters.</td></tr>';
      return;
    }
    $("usersBody").innerHTML = users.map((u) => {
      const self = u.uid === me.uid;
      const action = self
        ? '<span class="faint">You</span>'
        : u.status === "active"
          ? `<button class="btn btn-danger btn-sm" data-act="suspend" data-uid="${esc(u.uid)}">Suspend</button>`
          : `<button class="btn btn-success btn-sm" data-act="reactivate" data-uid="${esc(u.uid)}">Reactivate</button>`;
      return `<tr>
        <td><b>${esc(u.name || "Unnamed")}</b></td>
        <td><span class="badge">${esc(ROLE_LABELS[u.role] || u.role)}</span></td>
        <td class="muted">${esc(u.email || u.phone || "—")}</td>
        <td>${statusBadge(u.status)}</td>
        <td class="muted">${esc(formatDate(u.createdAt))}</td>
        <td style="text-align:right">${action}</td>
      </tr>`;
    }).join("");
  } catch (e) {
    $("usersBody").innerHTML = `<tr><td colspan="6" class="empty">${esc(e.message)}</td></tr>`;
  }
}

$("usersBody").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button[data-act]");
  if (!btn) return;
  const { act, uid } = btn.dataset;
  if (act === "suspend" && !confirm("Suspend this user? They will be signed out immediately.")) return;
  await withLoading(btn, async () => {
    try {
      await api(`/admin/users/${encodeURIComponent(uid)}/${act}`, { method: "POST" });
      toast(act === "suspend" ? "User suspended." : "User reactivated.");
      await loadUsers();
    } catch (e) {
      toast(e.message, "bad");
    }
  });
});

$("roleFilter").addEventListener("change", loadUsers);
$("statusFilter").addEventListener("change", loadUsers);

/* ---------- create super admin ---------- */
$("newAdminBtn").addEventListener("click", () => {
  $("adminForm").reset();
  $("aError").textContent = "";
  $("adminDialog").showModal();
});
$("aCancel").addEventListener("click", () => $("adminDialog").close());

$("adminForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("aError").textContent = "";
  const body = {
    name: $("aName").value.trim(),
    email: $("aEmail").value.trim(),
    phone: $("aPhone").value.trim() || null,
    password: $("aPass").value,
  };
  if (body.name.length < 2 || !body.email || body.password.length < 12) {
    $("aError").textContent = "Enter a name, a valid email and a password of at least 12 characters.";
    return;
  }
  await withLoading($("aSubmit"), async () => {
    try {
      await api("/admin/users/super-admins", { method: "POST", body });
      $("adminDialog").close();
      toast("Super admin created.");
      loadUsers();
    } catch (e) {
      $("aError").textContent = e.details?.[0]?.message || e.message;
    }
  });
});

/* ---------- audit ---------- */
async function loadAudit() {
  $("auditBody").innerHTML = '<tr><td colspan="5" class="empty">Loading…</td></tr>';
  try {
    const { logs } = await api("/admin/audit-logs?limit=100");
    if (!logs.length) {
      $("auditBody").innerHTML = '<tr><td colspan="5" class="empty">No activity recorded yet.</td></tr>';
      return;
    }
    $("auditBody").innerHTML = logs.map((l) => `<tr>
      <td class="muted">${esc(formatDate(l.at))}</td>
      <td><span class="badge warn">${esc(l.action)}</span></td>
      <td class="muted">${esc(l.actorRole || "system")}</td>
      <td class="muted">${esc(l.targetType)} · ${esc(String(l.targetId).slice(0, 10))}</td>
      <td class="faint">${esc(l.ip || "—")}</td>
    </tr>`).join("");
  } catch (e) {
    $("auditBody").innerHTML = `<tr><td colspan="5" class="empty">${esc(e.message)}</td></tr>`;
  }
}

/* ---------- boot ---------- */
document.querySelectorAll(".nav-btn[data-view]").forEach((b) =>
  b.addEventListener("click", () => showView(b.dataset.view))
);
$("logoutBtn").addEventListener("click", logout);

me = await requireRole("super_admin");
$("meName").textContent = me.name || me.email || "Admin";
$("meRole").textContent = ROLE_LABELS[me.role];
$("avatar").textContent = initials(me.name || me.email);
showView("overview");
