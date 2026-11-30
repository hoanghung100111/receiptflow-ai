"""Integration tests for Cloud OCR/LLM/VLM HTTP adapters (Pipelines A, B, C) plus n8n."""

import hashlib
import hmac
import json

import httpx

from receiptflow.adapters.outbound.ai_cloud.cloud_llm_vlm_adapters import (
    CloudDirectVlmPipelineAdapter,
    CloudStructuredLlmAdapter,
    TwoStageOcrLlmPipelineAdapter,
)
from receiptflow.adapters.outbound.ai_cloud.cloud_ocr_adapters import (
    CloudPaddleOcrVlAdapter,
    CloudUnlimitedOcrAdapter,
)
from receiptflow.adapters.outbound.n8n.http_n8n_dispatcher import HttpN8nWebhookAdapter
from receiptflow.domain.entities import OutboxEvent
from receiptflow.domain.enums import OutboxEventType, OutboxStatus
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder


def test_pipeline_a_paddle_ocr_vl_plus_strict_schema_llm_with_429_retry() -> None:
    ocr_calls = 0

    def ocr_handler(request: httpx.Request) -> httpx.Response:
        nonlocal ocr_calls
        ocr_calls += 1
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["useChartRecognition"] is False
        assert payload["useFormulaRecognition"] is False
        if ocr_calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0.01"}, json={"error": "rate"})
        return httpx.Response(
            200,
            json={
                "result": {
                    "layoutParsingResults": [
                        {
                            "prunedResult": {
                                "parsing_res_list": [
                                    {
                                        "block_content": "NHÀ SÁCH MINH AN",
                                        "block_bbox": [20, 10, 240, 32],
                                    },
                                    {
                                        "block_content": "Tổng thanh toán: 185.000đ",
                                        "block_bbox": [20, 100, 260, 122],
                                    },
                                ]
                            }
                        }
                    ]
                }
            },
        )

    def llm_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["response_format"]["type"] == "json_schema"
        assert "[L02]" in body["messages"][0]["content"]
        extracted = {
            "seller": "Nhà sách Minh An",
            "seller_line_ids": ["L01"],
            "seller_address": None,
            "seller_address_line_ids": [],
            "timestamp": None,
            "timestamp_line_ids": [],
            "total_cost_raw": "185.000đ",
            "total_cost_line_ids": ["L02"],
            "currency": "VND",
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(extracted)}}],
                "usage": {"prompt_tokens": 220, "completion_tokens": 65},
            },
        )

    ocr_client = httpx.Client(transport=httpx.MockTransport(ocr_handler))
    llm_client = httpx.Client(transport=httpx.MockTransport(llm_handler))

    ocr_adapter = CloudPaddleOcrVlAdapter(
        endpoint_url="https://ocr.example.com/layout-parsing",
        model="PaddleOCR-VL-1.6",
        api_key="test-ocr-key",
        http_client=ocr_client,
        max_retries=2,
        retry_base_delay_seconds=0.01,
    )
    llm_adapter = CloudStructuredLlmAdapter(
        endpoint_url="https://llm.example.com/v1/chat/completions",
        model="gemini-2.5-flash",
        api_key="test-llm-key",
        http_client=llm_client,
        max_retries=1,
        retry_base_delay_seconds=0.01,
    )
    pipeline_a = TwoStageOcrLlmPipelineAdapter(
        pipeline_code="A_paddle_vl_llm",
        ocr_engine=ocr_adapter,
        extractor=llm_adapter,
        layout_builder=SpatialLayoutBuilder(),
        prompt_template="Extract:\n{{SPATIAL_OCR_TEXT}}",
    )

    output = pipeline_a.execute(b"jpeg-bytes", "image/jpeg")
    assert ocr_calls == 2
    assert output.raw_extraction.total_cost_raw == "185.000đ"
    assert output.build_evidence_map()["total_cost"][0]["line_id"] == "L02"


def test_pipeline_b_direct_vlm_and_pipeline_c_unlimited_ocr() -> None:
    def vlm_handler(request: httpx.Request) -> httpx.Response:
        extracted = {
            "seller": "CIRCLE K",
            "seller_line_ids": [],
            "seller_address": "Cầu Giấy",
            "seller_address_line_ids": [],
            "timestamp": "2026-11-18T21:05:00",
            "timestamp_line_ids": [],
            "total_cost_raw": "68.000đ",
            "total_cost_line_ids": [],
            "currency": "VND",
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(extracted)}}],
                "usage": {"prompt_tokens": 450, "completion_tokens": 55},
            },
        )

    vlm_client = httpx.Client(transport=httpx.MockTransport(vlm_handler))
    pipeline_b = CloudDirectVlmPipelineAdapter(
        endpoint_url="https://vlm.example.com/v1/chat/completions",
        model="gemini-2.5-flash",
        api_key="vlm-key",
        prompt_template="Direct VLM prompt",
        max_pixels=1000000,
        http_client=vlm_client,
    )
    out_b = pipeline_b.execute(b"img-bytes", "image/jpeg")
    assert out_b.pipeline_code == "B_direct_vlm"
    assert out_b.raw_extraction.total_cost_raw == "68.000đ"

    def unlimited_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "CIRCLE K VIỆT NAM\n42 Xuân Thủy\nTổng cộng: 68.000đ"}}
                ]
            },
        )

    unl_client = httpx.Client(transport=httpx.MockTransport(unlimited_handler))
    unl_ocr = CloudUnlimitedOcrAdapter(
        endpoint_url="https://qianfan.baidubce.com/v2/chat/completions",
        model="unlimited-ocr-2",
        api_key="unl-key",
        http_client=unl_client,
    )
    lines, _ = unl_ocr.recognize_receipt(b"img", "image/jpeg")
    assert len(lines) == 3


def test_http_n8n_dispatcher_signs_hmac_and_sets_idempotency_header() -> None:
    secret = "hmac-test-secret"
    captured_headers: dict[str, str] = {}
    captured_body = b""

    def n8n_handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_headers, captured_body
        captured_headers = dict(request.headers)
        captured_body = request.content
        return httpx.Response(200, json={"executionId": "exec-999"})

    client = httpx.Client(transport=httpx.MockTransport(n8n_handler))
    dispatcher = HttpN8nWebhookAdapter(
        approved_sync_url="https://n8n.example.com/webhook/sync",
        change_request_url="https://n8n.example.com/webhook/changes",
        webhook_secret=secret,
        http_client=client,
    )
    event = OutboxEvent(
        outbox_event_id="ev-1",
        event_type=OutboxEventType.CASE_APPROVED_FOR_SYNC,
        expense_case_id="case-1",
        submission_version_id="ver-1",
        idempotency_key="sheets_sync:case-1:v1",
        payload={"expense_case_id": "case-1", "total_cost": 185000},
        event_status=OutboxStatus.PENDING,
        attempt_count=1,
        max_attempts=5,
        available_at="2026-11-30T10:00:00Z",
        locked_until=None,
        last_error=None,
        created_at="2026-11-30T10:00:00Z",
        dispatched_at=None,
    )
    exec_id = dispatcher.dispatch_event(event)
    assert exec_id == "exec-999"
    assert captured_headers["idempotency-key"] == "sheets_sync:case-1:v1"
    expected_sig = "sha256=" + hmac.new(secret.encode(), captured_body, hashlib.sha256).hexdigest()
    assert captured_headers["x-receiptflow-signature"] == expected_sig
    assert captured_body == b'{"expense_case_id":"case-1","total_cost":185000}'
