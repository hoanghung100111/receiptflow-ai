"""Cloud LLM/VLM adapters enforcing Strict JSON Schema constrained decoding."""

import base64
import json
import time
from typing import Any

import httpx

from receiptflow.adapters.outbound.ai_cloud.http_retry_client import post_json_with_bounded_retry
from receiptflow.domain.exceptions import ExternalDependencyError
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.value_objects import (
    PipelineExecutionOutput,
    RawStructuredExtraction,
)
from receiptflow.ports.ai_extraction import OcrEnginePort, StructuredExtractorPort

RECEIPT_JSON_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "receipt_extraction",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "seller",
                "seller_line_ids",
                "seller_address",
                "seller_address_line_ids",
                "timestamp",
                "timestamp_line_ids",
                "total_cost_raw",
                "total_cost_line_ids",
                "currency",
            ],
            "properties": {
                "seller": {"type": ["string", "null"]},
                "seller_line_ids": {"type": "array", "items": {"type": "string"}},
                "seller_address": {"type": ["string", "null"]},
                "seller_address_line_ids": {"type": "array", "items": {"type": "string"}},
                "timestamp": {"type": ["string", "null"]},
                "timestamp_line_ids": {"type": "array", "items": {"type": "string"}},
                "total_cost_raw": {"type": ["string", "null"]},
                "total_cost_line_ids": {"type": "array", "items": {"type": "string"}},
                "currency": {"type": ["string", "null"]},
            },
        },
    },
}


def _parse_structured_json(data: dict[str, Any]) -> RawStructuredExtraction:
    choices = data.get("choices") or []
    raw_content = ((choices[0] if choices else {}).get("message") or {}).get("content")
    if not isinstance(raw_content, str) or not raw_content.strip():
        raise ExternalDependencyError("Empty structured output from Cloud model", retryable=True)
    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError as exc:
        raise ExternalDependencyError(
            "Model violated Strict JSON Schema contract", retryable=False
        ) from exc

    return RawStructuredExtraction(
        seller_raw=parsed.get("seller"),
        seller_address_raw=parsed.get("seller_address"),
        timestamp_raw=parsed.get("timestamp"),
        total_cost_raw=parsed.get("total_cost_raw"),
        currency_raw=parsed.get("currency"),
        seller_line_ids=tuple(str(x) for x in (parsed.get("seller_line_ids") or [])),
        seller_address_line_ids=tuple(
            str(x) for x in (parsed.get("seller_address_line_ids") or [])
        ),
        timestamp_line_ids=tuple(str(x) for x in (parsed.get("timestamp_line_ids") or [])),
        total_cost_line_ids=tuple(str(x) for x in (parsed.get("total_cost_line_ids") or [])),
    )


def _estimate_token_cost(usage: dict[str, Any], cost_in_1k: float, cost_out_1k: float) -> float:
    in_tok = int(usage.get("prompt_tokens") or 0)
    out_tok = int(usage.get("completion_tokens") or 0)
    return round((in_tok / 1000.0) * cost_in_1k + (out_tok / 1000.0) * cost_out_1k, 6)


class CloudStructuredLlmAdapter:
    """Extracts 4 canonical receipt fields from [Lxx] spatial OCR text via Cloud LLM."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        model: str,
        api_key: str | None = None,
        timeout_seconds: float = 15.0,
        max_output_tokens: int = 512,
        temperature: float = 0.0,
        max_retries: int = 2,
        retry_base_delay_seconds: float = 0.5,
        seed: int = 42,
        cost_per_1k_input_tokens_usd: float = 0.00015,
        cost_per_1k_output_tokens_usd: float = 0.00060,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._endpoint_url = endpoint_url
        self._model = model
        self._api_key = api_key
        self._max_tokens = max_output_tokens
        self._temperature = temperature
        self._max_retries = max_retries
        self._base_delay = retry_base_delay_seconds
        self._seed = seed
        self._cost_in = cost_per_1k_input_tokens_usd
        self._cost_out = cost_per_1k_output_tokens_usd
        self._client = http_client or httpx.Client(timeout=timeout_seconds)

    @property
    def model_version(self) -> str:
        """Return configured LLM model identifier."""
        return self._model

    def extract_from_spatial_text(
        self, spatial_ocr_text: str, prompt_template: str
    ) -> tuple[RawStructuredExtraction, float, float]:
        """Send spatial [Lxx] prompt with Strict JSON Schema returning parsed extraction."""
        if not self._api_key:
            raise ExternalDependencyError("LLM_API_KEY is not configured", retryable=False)

        prompt_filled = prompt_template.replace("{{SPATIAL_OCR_TEXT}}", spatial_ocr_text)
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self._model,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "seed": self._seed,
            "response_format": RECEIPT_JSON_SCHEMA,
            "messages": [{"role": "user", "content": prompt_filled}],
        }

        t0 = time.perf_counter()
        data = post_json_with_bounded_retry(
            self._client,
            self._endpoint_url,
            headers=headers,
            json_payload=payload,
            max_retries=self._max_retries,
            base_delay_seconds=self._base_delay,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        usage = dict(data.get("usage") or {})
        cost = _estimate_token_cost(usage, self._cost_in, self._cost_out)
        return _parse_structured_json(data), elapsed_ms, cost


class TwoStageOcrLlmPipelineAdapter:
    """Composite Pipeline A (PaddleOCR-VL -> LLM) or Pipeline C (Unlimited-OCR -> LLM)."""

    def __init__(
        self,
        *,
        pipeline_code: str,
        ocr_engine: OcrEnginePort,
        extractor: StructuredExtractorPort,
        layout_builder: SpatialLayoutBuilder,
        prompt_template: str,
    ) -> None:
        self._pipeline_code = pipeline_code
        self._ocr = ocr_engine
        self._extractor = extractor
        self._layout = layout_builder
        self._prompt_template = prompt_template

    @property
    def pipeline_code(self) -> str:
        """Return canonical pipeline code."""
        return self._pipeline_code

    def execute(self, image_bytes: bytes, mime_type: str) -> PipelineExecutionOutput:
        """Run Cloud OCR, build [Lxx] spatial rows, extract fields via Strict Schema LLM."""
        t0 = time.perf_counter()
        ocr_lines, ocr_ms = self._ocr.recognize_receipt(image_bytes, mime_type)
        spatial_lines, spatial_text = self._layout.build_lines(ocr_lines)
        raw_ext, llm_ms, cost_usd = self._extractor.extract_from_spatial_text(
            spatial_text, self._prompt_template
        )
        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return PipelineExecutionOutput(
            pipeline_code=self._pipeline_code,
            ocr_model_version=self._ocr.model_version,
            llm_model_version=self._extractor.model_version,
            ocr_lines=ocr_lines,
            spatial_lines=spatial_lines,
            spatial_text=spatial_text,
            raw_extraction=raw_ext,
            ocr_latency_ms=ocr_ms,
            llm_latency_ms=llm_ms,
            total_latency_ms=total_ms,
            estimated_cost_usd=cost_usd,
        )


class CloudDirectVlmPipelineAdapter:
    """Comparative Pipeline B reading receipt images directly via Cloud VLM."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        model: str,
        api_key: str | None = None,
        prompt_template: str,
        max_pixels: int = 1290240,
        timeout_seconds: float = 20.0,
        max_output_tokens: int = 512,
        temperature: float = 0.0,
        max_retries: int = 2,
        retry_base_delay_seconds: float = 0.5,
        cost_per_1k_input_tokens_usd: float = 0.00015,
        cost_per_1k_output_tokens_usd: float = 0.00060,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._endpoint_url = endpoint_url
        self._model = model
        self._api_key = api_key
        self._prompt_template = prompt_template
        self._max_pixels = max_pixels
        self._max_tokens = max_output_tokens
        self._temperature = temperature
        self._max_retries = max_retries
        self._base_delay = retry_base_delay_seconds
        self._cost_in = cost_per_1k_input_tokens_usd
        self._cost_out = cost_per_1k_output_tokens_usd
        self._client = http_client or httpx.Client(timeout=timeout_seconds)

    @property
    def pipeline_code(self) -> str:
        """Return Pipeline B identifier."""
        return "B_direct_vlm"

    def execute(self, image_bytes: bytes, mime_type: str) -> PipelineExecutionOutput:
        """Send image with pixel budget directly to Cloud VLM enforcing Strict JSON Schema."""
        if not self._api_key:
            raise ExternalDependencyError("VLM_API_KEY is not configured", retryable=False)

        data_uri = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self._model,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "response_format": RECEIPT_JSON_SCHEMA,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": data_uri, "max_pixels": self._max_pixels},
                        },
                        {"type": "text", "text": self._prompt_template},
                    ],
                }
            ],
        }

        t0 = time.perf_counter()
        data = post_json_with_bounded_retry(
            self._client,
            self._endpoint_url,
            headers=headers,
            json_payload=payload,
            max_retries=self._max_retries,
            base_delay_seconds=self._base_delay,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        cost = _estimate_token_cost(dict(data.get("usage") or {}), self._cost_in, self._cost_out)
        raw_ext = _parse_structured_json(data)

        return PipelineExecutionOutput(
            pipeline_code="B_direct_vlm",
            ocr_model_version="direct-vlm",
            llm_model_version=self._model,
            ocr_lines=(),
            spatial_lines=(),
            spatial_text="",
            raw_extraction=raw_ext,
            ocr_latency_ms=0.0,
            llm_latency_ms=elapsed_ms,
            total_latency_ms=elapsed_ms,
            estimated_cost_usd=cost,
        )
