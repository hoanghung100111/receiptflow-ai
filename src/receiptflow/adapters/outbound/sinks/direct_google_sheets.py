"""Direct Google Sheets API v4 idempotent upsert adapter eliminating mandatory n8n hop."""

from typing import Any

import httpx

from receiptflow.domain.entities import OutboxEvent
from receiptflow.domain.enums import OutboxEventType
from receiptflow.domain.exceptions import ExternalDependencyError
from receiptflow.ports.automation import SinkDispatchResult


class DirectGoogleSheetsSyncAdapter:
    """Upserts approved ExpenseCase rows directly into Google Sheets keyed by expense_case_id."""

    def __init__(
        self,
        *,
        spreadsheet_id: str,
        sheet_name: str = "Expenses",
        access_token: str | None = None,
        api_base_url: str = "https://sheets.googleapis.com/v4/spreadsheets",
        timeout_seconds: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._spreadsheet_id = spreadsheet_id
        self._sheet_name = sheet_name
        self._access_token = access_token
        self._base_url = api_base_url.rstrip("/")
        self._client = http_client or httpx.AsyncClient(http2=True, timeout=timeout_seconds)

    async def dispatch_event_async(self, event: OutboxEvent) -> SinkDispatchResult:
        """Idempotently lookup expense_case_id column updating existing row or appending once."""
        if event.event_type != OutboxEventType.CASE_APPROVED_FOR_SYNC:
            return SinkDispatchResult(
                target_system="NOTIFICATION_LOG",
                external_row_ref=None,
                execution_id=f"local-notify-{event.outbox_event_id[:8]}",
                is_direct_final_sync=False,
            )

        if not self._access_token:
            raise ExternalDependencyError(
                "GOOGLE_SHEETS_ACCESS_TOKEN is not configured", retryable=False
            )

        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        row_values = self._build_sheet_row(event.payload)
        case_id = str(event.payload.get("expense_case_id") or event.expense_case_id)

        existing_row_idx = await self._find_case_row_index(case_id, headers)
        if existing_row_idx is not None:
            target_range = f"{self._sheet_name}!A{existing_row_idx}:L{existing_row_idx}"
            url = f"{self._base_url}/{self._spreadsheet_id}/values/{target_range}"
            resp = await self._request(
                "PUT",
                url,
                headers=headers,
                params={"valueInputOption": "USER_ENTERED"},
                json={"values": [row_values]},
            )
            updated_range = str(resp.get("updatedRange") or target_range)
            return SinkDispatchResult(
                target_system="GOOGLE_SHEETS",
                external_row_ref=updated_range,
                execution_id=f"sheets-put-{event.outbox_event_id[:8]}",
                is_direct_final_sync=True,
            )

        append_range = f"{self._sheet_name}!A:L"
        url = f"{self._base_url}/{self._spreadsheet_id}/values/{append_range}:append"
        resp = await self._request(
            "POST",
            url,
            headers=headers,
            params={"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"},
            json={"values": [row_values]},
        )
        updates = dict(resp.get("updates") or {})
        updated_range = str(updates.get("updatedRange") or append_range)
        return SinkDispatchResult(
            target_system="GOOGLE_SHEETS",
            external_row_ref=updated_range,
            execution_id=f"sheets-append-{event.outbox_event_id[:8]}",
            is_direct_final_sync=True,
        )

    async def _find_case_row_index(self, case_id: str, headers: dict[str, str]) -> int | None:
        url = f"{self._base_url}/{self._spreadsheet_id}/values/{self._sheet_name}!A:A"
        data = await self._request("GET", url, headers=headers)
        rows = data.get("values") or []
        for idx, row in enumerate(rows, start=1):
            if row and str(row[0]).strip() == case_id:
                return idx
        return None

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self._client.request(
                method, url, headers=headers, params=params, json=json
            )
        except httpx.HTTPError as exc:
            raise ExternalDependencyError(f"Google Sheets network failure: {exc}") from exc

        if not response.is_success:
            raise ExternalDependencyError(
                f"Google Sheets API returned HTTP {response.status_code}",
                retryable=response.status_code >= 500 or response.status_code == 429,
            )
        try:
            return dict(response.json())
        except ValueError:
            return {}

    @staticmethod
    def _build_sheet_row(payload: dict[str, Any]) -> list[str]:
        return [
            str(payload.get("expense_case_id") or ""),
            str(payload.get("case_code") or ""),
            str(payload.get("version_number") or "1"),
            str(payload.get("submitter_user_id") or ""),
            str(payload.get("purpose") or ""),
            str(payload.get("seller") or ""),
            str(payload.get("seller_tax_id") or ""),
            str(payload.get("timestamp") or ""),
            str(payload.get("total_cost") or ""),
            str(payload.get("currency") or "VND"),
            str(payload.get("base_total_cost_vnd") or payload.get("total_cost") or ""),
            str(payload.get("decided_at") or ""),
        ]
