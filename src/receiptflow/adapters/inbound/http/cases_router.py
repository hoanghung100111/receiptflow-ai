"""FastAPI router handling ExpenseCase submission, inspection, resubmission, review."""

from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Header, Query, Response, UploadFile
from fastapi.responses import JSONResponse

from receiptflow.adapters.inbound.http.schemas import (
    ReviewDecisionRequest,
    serialize_case_snapshot,
    serialize_case_summary,
)
from receiptflow.domain.exceptions import ResourceNotFoundError
from receiptflow.ports.driving import (
    CaseReviewDrivingPort,
    CaseSubmissionDrivingPort,
    ReviewDecisionInput,
)
from receiptflow.ports.security import AuthenticatorPort, RateLimiterPort
from receiptflow.ports.storage import ReceiptStoragePort


def build_cases_router(
    *,
    submission_port: CaseSubmissionDrivingPort,
    review_port: CaseReviewDrivingPort,
    storage_port: ReceiptStoragePort,
    authenticator: AuthenticatorPort,
    rate_limiter: RateLimiterPort,
    submit_limit_per_min: int,
    review_limit_per_min: int,
) -> APIRouter:
    """Create FastAPI router exposing /v1/cases endpoints."""
    router = APIRouter(prefix="/v1/cases", tags=["cases"])

    @router.post("", status_code=202)
    async def submit_case(
        file: Annotated[UploadFile, File(...)],
        purpose: Annotated[str, Form(...)],
        description: Annotated[str, Form()] = "",
        authorization: Annotated[str | None, Header()] = None,
    ) -> JSONResponse:
        actor = authenticator.authenticate_bearer(authorization)
        rate_limiter.check_quota(f"submit:{actor.user_id}", submit_limit_per_min)
        raw_bytes = await file.read()
        snapshot = submission_port.submit_new_case(
            actor=actor,
            image_bytes=raw_bytes,
            mime_type=file.content_type or "image/jpeg",
            purpose=purpose,
            description=description,
        )
        return JSONResponse(status_code=202, content=serialize_case_snapshot(snapshot))

    @router.get("")
    def list_cases(
        processing_status: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        cases = submission_port.list_cases_for_actor(
            actor, processing_status=processing_status, limit=limit
        )
        return {"items": [serialize_case_summary(c) for c in cases]}

    @router.get("/{expense_case_id}")
    def get_case_detail(
        expense_case_id: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        snapshot = submission_port.get_case_for_actor(actor, expense_case_id)
        return serialize_case_snapshot(snapshot)

    @router.get("/{expense_case_id}/versions/{version_number}/image")
    def get_version_image(
        expense_case_id: str,
        version_number: int,
        authorization: Annotated[str | None, Header()] = None,
    ) -> Response:
        actor = authenticator.authenticate_bearer(authorization)
        snapshot = submission_port.get_case_for_actor(actor, expense_case_id)
        matched = next((v for v in snapshot.versions if v.version_number == version_number), None)
        if matched is None:
            raise ResourceNotFoundError(
                f"Version {version_number} not found on case '{expense_case_id}'"
            )
        img_bytes, mime = storage_port.read_receipt_bytes(matched.storage_key)
        return Response(content=img_bytes, media_type=mime)

    @router.post("/{expense_case_id}/versions", status_code=202)
    async def resubmit_case_version(
        expense_case_id: str,
        file: Annotated[UploadFile, File(...)],
        authorization: Annotated[str | None, Header()] = None,
    ) -> JSONResponse:
        actor = authenticator.authenticate_bearer(authorization)
        rate_limiter.check_quota(f"submit:{actor.user_id}", submit_limit_per_min)
        raw_bytes = await file.read()
        snapshot = submission_port.resubmit_version(
            actor=actor,
            expense_case_id=expense_case_id,
            image_bytes=raw_bytes,
            mime_type=file.content_type or "image/jpeg",
        )
        return JSONResponse(status_code=202, content=serialize_case_snapshot(snapshot))

    @router.post("/{expense_case_id}/reviews")
    def review_case(
        expense_case_id: str,
        body: ReviewDecisionRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        rate_limiter.check_quota(f"review:{actor.user_id}", review_limit_per_min)
        snapshot = review_port.review_from_input(
            actor,
            ReviewDecisionInput(
                expense_case_id=expense_case_id,
                submission_version_id=body.submission_version_id,
                decision_type=body.decision_type,
                seller=body.seller,
                seller_address=body.seller_address,
                timestamp=body.timestamp,
                total_cost=body.total_cost,
                currency=body.currency,
                change_request_message=body.change_request_message,
            ),
        )
        return serialize_case_snapshot(snapshot)

    return router
