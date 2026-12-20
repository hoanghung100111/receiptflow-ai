/* ReceiptFlow Enterprise API Client */

export class ReceiptFlowApi {
  constructor(getToken) {
    this._getToken = getToken;
  }

  async request(path, options = {}) {
    const headers = new Headers(options.headers || {});
    const token = this._getToken();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    const resp = await fetch(path, { ...options, headers });
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const problem = await resp.json();
        detail = problem.detail || problem.title || detail;
      } catch (_) {}
      throw new Error(detail);
    }
    const ct = resp.headers.get("content-type") || "";
    return ct.includes("json") ? resp.json() : resp;
  }

  getMe() {
    return this.request("/v1/auth/me");
  }

  listCases(status = "") {
    const qs = status ? `?processing_status=${encodeURIComponent(status)}` : "";
    return this.request(`/v1/cases${qs}`);
  }

  getCase(caseId) {
    return this.request(`/v1/cases/${encodeURIComponent(caseId)}`);
  }

  async fetchVersionImageUrl(caseId, versionNumber) {
    const resp = await this.request(
      `/v1/cases/${encodeURIComponent(caseId)}/versions/${versionNumber}/image`
    );
    const blob = await resp.blob();
    return URL.createObjectURL(blob);
  }

  submitCase(formData) {
    return this.request("/v1/cases", { method: "POST", body: formData });
  }

  listReports() {
    return this.request("/v1/reports");
  }

  createReport(title, advanceAmountVnd = 0) {
    return this.request("/v1/reports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, advance_amount_vnd: String(advanceAmountVnd) }),
    });
  }

  claimCase(caseId) {
    return this.request(`/v1/cases/${encodeURIComponent(caseId)}/claim`, { method: "POST" });
  }

  submitReview(caseId, payload) {
    return this.request(`/v1/cases/${encodeURIComponent(caseId)}/reviews`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  }

  getSpendSummary() {
    return this.request("/v1/analytics/spend-summary");
  }

  getAdminOverview() {
    return this.request("/v1/admin/overview");
  }

  listAdminJobs() {
    return this.request("/v1/admin/jobs?limit=30");
  }

  listAdminOutbox() {
    return this.request("/v1/admin/outbox?limit=30");
  }

  drainWorkers() {
    return this.request("/v1/admin/workers/drain", { method: "POST" });
  }
}
