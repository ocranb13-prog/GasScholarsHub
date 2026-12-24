import { requireRole, logout } from "/shared/js/auth.js";
import { api } from "/shared/js/api.js";
import { esc, icon, toast, withLoading, formatDate, initials, ROLE_LABELS, generatePassword } from "/shared/js/ui.js";

const $ = (id) => document.getElementById(id);
const PERMISSIONS = {
  "users.view": "View users and accounts",
  "stations.review": "Review and approve stations",
  "catalogue.manage": "Manage products and delivery zones",
  "audit.view": "View the audit log",
};
const TITLES = { overview: "Overview", users: "Users & access", audit: "Audit logs" };
const STATION_ROLES = ["station_admin", "sales_staff"];

// Super Admins and Administrators share this console. The menu follows the permissions the BACKEND reports;
// the backend independently refuses anything not allowed, so hiding a button is only a convenience.
const me = await requireRole("super_admin", "admin");
const isSuper = me.role === "super_admin";
const can = (perm) => isSuper || (me.permissions || []).includes(perm);

const niceError = (e) => (e.details?.[0]?.message || e.message || "Something went wrong.").replace(/^Value error, /, "");

/* ============================================================ navigation */
function showView(name) {
  for (const key of Object.keys(TITLES)) $(`view-${key}`).classList.toggle("hidden", key !== name);
  document.querySelectorAll(".nav-btn[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  $("pageTitle").textContent = name === "overview" && !isSuper ? "Admin Dashboard" : TITLES[name];
  if (name === "overview") loadStats();
  if (name === "users") loadUsers();
  if (name === "audit") loadAudit();
}

/* ============================================================ overview */
async function loadStats() {
  if (!can("users.view")) { $("stats").innerHTML = ""; return; }
  try {
    const s = await api("/admin/stats");
    const by = s.usersByRole;
    const total = Object.values(by).reduce((a, b) => a + b, 0);
    const cards = [
      { label: "Total accounts", value: total, icon: "users", cls: "dark" },
      { label: "Customers", value: by.customer, icon: "smartphone", cls: "" },
      { label: "Administrators", value: by.super_admin + by.admin, icon: "shield-check", cls: "" },
      { label: "Station teams", value: by.station_admin + by.sales_staff, icon: "home", cls: "" },
      { label: "Delivery partners", value: by.delivery_operator, icon: "chart-histogram", cls: "accent" },
      { label: "Suspended or deactivated", value: s.suspendedUsers + s.deactivatedUsers, icon: "ban", cls: "" },
    ];
    $("stats").innerHTML = cards.map((c) => `
      <div class="glass stat ${c.cls}"><div class="icon">${icon(c.icon)}</div>
        <div class="label">${esc(c.label)}</div><div class="value">${esc(c.value)}</div></div>`).join("");
  } catch (e) { toast(niceError(e), "bad"); }
}

/* ============================================================ users */
let users = new Map();
const statusBadge = (s) => `<span class="badge ${s === "active" ? "ok" : s === "suspended" ? "warn" : "bad"}">${esc(s)}</span>`;
const loginOf = (u) => (u.username ? `@${u.username}` : u.email || u.contactPhone || u.phone || "—");
function assignedTo(u) {
  if (u.stationId) return `Station ${u.stationId}`;
  if (u.role === "delivery_operator") return `Partner ${(u.partnerId || "").slice(0, 8)}${(u.stationIds || []).length ? ` · ${u.stationIds.length} station(s)` : ""}`;
  if (u.role === "admin") return `${(u.permissions || []).length} permission(s)`;
  return "—";
}

function actionButtons(u) {
  if (!isSuper) return "";
  if (u.uid === me.uid) return '<span class="faint">You</span>';
  const b = (act, label, cls = "") => `<button class="btn btn-sm ${cls}" data-act="${act}" data-uid="${esc(u.uid)}">${label}</button>`;
  const out = [];
  if (u.role !== "customer") out.push(b("edit", "Edit"), b("reset", "Reset password"));
  if (u.status === "active") out.push(b("suspend", "Suspend", "btn-danger"), b("deactivate", "Deactivate", "btn-danger"));
  else out.push(b("reactivate", "Activate", "btn-success"));
  return `<div class="row-actions">${out.join("")}</div>`;
}

async function loadUsers() {
  const params = new URLSearchParams({ limit: "200" });
  if ($("roleFilter").value) params.set("role", $("roleFilter").value);
  if ($("statusFilter").value) params.set("status", $("statusFilter").value);
  if ($("search").value.trim()) params.set("q", $("search").value.trim());
  $("usersBody").innerHTML = '<tr><td colspan="6" class="empty">Loading…</td></tr>';
  try {
    const { users: list } = await api(`/admin/users?${params}`);
    users = new Map(list.map((u) => [u.uid, u]));
    if (!list.length) { $("usersBody").innerHTML = '<tr><td colspan="6" class="empty">No accounts match.</td></tr>'; return; }
    $("usersBody").innerHTML = list.map((u) => `<tr>
      <td><b>${esc(u.name || "Unnamed")}</b><div class="faint" style="font-size:.78rem">${esc(loginOf(u))}${u.mustChangePassword ? " · temporary password" : ""}</div></td>
      <td><span class="badge">${esc(ROLE_LABELS[u.role] || u.role)}</span></td>
      <td class="muted">${esc(assignedTo(u))}</td>
      <td>${statusBadge(u.status)}</td>
      <td class="muted">${esc(formatDate(u.createdAt))}</td>
      <td>${actionButtons(u)}</td>
    </tr>`).join("");
  } catch (e) {
    $("usersBody").innerHTML = `<tr><td colspan="6" class="empty">${esc(niceError(e))}</td></tr>`;
  }
}

let searchTimer;
$("search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadUsers, 300); });
$("roleFilter").addEventListener("change", loadUsers);
$("statusFilter").addEventListener("change", loadUsers);

/* ---------- dialogs: shared helpers ---------- */
document.addEventListener("click", (ev) => {
  const closer = ev.target.closest("[data-close]");
  if (closer) $(closer.dataset.close).close();
});

function renderPerms(container, selected = []) {
  container.innerHTML = Object.entries(PERMISSIONS).map(([key, label]) =>
    `<label class="check"><input type="checkbox" value="${esc(key)}" ${selected.includes(key) ? "checked" : ""} /> ${esc(label)}</label>`).join("");
}
const readPerms = (container) => [...container.querySelectorAll("input:checked")].map((i) => i.value);
const splitIds = (text) => text.split(",").map((s) => s.trim()).filter(Boolean);

function showCredentials(title, lines) {
  $("credsTitle").textContent = title;
  const box = $("credsBox");
  box.style.whiteSpace = "pre-wrap";
  box.textContent = lines.map(([k, v]) => `${k}: ${v}`).join("\n");
  $("credsDialog").showModal();
}
$("copyCreds").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("credsBox").textContent); toast("Copied."); }
  catch { toast("Could not copy. Select the text and copy it manually.", "bad"); }
});

/* ---------- create account ---------- */
function syncCreateForm() {
  const role = $("cRole").value;
  $("cStationWrap").classList.toggle("hidden", !STATION_ROLES.includes(role));
  $("cStationsWrap").classList.toggle("hidden", role !== "delivery_operator");
  $("cPermsWrap").classList.toggle("hidden", role !== "admin");
  $("cPhoneHint").textContent = role === "delivery_operator" ? "(required)" : "(optional)";
  const byUsername = document.querySelector('input[name="cLoginType"]:checked').value === "username";
  $("cIdentifierLabel").textContent = byUsername ? "Username (4–32 letters, numbers, . - _)" : "Email address";
  $("cIdentifier").type = byUsername ? "text" : "email";
}
$("cRole").addEventListener("change", syncCreateForm);
document.querySelectorAll('input[name="cLoginType"]').forEach((r) => r.addEventListener("change", syncCreateForm));
$("cGenerate").addEventListener("click", () => { $("cPassword").value = generatePassword(); });

$("newAccountBtn").addEventListener("click", () => {
  $("createForm").reset();
  $("cError").textContent = "";
  renderPerms($("cPerms"), ["users.view"]);
  $("cPassword").value = generatePassword();
  syncCreateForm();
  $("createDialog").showModal();
});

$("createForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("cError").textContent = "";
  const role = $("cRole").value;
  const loginType = document.querySelector('input[name="cLoginType"]:checked').value;
  const identifier = $("cIdentifier").value.trim();
  const body = {
    role, loginType, name: $("cName").value.trim(), temporaryPassword: $("cPassword").value,
    ...(loginType === "email" ? { email: identifier } : { username: identifier }),
    ...($("cPhone").value.trim() ? { phone: $("cPhone").value.trim() } : {}),
    ...(STATION_ROLES.includes(role) ? { stationId: $("cStationId").value.trim() } : {}),
    ...(role === "delivery_operator" ? { stationIds: splitIds($("cStationIds").value) } : {}),
    ...(role === "admin" ? { permissions: readPerms($("cPerms")) } : {}),
  };
  if (!body.name || !identifier) { $("cError").textContent = "Enter the person's name and their login."; return; }

  await withLoading($("cSubmit"), async () => {
    try {
      const res = await api("/admin/users", { method: "POST", body });
      $("createDialog").close();
      showCredentials("Account created", [["Role", ROLE_LABELS[res.role]], ["Login", res.loginIdentifier], ["Temporary password", body.temporaryPassword]]);
      loadUsers();
    } catch (e) { $("cError").textContent = niceError(e); }
  });
});

/* ---------- edit account ---------- */
let editing = null;
$("editForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("eError").textContent = "";
  const u = editing;
  const changes = {};
  if ($("eName").value.trim() && $("eName").value.trim() !== u.name) changes.name = $("eName").value.trim();
  if ($("ePhone").value.trim() && $("ePhone").value.trim() !== (u.phone || "")) changes.phone = $("ePhone").value.trim();
  if (STATION_ROLES.includes(u.role) && $("eStationId").value.trim() !== (u.stationId || "")) changes.stationId = $("eStationId").value.trim();
  if (u.role === "delivery_operator") {
    const ids = splitIds($("eStationIds").value);
    if (JSON.stringify(ids) !== JSON.stringify(u.stationIds || [])) changes.stationIds = ids;
  }
  if (u.role === "admin") {
    const perms = readPerms($("ePerms")).sort();
    if (JSON.stringify(perms) !== JSON.stringify([...(u.permissions || [])].sort())) changes.permissions = perms;
  }
  if (!Object.keys(changes).length) { $("eError").textContent = "Nothing has been changed."; return; }

  await withLoading($("eSubmit"), async () => {
    try {
      await api(`/admin/users/${encodeURIComponent(u.uid)}`, { method: "PATCH", body: changes });
      $("editDialog").close();
      toast("Account updated.");
      loadUsers();
    } catch (e) { $("eError").textContent = niceError(e); }
  });
});

/* ---------- reset password ---------- */
let resetting = null;
$("rGenerate").addEventListener("click", () => { $("rPassword").value = generatePassword(); });
$("resetForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("rError").textContent = "";
  const temporaryPassword = $("rPassword").value;
  await withLoading($("rSubmit"), async () => {
    try {
      await api(`/admin/users/${encodeURIComponent(resetting.uid)}/reset-password`, { method: "POST", body: { temporaryPassword } });
      $("resetDialog").close();
      showCredentials("Password reset", [["Login", resetting.username ? resetting.username : resetting.email], ["Temporary password", temporaryPassword]]);
      loadUsers();
    } catch (e) { $("rError").textContent = niceError(e); }
  });
});

/* ---------- new super admin ---------- */
$("sGenerate").addEventListener("click", () => { $("sPassword").value = generatePassword(); });
$("newSuperBtn").addEventListener("click", () => {
  $("superForm").reset();
  $("sError").textContent = "";
  $("sPassword").value = generatePassword();
  $("superDialog").showModal();
});
$("superForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("sError").textContent = "";
  const body = { name: $("sName").value.trim(), email: $("sEmail").value.trim(), password: $("sPassword").value,
                 ...($("sPhone").value.trim() ? { phone: $("sPhone").value.trim() } : {}) };
  if (!body.name || !body.email) { $("sError").textContent = "Enter a name and an email address."; return; }
  await withLoading($("sSubmit"), async () => {
    try {
      await api("/admin/users/super-admins", { method: "POST", body });
      $("superDialog").close();
      showCredentials("Super Admin created", [["Login", body.email], ["Temporary password", body.password]]);
      loadUsers();
    } catch (e) { $("sError").textContent = niceError(e); }
  });
});

/* ---------- row actions ---------- */
$("usersBody").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button[data-act]");
  if (!btn) return;
  const u = users.get(btn.dataset.uid);
  if (!u) return;
  const act = btn.dataset.act;

  if (act === "edit") {
    editing = u;
    $("eWho").textContent = `${ROLE_LABELS[u.role]} · ${loginOf(u)}`;
    $("eName").value = u.name || "";
    $("ePhone").value = u.phone || "";
    $("eStationId").value = u.stationId || "";
    $("eStationIds").value = (u.stationIds || []).join(", ");
    renderPerms($("ePerms"), u.permissions || []);
    $("eStationWrap").classList.toggle("hidden", !STATION_ROLES.includes(u.role));
    $("eStationsWrap").classList.toggle("hidden", u.role !== "delivery_operator");
    $("ePermsWrap").classList.toggle("hidden", u.role !== "admin");
    $("eError").textContent = "";
    $("editDialog").showModal();
    return;
  }
  if (act === "reset") {
    resetting = u;
    $("rWho").textContent = `${u.name} · ${loginOf(u)}`;
    $("rPassword").value = generatePassword();
    $("rError").textContent = "";
    $("resetDialog").showModal();
    return;
  }

  const prompts = {
    suspend: "Suspend this account? They will be signed out immediately and cannot log in until activated.",
    deactivate: "Deactivate this account? They will be signed out immediately. Use this for people who have left.",
  };
  if (prompts[act] && !confirm(prompts[act])) return;
  await withLoading(btn, async () => {
    try {
      await api(`/admin/users/${encodeURIComponent(u.uid)}/${act}`, { method: "POST" });
      toast({ suspend: "Account suspended.", deactivate: "Account deactivated.", reactivate: "Account activated." }[act]);
      loadUsers();
    } catch (e) { toast(niceError(e), "bad"); }
  });
});

/* ============================================================ audit */
async function loadAudit() {
  $("auditBody").innerHTML = '<tr><td colspan="5" class="empty">Loading…</td></tr>';
  try {
    const { logs } = await api("/admin/audit-logs?limit=100");
    $("auditBody").innerHTML = logs.length ? logs.map((l) => `<tr>
      <td class="muted">${esc(formatDate(l.at))}</td>
      <td><span class="badge warn">${esc(l.action)}</span></td>
      <td class="muted">${esc(l.actorRole || "system")}</td>
      <td class="muted">${esc(l.targetType)} · ${esc(String(l.targetId).slice(0, 10))}</td>
      <td class="faint">${esc(l.ip || "—")}</td></tr>`).join("")
      : '<tr><td colspan="5" class="empty">No activity recorded yet.</td></tr>';
  } catch (e) { $("auditBody").innerHTML = `<tr><td colspan="5" class="empty">${esc(niceError(e))}</td></tr>`; }
}

/* ============================================================ boot */
document.querySelectorAll(".nav-btn[data-perm]").forEach((b) => b.classList.toggle("hidden", !can(b.dataset.perm)));
$("superActions").classList.toggle("hidden", !isSuper);
document.querySelectorAll(".nav-btn[data-view]").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
$("logoutBtn").addEventListener("click", logout);

$("meName").textContent = me.name || me.email || "Admin";
$("meRole").textContent = ROLE_LABELS[me.role];
$("avatar").textContent = initials(me.name || me.email);
$("welcomeText").textContent = isSuper
  ? "You have full control of the platform: create and manage accounts, assign permissions, suspend or deactivate access, and review the audit log."
  : (me.permissions || []).length
    ? `You can: ${me.permissions.map((p) => PERMISSIONS[p] || p).join("; ")}.`
    : "No areas have been assigned to you yet. Ask a Super Admin to grant you permissions.";
showView("overview");
