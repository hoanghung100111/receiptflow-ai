"""Zero-dependency Hugging Face ICDAR2019-SROIE importer building governed JSONL manifests."""

import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from receiptflow.domain.exceptions import ExternalDependencyError
from receiptflow.domain.normalization import ReceiptFieldNormalizer

_HF_ROWS_URL = "https://datasets-server.huggingface.co/rows"
_DATASET_ID = "jsdnrs/ICDAR2019-SROIE"
_CORP_SUFFIX_RE = re.compile(
    r"\([^)]*\)|\b(sdn\.?\s*bhd\.?|bhd\.?|plt|enterprise|co\.?|ltd\.?)\b",
    flags=re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


class HuggingFaceSroieImporterAdapter:
    """Downloads jsdnrs/ICDAR2019-SROIE rows over HTTPS writing group-disjoint manifests."""

    def __init__(
        self,
        *,
        dataset_root: Path,
        normalizer: ReceiptFieldNormalizer,
        timeout_seconds: float = 30.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._dataset_root = dataset_root.resolve()
        self._normalizer = normalizer
        self._client = http_client or httpx.Client(timeout=timeout_seconds, follow_redirects=True)

    def import_to_manifest(
        self,
        *,
        output_manifest_path: Path,
        train_limit: int = 120,
        test_limit: int = 40,
        batch_size: int = 50,
    ) -> dict[str, Any]:
        """Fetch train/test SROIE samples saving JPEG images plus JSONL manifest."""
        train_rows = self._fetch_split_rows("train", train_limit, batch_size)
        test_rows = self._fetch_split_rows("test", test_limit, batch_size)

        manifest_lines: list[str] = []
        split_counts: dict[str, int] = {"dev": 0, "val": 0, "test": 0}

        tasks: list[tuple[dict[str, Any], str, str]] = []
        for row in train_rows:
            company = str((row.get("entities") or {}).get("company") or "")
            group_id = self._merchant_group_id(company, fallback_key=str(row.get("key") or "unk"))
            assigned_split = self._deterministic_train_split(group_id)
            tasks.append((row, assigned_split, group_id))
            split_counts[assigned_split] += 1

        for row in test_rows:
            key = str(row.get("key") or "test")
            tasks.append((row, "test", f"sroie_test_{key}"))
            split_counts["test"] += 1

        def _worker(item: tuple[dict[str, Any], str, str]) -> str:
            r_data, sp, gid = item
            entry = self._materialize_row(r_data, split=sp, group_id=gid)
            return json.dumps(entry, ensure_ascii=False)

        with ThreadPoolExecutor(max_workers=12) as pool:
            manifest_lines = list(pool.map(_worker, tasks))

        output_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        payload_bytes = ("\n".join(manifest_lines) + "\n").encode("utf-8")
        output_manifest_path.write_bytes(payload_bytes)

        return {
            "dataset_id": _DATASET_ID,
            "license": "cc-by-4.0",
            "imported_total": len(manifest_lines),
            "split_counts": split_counts,
            "manifest_path": str(output_manifest_path),
            "manifest_sha256": hashlib.sha256(payload_bytes).hexdigest(),
        }

    def _fetch_split_rows(self, split: str, limit: int, batch_size: int) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        offset = 0
        while len(collected) < limit:
            take = min(batch_size, limit - len(collected))
            try:
                resp = self._client.get(
                    _HF_ROWS_URL,
                    params={
                        "dataset": _DATASET_ID,
                        "config": "default",
                        "split": split,
                        "offset": offset,
                        "length": take,
                    },
                )
                resp.raise_for_status()
                batch = [dict(item["row"]) for item in (resp.json().get("rows") or [])]
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                raise ExternalDependencyError(
                    f"Failed fetching {_DATASET_ID} split '{split}': {exc}"
                ) from exc

            if not batch:
                break
            collected.extend(batch)
            offset += len(batch)
            if len(batch) < take:
                break
        return collected[:limit]

    def _materialize_row(self, row: dict[str, Any], *, split: str, group_id: str) -> dict[str, Any]:
        key = str(row["key"])
        rel_path = f"raw/sroie/{split}/{key}.jpg"
        dest = (self._dataset_root / rel_path).resolve()
        if dest.is_file():
            img_bytes = dest.read_bytes()
        else:
            img_url = str((row.get("image") or {}).get("src") or "")
            img_bytes = self._download_bytes_with_retry(img_url, key)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(img_bytes)
        sha256_hex = hashlib.sha256(img_bytes).hexdigest()

        entities = dict(row.get("entities") or {})
        raw_company = self._clean_opt(entities.get("company"))
        raw_addr = self._clean_opt(entities.get("address"))
        raw_date = self._clean_opt(entities.get("date"))
        raw_total = self._clean_opt(entities.get("total"))

        norm_seller = self._normalizer.normalize_seller_for_eval(raw_company)
        norm_addr = self._normalizer.normalize_text_display(raw_addr)
        norm_ts = self._normalizer.normalize_timestamp(raw_date)
        norm_amt = self._normalizer.normalize_amount(raw_total).amount

        words = list(row.get("words") or [])
        bboxes = list(row.get("bboxes") or [])
        oracle_lines: list[dict[str, Any]] = []
        for word, box in zip(words, bboxes, strict=False):
            text = str(word).strip()
            if text and isinstance(box, list) and len(box) >= 4:
                xs = [int(box[i]) for i in range(0, len(box), 2)]
                ys = [int(box[i]) for i in range(1, len(box), 2)]
                oracle_lines.append({"text": text, "bbox": [min(xs), min(ys), max(xs), max(ys)]})

        return {
            "document_id": f"sroie_{key}",
            "dataset_source": "icdar2019_sroie",
            "split": split,
            "group_id": group_id,
            "image_rel_path": rel_path,
            "sha256": sha256_hex,
            "allow_external_api": True,
            "allow_demo_display": True,
            "seller": {
                "document_value": raw_company,
                "normalized_value": norm_seller,
                "present": raw_company is not None,
                "readable": norm_seller is not None,
            },
            "seller_address": {
                "document_value": raw_addr,
                "normalized_value": norm_addr.lower() if norm_addr else None,
                "present": raw_addr is not None,
                "readable": norm_addr is not None,
            },
            "timestamp": {
                "document_value": raw_date,
                "normalized_value": norm_ts,
                "present": raw_date is not None,
                "readable": norm_ts is not None,
            },
            "total_cost": {
                "document_value": raw_total,
                "normalized_value": str(norm_amt) if norm_amt is not None else None,
                "present": raw_total is not None,
                "readable": norm_amt is not None,
            },
            "currency": "MYR",
            "oracle_ocr_lines": oracle_lines,
        }

    def _download_bytes_with_retry(self, url: str, key: str) -> bytes:
        for attempt in range(3):
            try:
                resp = self._client.get(url)
                resp.raise_for_status()
                return resp.content
            except httpx.HTTPError as exc:
                if attempt == 2:
                    raise ExternalDependencyError(
                        f"Failed downloading SROIE image {key}: {exc}"
                    ) from exc
                time.sleep(0.5 * (attempt + 1))
        raise ExternalDependencyError(f"Unreachable retry exhaustion for {key}")

    @staticmethod
    def _merchant_group_id(company: str, *, fallback_key: str) -> str:
        stripped = _CORP_SUFFIX_RE.sub(" ", company.lower())
        slug = _NON_ALNUM_RE.sub("_", stripped).strip("_")
        tokens = [tok for tok in slug.split("_") if tok][:3]
        if not tokens:
            return f"sroie_doc_{fallback_key}"
        return "sroie_merchant_" + "_".join(tokens)

    @staticmethod
    def _deterministic_train_split(group_id: str) -> str:
        bucket = int(hashlib.sha256(group_id.encode("utf-8")).hexdigest()[:8], 16) % 5
        return "val" if bucket == 0 else "dev"

    @staticmethod
    def _clean_opt(val: Any) -> str | None:
        if val is None:
            return None
        txt = str(val).strip()
        return txt if txt else None
