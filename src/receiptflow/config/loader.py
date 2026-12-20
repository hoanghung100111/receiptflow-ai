"""Single configuration loader merging base TOML files with environment overlays."""

import hashlib
import json
import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from receiptflow.config.settings import AppSettings

ALLOWED_ENVIRONMENTS: frozenset[str] = frozenset({"dev", "staging", "production"})


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, val in override.items():
        existing = merged.get(key)
        if isinstance(existing, Mapping) and isinstance(val, Mapping):
            merged[key] = _deep_merge(existing, val)
        else:
            merged[key] = val
    return merged


class SettingsLoader:
    """Loads externalized TOML configs, environment overlays, prompts into AppSettings."""

    def __init__(
        self,
        root_dir: Path | None = None,
        configs_dir: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._root = (root_dir or Path(__file__).resolve().parents[3]).resolve()
        self._configs_dir = (configs_dir or (self._root / "configs")).resolve()
        self._env: Mapping[str, str] = os.environ if env is None else env

    def load(self) -> AppSettings:
        """Assemble configuration tree, apply env overrides, validate via Pydantic."""
        env_name = self._env.get("APP_ENV", "dev").strip().lower()
        if env_name not in ALLOWED_ENVIRONMENTS:
            raise ValueError(f"Unsupported APP_ENV '{env_name}'; expected dev, staging, production")

        base_app = self._read_toml(self._configs_dir / "app.toml")
        overlay_path = self._configs_dir / "environments" / f"{env_name}.toml"
        overlay_app = self._read_toml(overlay_path) if overlay_path.is_file() else {}
        app_cfg = _deep_merge(base_app, overlay_app)

        pipelines_cfg = self._read_toml(self._configs_dir / "pipelines.toml")
        ops_cfg = self._read_toml(self._configs_dir / "ops.toml")
        lexicon_cfg = self._read_toml(self._configs_dir / "normalization_rules.toml")

        self._apply_env_overrides(app_cfg, pipelines_cfg, env_name)
        self._resolve_paths(app_cfg)

        prompts_dir = Path(app_cfg["paths"]["prompts_dir"])
        responses_cfg = self._read_toml(prompts_dir / "responses.toml")
        prompts = {
            "extract_spatial_ocr": self._read_text(prompts_dir / "extract_spatial_ocr_v1.txt"),
            "extract_direct_vlm": self._read_text(prompts_dir / "extract_direct_vlm_v1.txt"),
            "unlimited_ocr": self._read_text(prompts_dir / "unlimited_ocr_v1.txt"),
        }

        config_digest = self._compute_config_digest(app_cfg, pipelines_cfg, ops_cfg, lexicon_cfg)
        prompts_digest = self._compute_prompts_digest(prompts, responses_cfg)

        return AppSettings.model_validate(
            {
                "root_dir": self._root,
                "app": app_cfg["app"],
                "server": app_cfg["server"],
                "security": app_cfg["security"],
                "database": app_cfg["database"],
                "storage": app_cfg["storage"],
                "worker": app_cfg["worker"],
                "automation": app_cfg["automation"],
                "paths": app_cfg["paths"],
                "pipelines": pipelines_cfg,
                "lexicon": lexicon_cfg,
                "ops": ops_cfg,
                "responses": responses_cfg,
                "prompts": prompts,
                "config_sha256": config_digest,
                "prompts_sha256": prompts_digest,
            }
        )

    def _apply_env_overrides(
        self,
        app_cfg: dict[str, Any],
        pipelines_cfg: dict[str, Any],
        env_name: str,
    ) -> None:
        app_section = dict(app_cfg["app"])
        app_section["environment"] = env_name
        if role := self._env.get("SERVICE_ROLE"):
            app_section["service_role"] = role.strip().lower()
        if log_lvl := self._env.get("LOG_LEVEL"):
            app_section["log_level"] = log_lvl.strip().upper()
        app_cfg["app"] = app_section

        server_section = dict(app_cfg["server"])
        if host := self._env.get("HOST"):
            server_section["host"] = host
        if port := self._env.get("PORT"):
            server_section["port"] = int(port)
        app_cfg["server"] = server_section

        sec_section = dict(app_cfg["security"])
        if tokens_json := self._env.get("API_AUTH_TOKENS_JSON"):
            sec_section["api_auth_tokens_json"] = tokens_json
        if hmac_secret := self._env.get("N8N_WEBHOOK_SECRET"):
            sec_section["n8n_webhook_secret"] = hmac_secret
        if (oidc_on := self._env.get("OIDC_ENABLED")) is not None:
            sec_section["oidc_enabled"] = oidc_on.strip().lower() in ("1", "true", "yes")
        if oidc_iss := self._env.get("OIDC_ISSUER"):
            sec_section["oidc_issuer"] = oidc_iss
        if oidc_aud := self._env.get("OIDC_AUDIENCE"):
            sec_section["oidc_audience"] = oidc_aud
        if oidc_ui := self._env.get("OIDC_USERINFO_URL"):
            sec_section["oidc_userinfo_url"] = oidc_ui
        if oidc_sec := self._env.get("OIDC_JWT_HS256_SECRET"):
            sec_section["oidc_jwt_hs256_secret"] = oidc_sec
        app_cfg["security"] = sec_section

        db_section = dict(app_cfg["database"])
        if db_backend := self._env.get("DB_BACKEND"):
            db_section["backend"] = db_backend.strip().lower()
        if db_url := self._env.get("DATABASE_URL"):
            db_section["database_url"] = db_url
        if read_url := self._env.get("DATABASE_READ_URL"):
            db_section["read_database_url"] = read_url
        if direct_url := self._env.get("DATABASE_DIRECT_URL"):
            db_section["direct_database_url"] = direct_url
        app_cfg["database"] = db_section

        auto_section = dict(app_cfg["automation"])
        if sync_url := self._env.get("N8N_APPROVED_SYNC_WEBHOOK_URL"):
            auto_section["approved_sync_webhook_url"] = sync_url
        if cr_url := self._env.get("N8N_CHANGE_REQUEST_WEBHOOK_URL"):
            auto_section["change_request_webhook_url"] = cr_url
        if sheet_id := self._env.get("GOOGLE_SHEETS_SPREADSHEET_ID"):
            auto_section["google_sheets_spreadsheet_id"] = sheet_id
        if sheet_tok := self._env.get("GOOGLE_SHEETS_ACCESS_TOKEN"):
            auto_section["google_sheets_access_token"] = sheet_tok
        if chat_prov := self._env.get("CHAT_PROVIDER"):
            auto_section["chat_provider"] = chat_prov.strip().lower()
        if chat_url := self._env.get("CHAT_NOTIFICATION_WEBHOOK_URL"):
            auto_section["chat_notification_webhook_url"] = chat_url
        if portal_url := self._env.get("PUBLIC_PORTAL_URL"):
            auto_section["public_portal_url"] = portal_url
        app_cfg["automation"] = auto_section

        storage_section = dict(app_cfg["storage"])
        if s3_ep := self._env.get("S3_ENDPOINT_URL"):
            storage_section["s3_endpoint_url"] = s3_ep
        if s3_bucket := self._env.get("S3_BUCKET"):
            storage_section["s3_bucket"] = s3_bucket
        if s3_key := self._env.get("S3_ACCESS_KEY_ID"):
            storage_section["s3_access_key_id"] = s3_key
        if s3_sec := self._env.get("S3_SECRET_ACCESS_KEY"):
            storage_section["s3_secret_access_key"] = s3_sec
        if s3_reg := self._env.get("S3_REGION"):
            storage_section["s3_region"] = s3_reg
        app_cfg["storage"] = storage_section

        if active_pipe := self._env.get("ACTIVE_PIPELINE"):
            pipelines_cfg["active_pipeline"] = active_pipe.strip()

        self._override_endpoint(
            pipelines_cfg, "paddle_ocr_vl", "PADDLE_OCR_VL_API_KEY", "PADDLE_OCR_VL_ENDPOINT_URL"
        )
        self._override_endpoint(
            pipelines_cfg, "unlimited_ocr", "UNLIMITED_OCR_API_KEY", "UNLIMITED_OCR_ENDPOINT_URL"
        )
        self._override_endpoint(
            pipelines_cfg, "llm_extractor", "LLM_API_KEY", "LLM_ENDPOINT_URL", "LLM_MODEL"
        )
        self._override_endpoint(
            pipelines_cfg, "direct_vlm", "VLM_API_KEY", "VLM_ENDPOINT_URL", "VLM_MODEL"
        )

    def _override_endpoint(
        self,
        pipelines_cfg: dict[str, Any],
        section_name: str,
        key_env: str,
        url_env: str,
        model_env: str | None = None,
    ) -> None:
        section = dict(pipelines_cfg[section_name])
        if api_key := self._env.get(key_env):
            section["api_key"] = api_key
        if endpoint := self._env.get(url_env):
            section["endpoint_url"] = endpoint
        if model_env and (model_val := self._env.get(model_env)):
            section["model"] = model_val
        pipelines_cfg[section_name] = section

    def _resolve_paths(self, app_cfg: dict[str, Any]) -> None:
        storage_section = dict(app_cfg["storage"])
        storage_section["root_dir"] = self._resolve_path(str(storage_section["root_dir"]))
        app_cfg["storage"] = storage_section

        paths_section = {
            key: self._resolve_path(str(val)) for key, val in dict(app_cfg["paths"]).items()
        }
        app_cfg["paths"] = paths_section

    def _resolve_path(self, raw_path: str) -> Path:
        candidate = Path(raw_path)
        return candidate if candidate.is_absolute() else (self._root / candidate).resolve()

    @staticmethod
    def _read_toml(path: Path) -> dict[str, Any]:
        with path.open("rb") as handle:
            return dict(tomllib.load(handle))

    @staticmethod
    def _read_text(path: Path) -> str:
        return path.read_text(encoding="utf-8").strip()

    @staticmethod
    def _compute_config_digest(*sections: Mapping[str, Any]) -> str:
        redacted_payload = json.dumps(sections, default=str, sort_keys=True)
        return hashlib.sha256(redacted_payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _compute_prompts_digest(prompts: Mapping[str, str], responses: Mapping[str, Any]) -> str:
        payload = json.dumps({"prompts": prompts, "responses": responses}, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
