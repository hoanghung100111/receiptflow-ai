"""In-memory single-pass spend summary aggregation mirroring PostgreSQL CTE query."""

from decimal import Decimal
from typing import Any

from receiptflow.domain.entities import (
    AuditEvent,
    ExpenseCase,
    ExtractionRun,
    ReviewDecision,
    SubmissionVersion,
)
from receiptflow.domain.enums import CaseProcessingStatus


class AsyncMemoryAnalyticsMixin:
    """Computes Finance KPIs plus category breakdown in a single in-memory pass."""

    cases: dict[str, ExpenseCase]
    versions: dict[str, list[SubmissionVersion]]
    runs: dict[str, ExtractionRun]
    decisions: dict[str, ReviewDecision]
    audits: dict[str, list[AuditEvent]]

    async def list_audit_events(self, expense_case_id: str) -> tuple[AuditEvent, ...]:
        """Return chronological audit trail entries for an ExpenseCase."""
        return tuple(self.audits.get(expense_case_id, []))

    async def get_spend_summary(self) -> dict[str, Any]:
        """Aggregate Finance KPIs plus category breakdown without N+1 lookups."""
        status_counts: dict[str, int] = {}
        category_totals: dict[str, Decimal] = {}
        approved_vnd = Decimal("0")
        pending_vnd = Decimal("0")
        stp_count = 0
        risk_count = 0
        edited = 0
        reviewed = 0

        for cid, case in self.cases.items():
            st = case.processing_status.value
            status_counts[st] = status_counts.get(st, 0) + 1
            vlist = self.versions.get(cid, [])
            if not vlist:
                continue
            vid = vlist[-1].submission_version_id
            run = self.runs.get(vid)
            dec = self.decisions.get(vid)
            if run and run.risk_flags:
                risk_count += 1
            if dec is not None:
                reviewed += 1
                if dec.edited_fields:
                    edited += 1
                if dec.reviewer_user_id == "SYSTEM_STP_AUTO":
                    stp_count += 1
            amt = (
                dec.base_total_cost_vnd
                if (dec and dec.base_total_cost_vnd is not None)
                else (run.base_total_cost_vnd if run and run.base_total_cost_vnd else Decimal("0"))
            )
            cat = case.category_code or "GENERAL"
            category_totals[cat] = category_totals.get(cat, Decimal("0")) + amt
            if case.processing_status == CaseProcessingStatus.APPROVED:
                approved_vnd += amt
            elif case.processing_status in (
                CaseProcessingStatus.SUBMITTED,
                CaseProcessingStatus.EXTRACTING,
                CaseProcessingStatus.READY_FOR_REVIEW,
            ):
                pending_vnd += amt

        return {
            "total_cases": len(self.cases),
            "total_approved_vnd": f"{approved_vnd:.2f}",
            "total_pending_vnd": f"{pending_vnd:.2f}",
            "stp_auto_approved_count": stp_count,
            "risk_flagged_count": risk_count,
            "human_correction_rate": round(edited / reviewed, 4) if reviewed else 0.0,
            "status_counts": status_counts,
            "category_totals_vnd": {k: f"{v:.2f}" for k, v in sorted(category_totals.items())},
        }
