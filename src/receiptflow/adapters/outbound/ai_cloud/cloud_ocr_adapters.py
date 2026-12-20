"""Cloud OCR adapters for PaddleOCR-VL layout parsing plus Baidu Unlimited-OCR."""

import base64
import time
from typing import Any

import httpx

from receiptflow.adapters.outbound.ai_cloud.http_retry_client import post_json_with_bounded_retry
from receiptflow.domain.exceptions import ExternalDependencyError
from receiptflow.domain.value_objects import BoundingBox, OcrTextLine


class CloudPaddleOcrVlAdapter:
    """Calls Cloud PaddleOCR-VL disabling unused formula/chart branches for low latency."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        model: str = "PaddleOCR-VL-1.6",
        api_key: str | None = None,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        retry_base_delay_seconds: float = 0.5,
        use_doc_orientation_classify: bool = True,
        use_doc_unwarping: bool = True,
        use_chart_recognition: bool = False,
        use_formula_recognition: bool = False,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._endpoint_url = endpoint_url
        self._model = model
        self._api_key = api_key
        self._max_retries = max_retries
        self._base_delay = retry_base_delay_seconds
        self._use_orientation = use_doc_orientation_classify
        self._use_unwarp = use_doc_unwarping
        self._use_chart = use_chart_recognition
        self._use_formula = use_formula_recognition
        self._client = http_client or httpx.Client(timeout=timeout_seconds)

    @property
    def model_version(self) -> str:
        """Return configured PaddleOCR-VL model identifier."""
        return self._model

    def recognize_receipt(
        self, image_bytes: bytes, mime_type: str
    ) -> tuple[tuple[OcrTextLine, ...], float]:
        """Invoke Cloud PaddleOCR-VL layout-parsing endpoint returning detected boxes."""
        if not self._api_key:
            raise ExternalDependencyError(
                "PADDLE_OCR_VL_API_KEY is not configured", retryable=False
            )

        b64_file = base64.b64encode(image_bytes).decode("ascii")
        headers = {
            "Authorization": f"token {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "file": b64_file,
            "fileType": 1,
            "model": self._model,
            "useDocOrientationClassify": self._use_orientation,
            "useDocUnwarping": self._use_unwarp,
            "useChartRecognition": self._use_chart,
            "useFormulaRecognition": self._use_formula,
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
        return self._extract_lines(data), elapsed_ms

    @staticmethod
    def _extract_lines(data: dict[str, Any]) -> tuple[OcrTextLine, ...]:
        result = data.get("result") or {}
        pages = result.get("layoutParsingResults") or []
        lines: list[OcrTextLine] = []

        for page in pages:
            pruned = (page.get("prunedResult") or {}).get("parsing_res_list") or []
            for idx, block in enumerate(pruned):
                text = str(block.get("block_content") or "").strip()
                if not text:
                    continue
                raw_bbox = block.get("block_bbox") or [0, idx * 24, 240, idx * 24 + 20]
                if len(raw_bbox) >= 4:
                    bbox = BoundingBox(
                        int(raw_bbox[0]),
                        int(raw_bbox[1]),
                        int(raw_bbox[2]),
                        int(raw_bbox[3]),
                    )
                else:
                    bbox = BoundingBox(0, idx * 24, 240, idx * 24 + 20)
                lines.append(OcrTextLine(text=text, bbox=bbox))

            if not pruned:
                md_text = str((page.get("markdown") or {}).get("text") or "").strip()
                for row_i, row in enumerate(md_text.splitlines()):
                    if row.strip():
                        lines.append(
                            OcrTextLine(
                                text=row.strip(),
                                bbox=BoundingBox(0, row_i * 24, 300, row_i * 24 + 20),
                            )
                        )
        return tuple(lines)


class CloudUnlimitedOcrAdapter:
    """Calls Cloud Baidu Unlimited-OCR multimodal endpoint for comparative Pipeline C."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        model: str = "unlimited-ocr-2",
        api_key: str | None = None,
        timeout_seconds: float = 25.0,
        max_output_tokens: int = 4096,
        temperature: float = 0.0,
        max_retries: int = 2,
        retry_base_delay_seconds: float = 0.5,
        transcription_prompt: str = "",
        http_client: httpx.Client | None = None,
    ) -> None:
        self._endpoint_url = endpoint_url
        self._model = model
        self._api_key = api_key
        self._max_tokens = max_output_tokens
        self._temperature = temperature
        self._max_retries = max_retries
        self._base_delay = retry_base_delay_seconds
        self._transcription_prompt = transcription_prompt
        self._client = http_client or httpx.Client(timeout=timeout_seconds)

    @property
    def model_version(self) -> str:
        """Return configured Unlimited-OCR model identifier."""
        return self._model

    def recognize_receipt(
        self, image_bytes: bytes, mime_type: str
    ) -> tuple[tuple[OcrTextLine, ...], float]:
        """Transcribe receipt image via Cloud Unlimited-OCR returning synthetic row boxes."""
        if not self._api_key:
            raise ExternalDependencyError(
                "UNLIMITED_OCR_API_KEY is not configured", retryable=False
            )

        data_uri = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self._model,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_uri}},
                        {
                            "type": "text",
                            "text": self._transcription_prompt,
                        },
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

        choices = data.get("choices") or []
        content = str(((choices[0] if choices else {}).get("message") or {}).get("content") or "")
        rows: list[OcrTextLine] = []
        for idx, raw_line in enumerate(content.splitlines()):
            stripped = raw_line.strip()
            if stripped:
                rows.append(
                    OcrTextLine(
                        text=stripped,
                        bbox=BoundingBox(0, idx * 26, 320, idx * 26 + 20),
                    )
                )
        return tuple(rows), elapsed_ms
