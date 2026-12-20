"""Pure Python Vietnam accounting utilities for MST checksum, VietQR EMVCo, MISA CSV."""

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

_MST_WEIGHTS: tuple[int, ...] = (31, 29, 23, 19, 17, 13, 7, 5, 3)
_MST_PATTERN = re.compile(r"^(\d{10})(?:-(\d{3}))?$")
_BANK_BIN_PATTERN = re.compile(r"^\d{6}$")
_ACCOUNT_PATTERN = re.compile(r"^[A-Za-z0-9]{4,34}$")


@dataclass(frozen=True)
class MstValidationResult:
    """Outcome of verifying a Vietnam GDT enterprise tax code (Ma So Thue)."""

    tax_id: str
    is_valid: bool
    is_branch: bool
    reason: str


@dataclass(frozen=True)
class MisaVoucherRow:
    """Single approved expense voucher row formatted for MISA AMIS / Fast Accounting."""

    voucher_date: str
    case_code: str
    seller_tax_id: str
    seller_name: str
    description: str
    debit_account: str
    credit_account: str
    amount_vnd: Decimal
    currency: str
    category_code: str


def validate_vietnam_mst(raw_tax_id: str) -> MstValidationResult:
    """Verify 10-digit or 13-digit Vietnam tax ID using official GDT modulo-11 checksum."""
    cleaned = raw_tax_id.strip().replace(" ", "")
    match = _MST_PATTERN.match(cleaned)
    if not match:
        return MstValidationResult(
            cleaned, False, False, "Expected 10 digits or 10-3 branch format"
        )
    base10, branch = match.group(1), match.group(2)
    weighted_sum = sum(int(base10[i]) * _MST_WEIGHTS[i] for i in range(9))
    expected_check = 10 - (weighted_sum % 11)
    if expected_check == 10 or expected_check != int(base10[9]):
        return MstValidationResult(cleaned, False, branch is not None, "GDT checksum mismatch")
    return MstValidationResult(cleaned, True, branch is not None, "OK")


def _emv_tlv(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def _crc16_ccitt_false(payload: str) -> str:
    crc = 0xFFFF
    for byte in payload.encode("utf-8"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def build_vietqr_emv_payload(
    *,
    bank_bin: str,
    account_number: str,
    amount_vnd: Decimal,
    reference: str,
) -> str:
    """Build standard Napas 247 / EMVCo VietQR payload string with CRC16-CCITT."""
    bin_clean = bank_bin.strip()
    acc_clean = account_number.strip()
    if not _BANK_BIN_PATTERN.match(bin_clean):
        raise ValueError("bank_bin must be a 6-digit Napas BIN (e.g. 970436 for Vietcombank)")
    if not _ACCOUNT_PATTERN.match(acc_clean):
        raise ValueError("account_number must be 4-34 alphanumeric characters")
    if amount_vnd <= Decimal("0"):
        raise ValueError("amount_vnd must be positive")

    beneficiary = _emv_tlv("00", bin_clean) + _emv_tlv("01", acc_clean)
    merchant_acct = (
        _emv_tlv("00", "A000000727") + _emv_tlv("01", beneficiary) + _emv_tlv("02", "QRIBFTTA")
    )
    amount_str = str(int(amount_vnd.quantize(Decimal("1"))))
    ref_clean = re.sub(r"[^A-Za-z0-9 \-]", "", reference.strip())[:50] or "RECEIPTFLOW"
    additional = _emv_tlv("08", ref_clean)

    body = (
        _emv_tlv("00", "01")
        + _emv_tlv("01", "12")
        + _emv_tlv("38", merchant_acct)
        + _emv_tlv("53", "704")
        + _emv_tlv("54", amount_str)
        + _emv_tlv("58", "VN")
        + _emv_tlv("62", additional)
        + "6304"
    )
    return body + _crc16_ccitt_false(body)


def render_misa_accounting_csv(rows: Sequence[MisaVoucherRow]) -> str:
    """Serialize approved ExpenseCases to UTF-8 BOM CSV importable into MISA AMIS."""
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "NgayChungTu",
            "SoChungTu",
            "MaSoThue",
            "NhaCungCap",
            "DienGiai",
            "TaiKhoanNo",
            "TaiKhoanCo",
            "SoTienVND",
            "LoaiTien",
            "KhoanMucChiPhi",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row.voucher_date,
                row.case_code,
                row.seller_tax_id,
                row.seller_name,
                row.description,
                row.debit_account,
                row.credit_account,
                str(row.amount_vnd.quantize(Decimal("1"))),
                row.currency,
                row.category_code,
            ]
        )
    return buf.getvalue()
