/* ReceiptFlow Enterprise 3-Portal Controller */
import { ReceiptFlowApi } from "/static/api.js";

const $ = (id) => document.getElementById(id);

const state = {
  actor: null,
  activePortal: "employee",
  financeStatusFilter: "",
  activeCaseSnapshot: null,
  activeImageUrl: null,
};

const api = new ReceiptFlowApi(() => $("token-select").value);

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 3200);
}

function formatVnd(raw) {
  const num = Number(raw || 0);
  return `${Math.round(num).toLocaleString("vi-VN")} ₫`;
}

function statusPill(status) {
  const s = String(status || "");
  let cls = "pill-info";
  if (["APPROVED", "SYNCED", "SUCCEEDED", "DISPATCHED", "OK"].includes(s)) cls = "pill-success";
  else if (["READY_FOR_REVIEW", "CHANGES_REQUESTED", "PENDING_SYNC", "PENDING", "TICKET"].includes(s)) cls = "pill-warn";
  else if (["REJECTED", "SYNC_FAILED", "DEAD_LETTER", "FAILED", "PAGE"].includes(s)) cls = "pill-danger";
  return `<span class="pill ${cls}">${s}</span>`;
}

function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, (m) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[m]));
}

async function initSession() {
  try {
    state.actor = await api.getMe();
    const allowed = state.actor.allowed_portals || ["employee"];
    $("actor-meta").textContent = `${state.actor.role} · Limit ${formatVnd(state.actor.approval_limit_vnd)}`;

    for (const portal of ["employee", "finance", "admin"]) {
      const btn = $(`nav-${portal}`);
      btn.disabled = !allowed.includes(portal);
    }
    if (!allowed.includes(state.activePortal)) {
      switchPortal(allowed[0]);
    } else {
      await refreshActivePortal();
    }
  } catch (err) {
    showToast(`Auth error: ${err.message}`);
  }
}

function switchPortal(portal) {
  state.activePortal = portal;
  const titles = {
    employee: "Employee Portal — Submit & Track Expenses",
    finance: "Finance & Approval Portal — Unified Inbox",
    admin: "System & Automation Console — Control Plane",
  };
  $("portal-heading").textContent = titles[portal] || "ReceiptFlow";
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.portal === portal);
  });
  document.querySelectorAll(".portal-section").forEach((s) => {
    s.classList.toggle("hidden", s.id !== `portal-${portal}`);
  });
  refreshActivePortal();
}

async function refreshActivePortal() {
  try {
    if (state.activePortal === "employee") await loadEmployeePortal();
    else if (state.activePortal === "finance") await loadFinancePortal();
    else if (state.activePortal === "admin") await loadAdminPortal();
  } catch (err) {
    showToast(err.message);
  }
}

async function loadEmployeePortal() {
  const [casesRes, reportsRes] = await Promise.all([api.listCases(), api.listReports()]);
  const items = casesRes.items || [];
  $("badge-employee").textContent = String(items.length);

  const repSelect = $("report-select");
  repSelect.innerHTML = `<option value="">Standalone Expense</option>` + (reportsRes.items || [])
    .map((r) => `<option value="${escapeHtml(r.expense_report_id)}">${escapeHtml(r.report_code)} — ${escapeHtml(r.title)}</option>`)
    .join("");

  $("employee-cases-body").innerHTML = items.length
    ? items.map((c) => `
      <tr>
        <td class="tabular"><strong>${escapeHtml(c.case_code)}</strong></td>
        <td>${escapeHtml(c.purpose)}</td>
        <td><span class="pill pill-info">${escapeHtml(c.category_code)}</span></td>
        <td>${statusPill(c.processing_status)}</td>
        <td>${statusPill(c.sync_status)}</td>
        <td><button class="btn btn-sm" data-open-case="${escapeHtml(c.expense_case_id)}">Inspect</button></td>
      </tr>`).join("")
    : `<tr><td colspan="6" class="muted">No expense cases submitted yet.</td></tr>`;

  document.querySelectorAll("[data-open-case]").forEach((btn) => {
    btn.addEventListener("click", () => openReviewDrawer(btn.dataset.openCase));
  });
}

async function loadFinancePortal() {
  const [summary, casesRes] = await Promise.all([
    api.getSpendSummary(),
    api.listCases(state.financeStatusFilter),
  ]);
  const items = casesRes.items || [];
  $("badge-finance").textContent = String(summary.status_counts?.READY_FOR_REVIEW || 0);
  $("kpi-approved").textContent = formatVnd(summary.total_approved_vnd);
  $("kpi-pending").textContent = formatVnd(summary.total_pending_vnd);
  $("kpi-stp").textContent = String(summary.stp_auto_approved_count || 0);
  $("kpi-drift").textContent = `${Math.round((summary.human_correction_rate || 0) * 100)}%`;

  $("finance-cases-body").innerHTML = items.length
    ? items.map((c) => `
      <tr class="clickable" data-review-case="${escapeHtml(c.expense_case_id)}">
        <td class="tabular"><strong>${escapeHtml(c.case_code)}</strong></td>
        <td>${escapeHtml(c.purpose)}</td>
        <td><span class="pill pill-info">${escapeHtml(c.category_code)}</span></td>
        <td class="tabular">T${c.required_approval_tier || 1}</td>
        <td>${statusPill(c.processing_status)}</td>
        <td>${statusPill(c.sync_status)}</td>
        <td class="tabular muted">${escapeHtml((c.updated_at || "").slice(0, 19).replace("T", " "))}</td>
      </tr>`).join("")
    : `<tr><td colspan="7" class="muted">No cases matching filter.</td></tr>`;

  document.querySelectorAll("[data-review-case]").forEach((row) => {
    row.addEventListener("click", () => openReviewDrawer(row.dataset.reviewCase));
  });
}

async function loadAdminPortal() {
  const [overview, jobsRes, outboxRes] = await Promise.all([
    api.getAdminOverview(),
    api.listAdminJobs(),
    api.listAdminOutbox(),
  ]);
  const p = overview.platform || {};
  $("env-pill").textContent = p.environment || "dev";
  $("admin-platform-meta").innerHTML = `
    <div><strong>Active AI Pipeline:</strong> ${escapeHtml(p.active_pipeline)}</div>
    <div><strong>DB / Storage:</strong> ${escapeHtml(p.database_backend)} / ${escapeHtml(p.storage_backend)}</div>
    <div><strong>Config / Prompt SHA-256:</strong> ${escapeHtml(p.config_sha256)} · ${escapeHtml(p.prompts_sha256)}</div>
    <div><strong>STP Auto-Approve:</strong> ${p.auto_approve_enabled ? "ENABLED" : "DISABLED"} (Limit ${formatVnd(p.auto_approve_limit_vnd)})</div>
    <div><strong>Tier-1 Approval Limit:</strong> ${formatVnd(p.tier1_approval_limit_vnd)}</div>
  `;

  const sre = overview.sre || {};
  const sevPill = $("sre-severity-pill");
  sevPill.textContent = sre.severity || "OK";
  sevPill.className = `pill ${sre.severity === "PAGE" ? "pill-danger" : sre.severity === "TICKET" ? "pill-warn" : "pill-success"}`;
  $("admin-sre-meta").innerHTML = `
    <div><strong>Fault Domain:</strong> ${escapeHtml(sre.fault_domain || "NONE")}</div>
    <div><strong>Summary:</strong> ${escapeHtml(sre.summary || "All SLO budgets healthy")}</div>
    <div><strong>Job Queue Counts:</strong> ${escapeHtml(JSON.stringify(overview.queues?.jobs || {}))}</div>
    <div><strong>Outbox Counts:</strong> ${escapeHtml(JSON.stringify(overview.queues?.outbox || {}))}</div>
  `;

  const jobs = jobsRes.items || [];
  $("admin-jobs-body").innerHTML = jobs.length
    ? jobs.map((j) => `
      <tr>
        <td class="tabular">${escapeHtml(j.job_id.slice(-10))}</td>
        <td>${statusPill(j.job_status)}</td>
        <td class="tabular">${j.attempt_count}/${j.max_attempts}</td>
        <td class="tabular">e${j.lease_epoch}</td>
        <td class="muted">${escapeHtml(j.last_error_code || "—")}</td>
      </tr>`).join("")
    : `<tr><td colspan="5" class="muted">No extraction jobs yet.</td></tr>`;

  const events = outboxRes.items || [];
  $("admin-outbox-body").innerHTML = events.length
    ? events.map((e) => `
      <tr>
        <td>${escapeHtml(e.event_type)}</td>
        <td>${statusPill(e.event_status)}</td>
        <td class="tabular">${e.attempt_count}/${e.max_attempts}</td>
        <td class="tabular muted">${escapeHtml((e.idempotency_key || "").slice(0, 18))}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="muted">No outbox events yet.</td></tr>`;
}

async function openReviewDrawer(caseId) {
  try {
    const snap = await api.getCase(caseId);
    state.activeCaseSnapshot = snap;
    const latest = snap.versions[snap.versions.length - 1];
    const run = snap.extraction_runs?.[latest.submission_version_id];
    const dec = snap.review_decisions?.[latest.submission_version_id];

    $("drawer-title").textContent = `${snap.case.case_code} — ${snap.case.purpose}`;
    $("drawer-sub").textContent = `v${latest.version_number} · ${snap.case.processing_status}`;

    $("rev-seller").value = dec?.final_seller ?? run?.seller_normalized ?? "";
    $("rev-address").value = dec?.final_seller_address ?? run?.seller_address_normalized ?? "";
    $("rev-timestamp").value = dec?.final_timestamp ?? run?.timestamp_normalized ?? "";
    $("rev-total").value = dec?.final_total_cost ?? run?.total_cost_normalized ?? "";
    $("rev-currency").value = dec?.final_currency ?? run?.currency ?? "VND";
    $("rev-message").value = dec?.change_request_message ?? "";

    const flags = run?.risk_flags || [];
    $("drawer-flags").innerHTML = flags.length
      ? flags.map((f) => `<span class="pill pill-warn" style="margin-right:4px;">${escapeHtml(f)}</span>`).join("")
      : `<span class="pill pill-success">No risk flags</span>`;

    $("drawer-evidence").textContent = run?.evidence_map
      ? JSON.stringify(run.evidence_map, null, 2)
      : "Pending extraction or no spatial evidence.";

    const canReview = state.actor && ["REVIEWER", "ADMIN"].includes(state.actor.role);
    $("btn-approve").disabled = !canReview;
    $("btn-request-changes").disabled = !canReview;
    $("btn-reject").disabled = !canReview;
    $("btn-claim-case").disabled = !canReview;

    if (state.activeImageUrl) URL.revokeObjectURL(state.activeImageUrl);
    state.activeImageUrl = await api.fetchVersionImageUrl(caseId, latest.version_number);
    $("drawer-image").src = state.activeImageUrl;
    $("review-drawer").classList.remove("hidden");
  } catch (err) {
    showToast(`Failed to open case: ${err.message}`);
  }
}

async function submitDecision(decisionType) {
  const snap = state.activeCaseSnapshot;
  if (!snap) return;
  const latest = snap.versions[snap.versions.length - 1];
  const payload = {
    submission_version_id: latest.submission_version_id,
    decision_type: decisionType,
    seller: $("rev-seller").value || null,
    seller_address: $("rev-address").value || null,
    timestamp: $("rev-timestamp").value || null,
    total_cost: $("rev-total").value ? $("rev-total").value : null,
    currency: $("rev-currency").value || "VND",
    change_request_message: $("rev-message").value || null,
  };
  try {
    await api.submitReview(snap.case.expense_case_id, payload);
    showToast(`Decision ${decisionType} recorded.`);
    $("review-drawer").classList.add("hidden");
    await refreshActivePortal();
  } catch (err) {
    showToast(`Review error: ${err.message}`);
  }
}

/* Event Bindings */
document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchPortal(btn.dataset.portal));
});

$("token-select").addEventListener("change", () => initSession());
$("btn-refresh").addEventListener("click", () => refreshActivePortal());

$("submit-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = $("receipt-file").files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  fd.append("purpose", $("purpose-input").value);
  fd.append("category_code", $("category-select").value);
  fd.append("description", $("desc-input").value);
  if ($("report-select").value) fd.append("expense_report_id", $("report-select").value);
  try {
    const res = await api.submitCase(fd);
    showToast(`Submitted ${res.case.case_code} (queued for AI extraction)`);
    $("submit-form").reset();
    await loadEmployeePortal();
  } catch (err) {
    showToast(`Upload failed: ${err.message}`);
  }
});

$("btn-new-report").addEventListener("click", async () => {
  const title = window.prompt("Expense Report title (e.g., Q4 Client Trip):");
  if (!title) return;
  try {
    const rep = await api.createReport(title);
    showToast(`Created report ${rep.report_code}`);
    await loadEmployeePortal();
  } catch (err) {
    showToast(err.message);
  }
});

$("finance-tabs").querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.financeStatusFilter = btn.dataset.status;
    $("finance-tabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
    loadFinancePortal();
  });
});

$("btn-drain-workers").addEventListener("click", async () => {
  try {
    const res = await api.drainWorkers();
    showToast(`Workers drained (extracted=${res.extracted}, outbox=${res.outbox_dispatched})`);
    await loadAdminPortal();
  } catch (err) {
    showToast(err.message);
  }
});

$("btn-close-drawer").addEventListener("click", () => $("review-drawer").classList.add("hidden"));
$("btn-claim-case").addEventListener("click", async () => {
  if (!state.activeCaseSnapshot) return;
  try {
    await api.claimCase(state.activeCaseSnapshot.case.expense_case_id);
    showToast("Case soft-lock claimed.");
  } catch (err) {
    showToast(err.message);
  }
});
$("btn-approve").addEventListener("click", () => submitDecision("APPROVE"));
$("btn-request-changes").addEventListener("click", () => submitDecision("REQUEST_CHANGES"));
$("btn-reject").addEventListener("click", () => submitDecision("REJECT"));

initSession();
