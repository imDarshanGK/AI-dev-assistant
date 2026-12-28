import logging
import time

from fastapi import APIRouter, HTTPException, UploadFile, status

from ..observability import (
    UPLOAD_FILE_SIZE_BYTES,
    UPLOAD_FILE_VALIDATION_DURATION_SECONDS,
    UPLOAD_FILE_VALIDATIONS_TOTAL,
    metrics_enabled,
    observe_upload_config_operation,
)
from ..utils.file_validator import validate_file
from ..utils.upload_config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    BLOCKED_EXTENSIONS,
    max_file_size,
)

router = APIRouter(tags=["Upload Files"])
logger = logging.getLogger(__name__)


def _record_upload_validation(
    outcome: str,
    duration_seconds: float,
    size_bytes: int | None = None,
) -> None:
    """Record Prometheus metrics and a structured log for upload validation."""
    if metrics_enabled():
        UPLOAD_FILE_VALIDATIONS_TOTAL.labels(outcome=outcome).inc()
        UPLOAD_FILE_VALIDATION_DURATION_SECONDS.labels(outcome=outcome).observe(
            duration_seconds
        )
        if size_bytes is not None:
            UPLOAD_FILE_SIZE_BYTES.observe(size_bytes)

    log = (
        logger.warning
        if outcome in {"error", "invalid_file", "oversized"}
        else logger.debug
    )
    log(
        "event=upload_file_validation outcome=%s size_bytes=%s duration_ms=%.3f",
        outcome,
        size_bytes,
        duration_seconds * 1000,
        extra={
            "status": outcome,
            "size_bytes": size_bytes,
            "duration_ms": round(duration_seconds * 1000, 3),
        },
    )


@router.get("/")
def index_upload():
    with observe_upload_config_operation("config_read", logger):
        return {
            "max_file_size_MB": f"{ max_file_size / (1024 * 1024):.2f} MB",
            "blocked_extensions": BLOCKED_EXTENSIONS,
            "allowed_extensions": ALLOWED_EXTENSIONS,
            "allowed_mime_types": ALLOWED_MIME_TYPES,
        }


@router.post("/validate")
async def upload_file(file: UploadFile):
    started = time.perf_counter()
    filesize: int | None = None
    outcome = "error"
    try:
        with observe_upload_config_operation("upload_read", logger) as reject:
            if file is None:
                reject("missing_file")
                outcome = "missing_file"
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No file uploaded",
                )

            filename = file.filename
            try:
                filecontent = await file.read()
            except (OSError, RuntimeError, ValueError) as exc:
                reject("read_error")
                logger.error(
                    "upload_stream_read_failed error_type=%s",
                    type(exc).__name__,
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Failed to read uploaded file.",
                ) from exc

            if not isinstance(filecontent, (bytes, bytearray)):
                reject("invalid_payload")
                logger.error(
                    "upload_stream_invalid_payload payload_type=%s",
                    type(filecontent).__name__,
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Failed to read uploaded file.",
                )

        filesize = len(filecontent)
        logger.debug("Received upload (%d bytes)", filesize)

        with observe_upload_config_operation("size_check", logger) as reject:
            if filesize > max_file_size:
                reject("oversized")
                outcome = "oversized"
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=(
                        f"File size should not exceed {max_file_size / (1024 * 1024)} MB"
                    ),
                )

        try:
            detected_mime = validate_file(filename=filename, filecontent=filecontent)
        except ValueError as e:
            outcome = "invalid_file"
            logger.warning("upload_validation_rejected error_type=ValueError")
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(e)
            ) from e
        except HTTPException:
            raise
        except Exception as exc:
            logger.error(
                "upload_validation_failed error_type=%s",
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to validate uploaded file.",
            ) from exc

        outcome = "success"
        return {
            "success": True,
            "filename": filename,
            "content_type": detected_mime,
            "size": f"{filesize / 1024:.2f} KB",
        }
    finally:
        _record_upload_validation(
            outcome=outcome,
            duration_seconds=time.perf_counter() - started,
            size_bytes=filesize,
        )
