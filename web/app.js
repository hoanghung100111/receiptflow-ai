const tokenSelect = document.getElementById("tokenSelect");
const submitForm = document.getElementById("submitForm");
const submitStatus = document.getElementById("submitStatus");
const caseListEl = document.getElementById("caseList");
const detailPanel = document.getElementById("detailPanel");
const detailContent = document.getElementById("detailContent");
const opsBadge = document.getElementById("opsBadge");

function authHeaders() {
  return { Authorization: `Bearer ${tokenSelect.value}` };
}

async function refreshDiagnostics() {
  try {
    const resp = await fetch("/ops/diagnostics");
    if (!resp.ok) return;
    const data = await resp.json();
    opsBadge.textContent = `SLO: ${data.diagnosis.severity} (${data.active_pipeline})`;
  } catch (_) {
    opsBadge.textContent = "SLO: Offline";
  }
}

async function loadCases() {
  caseListEl.textContent = "Đang tải...";
  const resp = await fetch("/v1/cases", { headers: authHeaders() });
  if (!resp.ok) {
    caseListEl.textContent = `Lỗi tải danh sách (${resp.status})`;
    return;
  }
  const data = await resp.json();
  caseListEl.innerHTML = "";
  for (const item of data.items) {
    const row = document.createElement("div");
    row.className = "case-item";
    row.innerHTML = `
      <div>
        <strong>${item.case_code}</strong> (v${item.current_version_number})<br/>
        <small>${item.purpose}</small>
      </div>
      <div>
        <span class="badge">${item.processing_status}</span>
        <span class="badge">${item.sync_status}</span>
      </div>`;
    row.onclick = () => openCaseDetail(item.expense_case_id);
    caseListEl.appendChild(row);
  }
}

async function openCaseDetail(caseId) {
  const resp = await fetch(`/v1/cases/${caseId}`, { headers: authHeaders() });
  if (!resp.ok) return;
  const snap = await resp.json();
  const latestVer = snap.versions[snap.versions.length - 1];
  const run = snap.extraction_runs[latestVer.submission_version_id] || {};
  const flagsHtml = (run.risk_flags || []).map((f) => `<span class="flag">${f}</span>`).join("");

  const imgResp = await fetch(
    `/v1/cases/${caseId}/versions/${latestVer.version_number}/image`,
    { headers: authHeaders() }
  );
  const imgUrl = imgResp.ok ? URL.createObjectURL(await imgResp.blob()) : "";

  detailPanel.hidden = false;
  detailContent.innerHTML = `
    <div>
      <p><strong>Phiên bản hiện tại:</strong> v${latestVer.version_number} | Độ nét: ${latestVer.sharpness_score}</p>
      ${imgUrl ? `<img class="receipt-preview" src="${imgUrl}" alt="Receipt" />` : ""}
      <h4>Văn bản không gian [Lxx] đối chiếu:</h4>
      <pre class="ocr-box">${run.spatial_text || "(Chưa có dữ liệu OCR)"}</pre>
    </div>
    <div>
      <div>${flagsHtml}</div>
      <label>Người bán (seller)<input id="revSeller" value="${run.seller_normalized || ""}" /></label>
      <label>Địa chỉ (seller_address)<input id="revAddr" value="${run.seller_address_normalized || ""}" /></label>
      <label>Thời điểm (timestamp ISO)<input id="revTs" value="${run.timestamp_normalized || ""}" /></label>
      <label>Tổng tiền (total_cost VND)<input id="revCost" type="number" value="${run.total_cost_normalized ?? ""}" /></label>
      <label>Nội dung yêu cầu bổ sung (nếu ảnh mờ/thiếu)
        <textarea id="revMsg" rows="2" placeholder="Nhập lý do yêu cầu người nộp chụp lại..."></textarea>
      </label>
      <div style="display:flex; gap:0.75rem; flex-wrap:wrap;">
        <button class="btn primary" id="approveBtn">Duyệt & Đồng bộ Sheets</button>
        <button class="btn warn" id="reqChangesBtn">Yêu cầu bổ sung</button>
      </div>
      <p id="reviewNote"></p>
    </div>`;

  document.getElementById("approveBtn").onclick = () =>
    sendReview(caseId, latestVer.submission_version_id, "APPROVE");
  document.getElementById("reqChangesBtn").onclick = () =>
    sendReview(caseId, latestVer.submission_version_id, "REQUEST_CHANGES");
}

async function sendReview(caseId, versionId, decisionType) {
  const costRaw = document.getElementById("revCost").value;
  const payload = {
    submission_version_id: versionId,
    decision_type: decisionType,
    seller: document.getElementById("revSeller").value || null,
    seller_address: document.getElementById("revAddr").value || null,
    timestamp: document.getElementById("revTs").value || null,
    total_cost: costRaw ? Number(costRaw) : null,
    currency: "VND",
    change_request_message: document.getElementById("revMsg").value || null,
  };
  const resp = await fetch(`/v1/cases/${caseId}/reviews`, {
    method: "POST",
    headers: { ...authHeaders(), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const note = document.getElementById("reviewNote");
  if (resp.ok) {
    note.textContent = "Đã lưu quyết định duyệt & xếp hàng Outbox sang n8n!";
    await loadCases();
  } else {
    const err = await resp.json();
    note.textContent = `Lỗi (${resp.status}): ${err.detail}`;
  }
}

submitForm.onsubmit = async (ev) => {
  ev.preventDefault();
  const fd = new FormData();
  fd.append("purpose", document.getElementById("purposeInput").value);
  fd.append("description", document.getElementById("descInput").value);
  fd.append("file", document.getElementById("fileInput").files[0]);
  submitStatus.textContent = "Đang tải lên...";
  const resp = await fetch("/v1/cases", { method: "POST", headers: authHeaders(), body: fd });
  if (resp.ok) {
    const data = await resp.json();
    submitStatus.textContent = `Đã tạo hồ sơ ${data.case.case_code} (SUBMITTED)`;
    submitForm.reset();
    await loadCases();
  } else {
    const err = await resp.json();
    submitStatus.textContent = `Lỗi: ${err.detail}`;
  }
};

tokenSelect.onchange = loadCases;
document.getElementById("refreshBtn").onclick = loadCases;
refreshDiagnostics();
loadCases();
