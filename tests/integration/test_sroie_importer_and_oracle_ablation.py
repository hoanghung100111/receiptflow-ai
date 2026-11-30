"""Integration tests for HuggingFace ICDAR2019-SROIE importer plus Oracle OCR ablation."""

import io
import json
from decimal import Decimal
from pathlib import Path

import httpx
from PIL import Image

from receiptflow.adapters.outbound.storage.huggingface_sroie_importer import (
    HuggingFaceSroieImporterAdapter,
)
from receiptflow.adapters.outbound.storage.jsonl_manifest_loader import (
    JsonlDatasetManifestAdapter,
)
from receiptflow.application.run_benchmark import RunBenchmarkUseCase
from receiptflow.domain.data_quality_auditor import DataOpsBounds, DataQualityAuditor
from receiptflow.domain.normalization import ReceiptFieldNormalizer
from receiptflow.domain.spatial_layout import SpatialLayoutBuilder
from receiptflow.domain.value_objects import (
    NormalizationLexicon,
    RawStructuredExtraction,
)


def _tiny_jpeg() -> bytes:
    img = Image.new("RGB", (200, 300), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


class FakeOracleLlmExtractor:
    """Fake StructuredExtractorPort verifying [Lxx] lines built from SROIE oracle words."""

    @property
    def model_version(self) -> str:
        return "fake-oracle-llm"

    def extract_from_spatial_text(
        self, spatial_ocr_text: str, prompt_template: str
    ) -> tuple[RawStructuredExtraction, float, float]:
        assert "[L01]" in spatial_ocr_text
        assert "60.30" in spatial_ocr_text
        return (
            RawStructuredExtraction(
                seller_raw="INDAH GIFT & HOME DECO",
                seller_address_raw="27, JALAN DEDAP 13",
                timestamp_raw="19/10/2018",
                total_cost_raw="60.30",
                currency_raw="MYR",
                total_cost_line_ids=("L02",),
            ),
            310.0,
            0.00018,
        )


def test_sroie_importer_groups_merchant_chains_disjointly_and_supports_oracle_ablation(
    tmp_path: Path,
) -> None:
    jpeg_bytes = _tiny_jpeg()

    def hf_mock(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "img.hf.test" in url:
            return httpx.Response(200, content=jpeg_bytes)
        split = request.url.params.get("split")
        if split == "train":
            rows = [
                {
                    "row": {
                        "key": "X001",
                        "image": {"src": "https://img.hf.test/X001.jpg"},
                        "entities": {
                            "company": "INDAH GIFT & HOME DECO",
                            "date": "19/10/2018",
                            "address": "27, JALAN DEDAP 13",
                            "total": "60.30",
                        },
                        "words": ["INDAH GIFT & HOME DECO", "TOTAL: 60.30"],
                        "bboxes": [[10, 10, 200, 30], [10, 80, 180, 100]],
                    }
                },
                {
                    "row": {
                        "key": "X002",
                        "image": {"src": "https://img.hf.test/X002.jpg"},
                        "entities": {
                            "company": "MR D.I.Y. (JOHOR) SDN BHD",
                            "date": "12-01-19",
                            "address": "LOT 1851-A",
                            "total": "33.90",
                        },
                        "words": ["MR D.I.Y.", "33.90"],
                        "bboxes": [[10, 10, 150, 30], [10, 90, 140, 110]],
                    }
                },
                {
                    "row": {
                        "key": "X003",
                        "image": {"src": "https://img.hf.test/X003.jpg"},
                        "entities": {
                            "company": "MR D.I.Y. (M) SDN BHD",
                            "date": "18-11-18",
                            "address": "LOT 1851-B",
                            "total": "30.90",
                        },
                        "words": ["MR D.I.Y.", "30.90"],
                        "bboxes": [[10, 10, 150, 30], [10, 90, 140, 110]],
                    }
                },
            ]
            return httpx.Response(200, json={"rows": rows})
        return httpx.Response(
            200,
            json={
                "rows": [
                    {
                        "row": {
                            "key": "X999",
                            "image": {"src": "https://img.hf.test/X999.jpg"},
                            "entities": {
                                "company": "POPULAR BOOK CO.",
                                "date": "25 DEC 2018",
                                "address": "JOHOR",
                                "total": "19.50",
                            },
                            "words": ["POPULAR BOOK CO.", "19.50"],
                            "bboxes": [[10, 10, 150, 30], [10, 90, 140, 110]],
                        }
                    }
                ]
            },
        )

    lex = NormalizationLexicon(
        currency_aliases={"rm": "MYR", "đ": "VND"},
        shorthand_thousand_suffixes=("k",),
        total_line_keywords=("total",),
        subtotal_keywords=("subtotal",),
        discount_keywords=("discount",),
        tax_keywords=("tax",),
        non_total_cash_keywords=("cash",),
        seller_prefix_stopwords=(),
    )
    normalizer = ReceiptFieldNormalizer(lex, default_currency="MYR")
    manifest_out = tmp_path / "manifests" / "sroie_manifest.jsonl"

    importer = HuggingFaceSroieImporterAdapter(
        dataset_root=tmp_path,
        normalizer=normalizer,
        http_client=httpx.Client(transport=httpx.MockTransport(hf_mock)),
    )
    summary = importer.import_to_manifest(
        output_manifest_path=manifest_out,
        train_limit=3,
        test_limit=1,
    )
    assert summary["imported_total"] == 4

    loader = JsonlDatasetManifestAdapter(manifest_path=manifest_out, dataset_root=tmp_path)
    records, _ = loader.load_manifest()
    auditor = DataQualityAuditor(DataOpsBounds(min_manifest_records=4))
    auditor.enforce(records)

    diy_records = [r for r in records if "MR D.I.Y." in (r.seller.document_value or "")]
    assert len(diy_records) == 2
    assert diy_records[0].group_id == diy_records[1].group_id
    assert diy_records[0].split == diy_records[1].split

    indah = next(r for r in records if r.document_id == "sroie_X001")
    assert indah.total_cost_amount == Decimal("60.30")
    assert len(indah.oracle_ocr_lines) == 2

    bench = RunBenchmarkUseCase(manifest_port=loader, auditor=auditor, normalizer=normalizer)
    oracle_res = bench.evaluate_oracle_ocr_ablation(
        extractor=FakeOracleLlmExtractor(),
        layout_builder=SpatialLayoutBuilder(),
        prompt_template="Extract:\n{{SPATIAL_OCR_TEXT}}",
        split=indah.split,
    )
    assert oracle_res["pipeline_code"] == "D_oracle_ocr_llm"
    assert oracle_res["metrics"]["sample_count"] >= 1.0
    assert json.dumps(oracle_res)
