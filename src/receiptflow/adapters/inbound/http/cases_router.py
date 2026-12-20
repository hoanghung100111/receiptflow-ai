"""Non-blocking async FastAPI router for ExpenseCases, reports, claims, bounded uploads."""

import asyncio
import re
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Header, Query, Response, UploadFile
from fastapi.responses import ORJSONResponse

from receiptflow.adapters.inbound.http.schemas import (
    CreateExpenseReportRequest,
    PresignUploadRequest,
    ReviewDecisionRequest,
    serialize_case_snapshot,
    serialize_case_summary,
    serialize_report,
)
from receiptflow.adapters.outbound.storage.media_preprocessor import read_bounded_upload_chunks
from receiptflow.adapters.outbound.storage.s3_sigv4_storage import S3SigV4Presigner
from receiptflow.domain.exceptions import ResourceNotFoundError, ValidationDomainError
from receiptflow.domain.identifiers import generate_uuid7
from receiptflow.ports.async_driving import (
    AsyncCaseReviewDrivingPort,
    AsyncCaseSubmissionDrivingPort,
)
from receiptflow.ports.driving import ReviewDecisionInput
from receiptflow.ports.security import AuthenticatorPort, RateLimiterPort
from receiptflow.ports.storage import ReceiptStoragePort


async def _iter_upload_chunks(upload: UploadFile, chunk_size: int = 65536) -> AsyncIterator[bytes]:
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        yield chunk


def build_cases_router(
    *,
    submission_port: AsyncCaseSubmissionDrivingPort,
    review_port: AsyncCaseReviewDrivingPort,
    storage_port: ReceiptStoragePort,
    authenticator: AuthenticatorPort,
    rate_limiter: RateLimiterPort,
    submit_limit_per_min: int,
    review_limit_per_min: int,
    max_upload_bytes: int = 10_485_760,
    upload_chunk_bytes: int = 65536,
    media_cache_max_age_seconds: int = 86400,
    presign_ttl_seconds: int = 300,
    s3_presigner: S3SigV4Presigner | None = None,
) -> APIRouter:
    """Create non-blocking FastAPI router exposing /v1/cases, /v1/reports, /v1/uploads."""
    router = APIRouter(prefix="/v1", tags=["cases"])

    @router.post("/uploads/presign")
    async def presign_upload(
        body: PresignUploadRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        rate_limiter.check_quota(f"submit:{actor.user_id}", submit_limit_per_min)
        if s3_presigner is None:
            raise ValidationDomainError("Presigned object storage is not configured on this node")
        safe_name = re.sub(r"[^A-Za-z0-9_.\-]", "_", body.filename)[-80:]
        key = f"uploads/{generate_uuid7()}_{safe_name}"
        signed = s3_presigner.presign_put(key, expires_in_seconds=presign_ttl_seconds)
        return {
            "upload_url": signed.url,
            "method": signed.method,
            "storage_key": signed.storage_key,
            "expires_in_seconds": signed.expires_in_seconds,
        }

    @router.post("/reports", status_code=201)
    async def create_report(
        body: CreateExpenseReportRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        report = await submission_port.create_report(
            actor=actor,
            title=body.title,
            advance_amount_vnd=body.advance_amount_vnd,
        )
        return serialize_report(report)

    @router.get("/reports")
    async def list_reports(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        items = await submission_port.list_reports_for_actor(actor, limit=limit)
        return {"items": [serialize_report(r) for r in items]}

    @router.post("/cases", status_code=202)
    async def submit_case(
        file: Annotated[UploadFile, File(...)],
        purpose: Annotated[str, Form(...)],
        description: Annotated[str, Form()] = "",
        category_code: Annotated[str, Form()] = "GENERAL",
        expense_report_id: Annotated[str | None, Form()] = None,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
        authorization: Annotated[str | None, Header()] = None,
    ) -> ORJSONResponse:
        actor = authenticator.authenticate_bearer(authorization)
        rate_limiter.check_quota(f"submit:{actor.user_id}", submit_limit_per_min)
        raw_bytes = await read_bounded_upload_chunks(
            _iter_upload_chunks(file, chunk_size=upload_chunk_bytes), max_bytes=max_upload_bytes
        )
        snapshot = await submission_port.submit_new_case(
            actor=actor,
            image_bytes=raw_bytes,
            mime_type=file.content_type or "image/jpeg",
            purpose=purpose,
            description=description,
            category_code=category_code,
            expense_report_id=expense_report_id,
            idempotency_key=idempotency_key,
        )
        return ORJSONResponse(status_code=202, content=serialize_case_snapshot(snapshot))

    @router.get("/cases")
    async def list_cases(
        processing_status: Annotated[str | None, Query()] = None,
        expense_report_id: Annotated[str | None, Query()] = None,
        cursor: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        page = await submission_port.list_cases_page_for_actor(
            actor,
            processing_status=processing_status,
            expense_report_id=expense_report_id,
            cursor=cursor,
            limit=limit,
        )
        return {
            "items": [serialize_case_summary(c) for c in page.items],
            "next_cursor": page.next_cursor,
        }

    @router.get("/cases/{expense_case_id}")
    async def get_case_detail(
        expense_case_id: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        snapshot = await submission_port.get_case_for_actor(actor, expense_case_id)
        return serialize_case_snapshot(snapshot)

    @router.get("/cases/{expense_case_id}/versions/{version_number}/image")
    async def get_version_image(
        expense_case_id: str,
        version_number: int,
        authorization: Annotated[str | None, Header()] = None,
    ) -> Response:
        actor = authenticator.authenticate_bearer(authorization)
        snapshot = await submission_port.get_case_for_actor(actor, expense_case_id)
        matched = next((v for v in snapshot.versions if v.version_number == version_number), None)
        if matched is None:
            raise ResourceNotFoundError(
                f"Version {version_number} not found on case '{expense_case_id}'"
            )
        img_bytes, mime = await asyncio.to_thread(
            storage_port.read_receipt_bytes, matched.storage_key
        )
        return Response(
            content=img_bytes,
            media_type=mime,
            headers={
                "Cache-Control": f"private, max-age={media_cache_max_age_seconds}, immutable",
                "ETag": f'"{matched.image_sha256[:16]}"',
            },
        )

    @router.post("/cases/{expense_case_id}/versions", status_code=202)
    async def resubmit_case_version(
        expense_case_id: str,
        file: Annotated[UploadFile, File(...)],
        authorization: Annotated[str | None, Header()] = None,
    ) -> ORJSONResponse:
        actor = authenticator.authenticate_bearer(authorization)
        rate_limiter.check_quota(f"submit:{actor.user_id}", submit_limit_per_min)
        raw_bytes = await read_bounded_upload_chunks(
            _iter_upload_chunks(file, chunk_size=upload_chunk_bytes), max_bytes=max_upload_bytes
        )
        snapshot = await submission_port.resubmit_version(
            actor=actor,
            expense_case_id=expense_case_id,
            image_bytes=raw_bytes,
            mime_type=file.content_type or "image/jpeg",
        )
        return ORJSONResponse(status_code=202, content=serialize_case_snapshot(snapshot))

    @router.post("/cases/{expense_case_id}/withdraw")
    async def withdraw_case(
        expense_case_id: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        snapshot = await submission_port.withdraw_case(actor, expense_case_id)
        return serialize_case_snapshot(snapshot)

    @router.post("/cases/{expense_case_id}/claim")
    async def claim_case(
        expense_case_id: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        snapshot = await submission_port.claim_case_for_review(actor, expense_case_id)
        return serialize_case_snapshot(snapshot)

    @router.post("/cases/{expense_case_id}/reviews")
    async def review_case(
        expense_case_id: str,
        body: ReviewDecisionRequest,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        actor = authenticator.authenticate_bearer(authorization)
        rate_limiter.check_quota(f"review:{actor.user_id}", review_limit_per_min)
        snapshot = await review_port.submit_review(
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
