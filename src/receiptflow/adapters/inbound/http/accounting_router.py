"""REVIEWER/ADMIN FastAPI router for MISA AMIS CSV export, VietQR payout, MST check."""

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel, ConfigDict, Field

from receiptflow.domain.enums import CaseProcessingStatus, UserRole
from receiptflow.domain.exceptions import AuthorizationError, ValidationDomainError
from receiptflow.domain.vn_accounting import (
    MisaVoucherRow,
    build_vietqr_emv_payload,
    render_misa_accounting_csv,
    validate_vietnam_mst,
)
from receiptflow.ports.async_repositories import AsyncCaseRepositoryPort
from receiptflow.ports.security import AuthenticatorPort


class VietQrRequest(BaseModel):
    """Input payload to mint an EMVCo Napas 247 VietQR transfer string."""

    model_config = ConfigDict(extra="forbid")
    bank_bin: str = Field(min_length=6, max_length=6)
    account_number: str = Field(min_length=4, max_length=34)
    amount_vnd: Decimal = Field(gt=Decimal("0"))
    reference: str = Field(min_length=1, max_length=50)


def _require_finance_or_admin(authenticator: AuthenticatorPort, authorization: str | None) -> None:
    actor = authenticator.authenticate_bearer(authorization)
    if actor.role not in (UserRole.REVIEWER, UserRole.ADMIN):
        raise AuthorizationError("Accounting export & payout requires REVIEWER or ADMIN role")


def build_accounting_router(
    *,
    authenticator: AuthenticatorPort,
    repo: AsyncCaseRepositoryPort,
) -> APIRouter:
    """Create finance-gated router for /v1/accounting/* operations."""
    router = APIRouter(prefix="/v1/accounting", tags=["accounting-vn"])

    @router.get("/validate-mst/{tax_id}")
    async def validate_mst_endpoint(
        tax_id: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        authenticator.authenticate_bearer(authorization)
        res = validate_vietnam_mst(tax_id)
        return {
            "tax_id": res.tax_id,
            "is_valid": res.is_valid,
            "is_branch": res.is_branch,
            "reason": res.reason,
        }

    @router.post("/vietqr")
    async def generate_vietqr_endpoint(
        body: VietQrRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        _require_finance_or_admin(authenticator, authorization)
        try:
            emv_payload = build_vietqr_emv_payload(
                bank_bin=body.bank_bin,
                account_number=body.account_number,
                amount_vnd=body.amount_vnd,
                reference=body.reference,
            )
        except ValueError as exc:
            raise ValidationDomainError(str(exc)) from exc
        return {
            "bank_bin": body.bank_bin,
            "account_number": body.account_number,
            "amount_vnd": str(body.amount_vnd.quantize(Decimal("1"))),
            "reference": body.reference,
            "emv_qr_payload": emv_payload,
        }

    @router.get("/export/misa-csv")
    async def export_misa_csv_endpoint(
        authorization: Annotated[str | None, Header()] = None,
    ) -> Response:
        _require_finance_or_admin(authenticator, authorization)
        page = await repo.list_cases_page(
            processing_status=CaseProcessingStatus.APPROVED.value, limit=200
        )
        rows: list[MisaVoucherRow] = []
        for case in page.items:
            snap = await repo.get_case_snapshot(case.expense_case_id)
            if snap is None or not snap.versions:
                continue
            vid = snap.versions[-1].submission_version_id
            dec = snap.review_decisions.get(vid)
            run = snap.extraction_runs.get(vid)
            amt = (
                dec.base_total_cost_vnd
                if (dec and dec.base_total_cost_vnd is not None)
                else (
                    run.base_total_cost_vnd
                    if (run and run.base_total_cost_vnd is not None)
                    else Decimal("0")
                )
            )
            voucher_dt = dec.timestamp if (dec and dec.timestamp) else case.updated_at[:10]
            seller = (
                dec.seller if (dec and dec.seller) else (run.seller_normalized or "" if run else "")
            )
            rows.append(
                MisaVoucherRow(
                    voucher_date=voucher_dt,
                    case_code=case.case_code,
                    seller_tax_id=(dec.seller_tax_id if dec and dec.seller_tax_id else ""),
                    seller_name=seller,
                    description=case.purpose,
                    debit_account="6428",
                    credit_account="1121",
                    amount_vnd=amt,
                    currency=(dec.currency if dec and dec.currency else "VND"),
                    category_code=case.category_code,
                )
            )
        csv_body = render_misa_accounting_csv(rows)
        return Response(
            content=csv_body.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="receiptflow_misa_export.csv"'},
        )

    return router
