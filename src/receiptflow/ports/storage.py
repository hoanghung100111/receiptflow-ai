"""Storage plus dataset manifest loading port protocols."""

from pathlib import Path
from typing import Protocol

from receiptflow.domain.value_objects import ManifestRecord, StoredReceiptImage


class ReceiptStoragePort(Protocol):
    """Validates, normalizes, persists uploaded receipt image files."""

    def store_receipt(
        self,
        raw_bytes: bytes,
        declared_mime_type: str,
        *,
        case_code: str,
        version_number: int,
    ) -> StoredReceiptImage:
        """Validate magic bytes, normalize geometry, persist image returning metadata."""

    def read_receipt_bytes(self, storage_key: str) -> tuple[bytes, str]:
        """Load persisted receipt bytes paired with MIME type."""


class DatasetManifestPort(Protocol):
    """Loads benchmark dataset manifests plus corresponding receipt images."""

    def load_manifest(self) -> tuple[tuple[ManifestRecord, ...], str]:
        """Parse manifest records returning tuple paired with SHA-256 file digest."""

    def read_sample_image(self, record: ManifestRecord) -> tuple[bytes, str]:
        """Read sample image bytes from dataset root or generate deterministic fixture."""

    @property
    def dataset_root(self) -> Path:
        """Return base directory containing sample images."""
