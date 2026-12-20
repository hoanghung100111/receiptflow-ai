"""TDD tests for Vietnam MST checksum, VietQR EMVCo, MISA CSV, S3 stateless storage."""

import io
from decimal import Decimal
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from receiptflow.adapters.outbound.storage.s3_receipt_storage import S3ReceiptStorageAdapter
from receiptflow.adapters.outbound.storage.s3_sigv4_storage import S3SigV4Presigner
from receiptflow.bootstrap import build_application_container
from receiptflow.config.loader import SettingsLoader
from receiptflow.domain.vn_accounting import (
    MisaVoucherRow,
    build_vietqr_emv_payload,
    render_misa_accounting_csv,
    validate_vietnam_mst,
)

ADMIN_HDR = {"Authorization": "Bearer dev-admin-token"}
SUBMITTER_HDR = {"Authorization": "Bearer dev-submitter-token"}


def _sample_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 180), color=(245, 245, 245)).save(buf, format="JPEG")
    return buf.getvalue()


def test_vietnam_mst_gdt_modulo11_checksum() -> None:
    """Valid 10-digit and 13-digit branch MSTs pass; corrupted check digit fails."""
    # Vietcombank MST: 0100112437 (official GDT valid checksum)
    assert validate_vietnam_mst("0100112437").is_valid is True
    branch = validate_vietnam_mst("0100112437-001")
    assert branch.is_valid is True and branch.is_branch is True
    assert validate_vietnam_mst("0100112438").is_valid is False
    assert validate_vietnam_mst("ABC123").is_valid is False


def test_vietqr_emv_payload_and_misa_csv_export(tmp_path: Path) -> None:
    """VietQR produces valid EMVCo CRC16 string and MISA endpoint enforces finance RBAC."""
    qr = build_vietqr_emv_payload(
        bank_bin="970436",
        account_number="0011001234567",
        amount_vnd=Decimal("450000"),
        reference="EXP-20261220-001",
    )
    assert qr.startswith("000201010212")
    assert "A000000727" in qr
    assert "5303704" in qr
    assert len(qr.split("6304")[-1]) == 4

    csv_text = render_misa_accounting_csv(
        [
            MisaVoucherRow(
                voucher_date="2026-12-20",
                case_code="EXP-001",
                seller_tax_id="0100112437",
                seller_name="Highlands Coffee",
                description="Client meeting",
                debit_account="6428",
                credit_account="1121",
                amount_vnd=Decimal("185000"),
                currency="VND",
                category_code="MEALS",
            )
        ]
    )
    assert csv_text.startswith("\ufeffNgayChungTu,SoChungTu,MaSoThue")
    assert "0100112437,Highlands Coffee" in csv_text

    settings = SettingsLoader(
        env={
            "APP_ENV": "dev",
            "SERVICE_ROLE": "api",
            "N8N_WEBHOOK_SECRET": "test-hmac-secret-32-bytes-minimum",
        }
    ).load()
    settings = settings.model_copy(
        update={"storage": settings.storage.model_copy(update={"root_dir": tmp_path / "receipts"})}
    )
    container = build_application_container(settings)
    with TestClient(container.http_app) as client:
        assert (
            client.get("/v1/accounting/export/misa-csv", headers=SUBMITTER_HDR).status_code == 403
        )
        ok = client.get("/v1/accounting/export/misa-csv", headers=ADMIN_HDR)
        assert ok.status_code == 200
        assert "NgayChungTu" in ok.text

        mst = client.get("/v1/accounting/validate-mst/0100112437", headers=SUBMITTER_HDR)
        assert mst.status_code == 200 and mst.json()["is_valid"] is True

        vqr = client.post(
            "/v1/accounting/vietqr",
            headers=ADMIN_HDR,
            json={
                "bank_bin": "970436",
                "account_number": "0011001234567",
                "amount_vnd": "250000",
                "reference": "EXP-001",
            },
        )
        assert vqr.status_code == 200 and vqr.json()["emv_qr_payload"].startswith("000201")


def test_stateless_s3_receipt_storage_put_and_get_roundtrip() -> None:
    """S3ReceiptStorageAdapter uploads normalized JPEG via SigV4 PUT and reads back via GET."""
    bucket_store: dict[str, bytes] = {}

    def _mock_s3(request: httpx.Request) -> httpx.Response:
        key = request.url.path
        if request.method == "PUT":
            assert "X-Amz-Signature=" in str(request.url)
            bucket_store[key] = request.content
            return httpx.Response(200)
        if request.method == "GET":
            assert "X-Amz-Signature=" in str(request.url)
            if key not in bucket_store:
                return httpx.Response(404)
            return httpx.Response(200, content=bucket_store[key])
        return httpx.Response(405)

    presigner = S3SigV4Presigner(
        endpoint_url="https://r2.example.com",
        bucket="receiptflow-prod",
        access_key_id="test-ak",
        secret_access_key="test-sk",
    )
    adapter = S3ReceiptStorageAdapter(
        presigner=presigner,
        http_client=httpx.Client(transport=httpx.MockTransport(_mock_s3)),
    )
    stored = adapter.store_receipt(
        _sample_jpeg_bytes(), "image/jpeg", case_code="EXP-S3-01", version_number=1
    )
    assert stored.storage_key.startswith("EXP-S3-01/v1_")
    assert stored.storage_key.endswith(".jpg")
    raw, mime = adapter.read_receipt_bytes(stored.storage_key)
    assert mime == "image/jpeg"
    assert len(raw) == stored.file_size_bytes
