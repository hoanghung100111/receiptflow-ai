"""Storage factory assembling stateless S3/R2 adapter or local receipt filesystem adapter."""

from receiptflow.adapters.outbound.storage.local_receipt_storage import (
    LocalReceiptStorageAdapter,
)
from receiptflow.adapters.outbound.storage.s3_receipt_storage import S3ReceiptStorageAdapter
from receiptflow.adapters.outbound.storage.s3_sigv4_storage import S3SigV4Presigner
from receiptflow.config.settings import AppSettings
from receiptflow.ports.storage import ReceiptStoragePort


def build_s3_presigner(settings: AppSettings) -> S3SigV4Presigner | None:
    """Instantiate SigV4 presigner when S3/R2/Garage credentials are configured."""
    s = settings.storage
    if not (s.s3_endpoint_url and s.s3_bucket and s.s3_access_key_id and s.s3_secret_access_key):
        return None
    return S3SigV4Presigner(
        endpoint_url=s.s3_endpoint_url,
        bucket=s.s3_bucket,
        access_key_id=s.s3_access_key_id,
        secret_access_key=s.s3_secret_access_key,
        region=s.s3_region,
    )


def build_storage(settings: AppSettings) -> ReceiptStoragePort:
    """Instantiate stateless S3/R2 storage when configured, else local disk storage."""
    s = settings.storage
    if s.backend == "s3" and (presigner := build_s3_presigner(settings)) is not None:
        return S3ReceiptStorageAdapter(
            presigner=presigner,
            max_image_side_px=s.max_image_side_px,
            max_image_pixels=s.max_image_pixels,
            max_pdf_pages=s.max_pdf_pages,
            jpeg_quality=s.jpeg_quality,
            max_upload_bytes=settings.server.max_upload_bytes,
            allowed_mime_types=settings.server.allowed_mime_types,
        )
    return LocalReceiptStorageAdapter(
        root_dir=s.root_dir,
        max_image_side_px=s.max_image_side_px,
        max_image_pixels=s.max_image_pixels,
        max_pdf_pages=s.max_pdf_pages,
        jpeg_quality=s.jpeg_quality,
        max_upload_bytes=settings.server.max_upload_bytes,
        allowed_mime_types=settings.server.allowed_mime_types,
    )
