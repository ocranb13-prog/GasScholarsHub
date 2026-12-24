import { requireRole, logout } from "/shared/js/auth.js";
import { api } from "/shared/js/api.js";
import { esc, icon, toast, withLoading, formatDate, initials, ROLE_LABELS } from "/shared/js/ui.js";

const ROLE = document.body.dataset.role;
const me = await requireRole(ROLE); // sends anyone with a different role (or no session) back to login

const $ = (id) => document.getElementById(id);
const badge = (status) =>
  `<span class="badge ${status === "active" || status === "approved" ? "ok" : status === "pending" ? "warn" : "bad"}">${esc(status)}</span>`;

/* ---------- header ---------- */
$("who").textContent = me.name || me.email || ROLE_LABELS[ROLE];
$("roleLabel").textContent = ROLE_LABELS[ROLE];
$("avatar").textContent = initials(me.name || me.email);
$("logoutBtn").addEventListener("click", logout);

/* ---------- profile card (real data from the backend) ---------- */
const login = me.loginType === "username" ? `Username: ${me.username}` : me.email || "Signed in with Google, Apple or phone";
const rows = [
  ["Name", me.name || "—"],
  ["Login", login],
  ["Role", ROLE_LABELS[me.role]],
  ["Status", badge(me.status)],
];
if (me.phone || me.contactPhone) rows.push(["Phone", `${esc(me.phone || me.contactPhone)}${me.phone ? "" : ' <span class="badge warn">not verified</span>'}`]);
if (me.stationId) rows.push(["Station ID", esc(me.stationId)]);
if (me.partnerId) rows.push(["Partner ID", esc(me.partnerId)]);
$("profile").innerHTML = rows
  .map(([k, v]) => `<dt>${esc(k)}</dt><dd>${k === "Status" || k === "Phone" ? v : esc(v)}</dd>`)
  .join("");

/* ---------- role-specific card ---------- */
async function stationCard() {
  const box = $("roleCard");
  try {
    const s = await api("/stations/me");
    const note =
      s.status === "pending" ? "Your station is waiting for approval by Scholars Hub. You can sign in, but you cannot trade until it is approved."
      : s.status === "approved" ? "Your station is approved and live."
      : s.status === "rejected" ? `Your application was not approved. ${esc(s.rejectionReason || "")}`
      : "Your station is currently suspended. Contact Scholars Hub.";
    box.innerHTML = `
      <h3>${icon("home")} ${esc(s.businessName)}</h3>
      <dl class="kv">
        <dt>Status</dt><dd>${badge(s.status)}</dd>
        <dt>Location</dt><dd>${esc(s.district)}, ${esc(s.region)}</dd>
        <dt>Address</dt><dd>${esc(s.address)}</dd>
      </dl>
      <p class="muted" style="font-size:.85rem;margin:14px 0 0">${note}</p>`;
  } catch (e) {
    box.innerHTML = `<h3>${icon("home")} Your station</h3><p class="muted">${esc(e.message)}</p>`;
  }
}

function deliveryCard() {
  const linked = (me.stationIds || []).length;
  $("roleCard").innerHTML = `
    <h3>${icon("shield-check")} Delivery partner</h3>
    <dl class="kv">
      <dt>Partner ID</dt><dd>${esc(me.partnerId || "—")}</dd>
      <dt>Linked stations</dt><dd>${linked ? esc((me.stationIds || []).join(", ")) : "None yet"}</dd>
    </dl>
    <p class="muted" style="font-size:.85rem;margin:14px 0 0">Your account is approved. Delivery jobs from your linked stations will appear here.</p>`;
}

function customerCard() {
  const verified = Boolean(me.phone);
  $("roleCard").innerHTML = `
    <h3>${icon("smartphone")} Phone number</h3>
    ${verified
      ? `<p class="muted" style="margin:10px 0 0">Your number <b>${esc(me.phone)}</b> is verified. It will be used for delivery updates.</p>`
      : `<p class="muted" style="margin:10px 0 14px;font-size:.88rem">Verify your phone number so we can reach you about deliveries.</p>
         <form id="phoneForm" class="stack" novalidate>
           <input class="input" id="phone" type="tel" inputmode="tel" value="${esc(me.contactPhone || "")}" placeholder="024 412 3456" />
           <button class="btn btn-block" id="sendCode" type="submit">Send verification code</button>
         </form>
         <form id="codeForm" class="stack hidden" novalidate>
           <input class="input" id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="Code from SMS" />
           <button class="btn btn-primary btn-block" id="verifyCode" type="submit">Verify</button>
         </form>
         <div class="form-error" id="phoneError" role="alert"></div>`}`;
  if (verified) return;

  $("phoneForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    $("phoneError").textContent = "";
    await withLoading($("sendCode"), async () => {
      try {
        await api("/customers/phone/otp/request", { method: "POST", body: { phone: $("phone").value.trim() } });
        $("phoneForm").classList.add("hidden");
        $("codeForm").classList.remove("hidden");
        toast("Code sent. Check your messages.");
      } catch (e) { $("phoneError").textContent = e.details?.[0]?.message || e.message; }
    });
  });
  $("codeForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    $("phoneError").textContent = "";
    await withLoading($("verifyCode"), async () => {
      try {
        await api("/customers/phone/verify", { method: "POST", body: { phone: $("phone").value.trim(), code: $("code").value.trim() } });
        toast("Phone number verified.");
        location.reload();
      } catch (e) { $("phoneError").textContent = e.details?.[0]?.message || e.message; }
    });
  });
}

if (ROLE === "station_admin" || ROLE === "sales_staff") await stationCard();
else if (ROLE === "delivery_operator") deliveryCard();
else if (ROLE === "customer") customerCard();

/* ---------- security card ---------- */
$("revokeBtn").addEventListener("click", async (ev) => {
  if (!confirm("Sign out of every device, including this one?")) return;
  await withLoading(ev.currentTarget, async () => {
    try {
      await api("/auth/revoke-sessions", { method: "POST" });
      await logout();
    } catch (e) { toast(e.message, "bad"); }
  });
});
