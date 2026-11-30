"""Unit tests for pure domain entities, Vietnamese normalization, spatial layout, verification."""

from decimal import Decimal

import pytest

from receiptflow.domain.entities import ExpenseCase
from receiptflow.domain.enums import (
    CaseProcessingStatus,
    DecisionType,
    RiskFlag,
    SyncStatus,
)
from receiptflow.domain.exceptions import InvalidStateTransitionError
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.value_objects import (
    BoundingBox,
    NormalizationLexicon,
    OcrTextLine,
)
from receiptflow.domain.verification import ReceiptVerificationService


def _sample_lexicon() -> NormalizationLexicon:
    return NormalizationLexicon(
        currency_aliases={
            "đ": "VND",
            "d": "VND",
            "vnd": "VND",
            "vnđ": "VND",
            "đồng": "VND",
            "usd": "USD",
            "$": "USD",
        },
        shorthand_thousand_suffixes=("k", "nghìn", "nghin"),
        total_line_keywords=("tổng thanh toán", "tổng cộng", "thành tiền", "total"),
        subtotal_keywords=("cộng tiền hàng", "tạm tính", "subtotal"),
        discount_keywords=("chiết khấu", "giảm giá", "discount"),
        tax_keywords=("vat", "thuế gtgt", "tax"),
        non_total_cash_keywords=("tiền khách đưa", "tiền thừa", "trả lại", "change"),
        seller_prefix_stopwords=("cửa hàng", "siêu thị"),
    )


def test_vietnamese_amount_normalization_handles_thousand_separators_and_shorthand() -> None:
    normalizer = ReceiptFieldNormalizer(_sample_lexicon())

    res_dot = normalizer.normalize_amount("185.000đ")
    assert res_dot.amount == Decimal("185000")
    assert res_dot.currency == "VND"

    res_comma = normalizer.normalize_amount("1,250,500 VND")
    assert res_comma.amount == Decimal("1250500")
    assert res_comma.currency == "VND"

    res_decimal_zero = normalizer.normalize_amount("320.500,00 VNĐ")
    assert res_decimal_zero.amount == Decimal("320500")
    assert res_decimal_zero.currency == "VND"

    res_shorthand = normalizer.normalize_amount("185k")
    assert res_shorthand.amount == Decimal("185000")
    assert res_shorthand.currency == "VND"

    res_ocr_letter_o = normalizer.normalize_amount("185.00Ođ")
    assert res_ocr_letter_o.amount == Decimal("185000")

    res_sroie_cents = normalizer.normalize_amount("60.30")
    assert res_sroie_cents.amount == Decimal("60.30")

    res_sroie_zero_cents = normalizer.normalize_amount("9.00")
    assert res_sroie_zero_cents.amount == Decimal("9.00")

    res_sroie_comma_dec = normalizer.normalize_amount("1,250.80")
    assert res_sroie_comma_dec.amount == Decimal("1250.80")

    res_unreadable = normalizer.normalize_amount("[MỜ KHÔNG ĐỌC ĐƯỢC]")
    assert res_unreadable.amount is None


def test_timestamp_and_seller_normalization() -> None:
    normalizer = ReceiptFieldNormalizer(_sample_lexicon())

    assert normalizer.normalize_timestamp("15/11/2026 - 14:30") == "2026-11-15T14:30:00"
    assert normalizer.normalize_timestamp("19-11-2026 08:40:05") == "2026-11-19T08:40:05"
    assert normalizer.normalize_timestamp("21/11/2026") == "2026-11-21"
    assert normalizer.normalize_timestamp("12-01-19") == "2019-01-12"
    assert normalizer.normalize_timestamp("25 DEC 2018") == "2018-12-25"
    assert normalizer.normalize_timestamp("invalid-date") is None

    assert normalizer.normalize_seller_for_eval("  NHÀ SÁCH   MINH AN ") == "nhà sách minh an"


def test_spatial_layout_groups_same_row_boxes_and_tracks_line_bboxes() -> None:
    builder = SpatialLayoutBuilder(y_tolerance_ratio=0.6)
    ocr_lines = [
        OcrTextLine(text="NHÀ SÁCH MINH AN", bbox=BoundingBox(40, 10, 260, 32)),
        OcrTextLine(text="185.000đ", bbox=BoundingBox(220, 92, 295, 112)),
        OcrTextLine(text="Tổng thanh toán:", bbox=BoundingBox(15, 90, 150, 110)),
    ]

    spatial_lines, formatted_text = builder.build_lines(ocr_lines)
    assert len(spatial_lines) == 2
    assert spatial_lines[0].line_id == "L01"
    assert "NHÀ SÁCH MINH AN" in spatial_lines[0].text
    assert spatial_lines[1].line_id == "L02"
    assert spatial_lines[1].text.startswith("Tổng thanh toán:")
    assert spatial_lines[1].text.endswith("185.000đ")
    assert "[L02]" in formatted_text


def test_verification_detects_arithmetic_mismatch_and_ambiguous_amounts() -> None:
    lexicon = _sample_lexicon()
    normalizer = ReceiptFieldNormalizer(lexicon)
    verifier = ReceiptVerificationService(lexicon, normalizer, min_sharpness_score=45.0)

    mismatch = verifier.verify(
        seller_normalized="highlands coffee",
        timestamp_normalized="2026-11-19T08:40:00",
        total_cost_normalized=200000,
        spatial_lines_text=(
            "[L01] HIGHLANDS COFFEE",
            "[L02] Tạm tính: 120.000đ",
            "[L03] Chiết khấu: 20.000đ",
            "[L04] VAT: 9.000đ",
            "[L05] Tổng cộng: 109.000đ",
            "[L06] Tiền khách đưa: 200.000đ",
        ),
        sharpness_score=30.0,
        is_duplicate_image=True,
    )
    assert RiskFlag.ARITHMETIC_MISMATCH in mismatch.risk_flags
    assert RiskFlag.AMBIGUOUS_AMOUNT in mismatch.risk_flags
    assert RiskFlag.LOW_IMAGE_CLARITY in mismatch.risk_flags
    assert RiskFlag.DUPLICATE_IMAGE in mismatch.risk_flags
    assert 109000 in mismatch.candidate_amounts


def test_expense_case_lifecycle_and_resubmission_invariants() -> None:
    case = ExpenseCase.create_new(
        expense_case_id="case-1",
        case_code="EXP-001",
        submitter_user_id="user-sub-1",
        purpose="Mua văn phòng phẩm",
        description="Giấy in A4",
        now_iso="2026-11-30T09:00:00Z",
    )
    assert case.processing_status == CaseProcessingStatus.SUBMITTED
    assert case.sync_status == SyncStatus.NOT_APPLICABLE

    case = case.mark_extracting("2026-11-30T09:00:02Z")
    case = case.mark_ready_for_review("2026-11-30T09:00:05Z")

    case = case.apply_review_decision(DecisionType.REQUEST_CHANGES, "2026-11-30T09:05:00Z")
    assert case.processing_status == CaseProcessingStatus.CHANGES_REQUESTED
    assert case.sync_status == SyncStatus.NOT_APPLICABLE

    case = case.register_resubmission("2026-11-30T09:10:00Z")
    assert case.current_version_number == 2
    assert case.processing_status == CaseProcessingStatus.SUBMITTED

    case = case.mark_extracting("2026-11-30T09:10:01Z").mark_ready_for_review(
        "2026-11-30T09:10:04Z"
    )
    case = case.apply_review_decision(DecisionType.APPROVE, "2026-11-30T09:12:00Z")
    assert case.processing_status == CaseProcessingStatus.APPROVED
    assert case.sync_status == SyncStatus.PENDING_SYNC

    case_sync_failed = case.apply_sync_outcome(SyncStatus.SYNC_FAILED, "2026-11-30T09:12:10Z")
    assert case_sync_failed.processing_status == CaseProcessingStatus.APPROVED
    assert case_sync_failed.sync_status == SyncStatus.SYNC_FAILED

    with pytest.raises(InvalidStateTransitionError):
        case.register_resubmission("2026-11-30T09:15:00Z")
