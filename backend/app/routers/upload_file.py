import logging

from fastapi import APIRouter, HTTPException, UploadFile, status

from ..observability import observe_upload_config_operation
from ..utils.file_validator import validate_file
from ..utils.upload_config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    BLOCKED_EXTENSIONS,
    max_file_size,
)

router = APIRouter(tags=["Upload Files"])
logger = logging.getLogger(__name__)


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
    with observe_upload_config_operation("upload_read", logger) as reject:
        if file is None:
            reject("missing_file")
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
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=(
                    f"File size should not exceed {max_file_size / (1024 * 1024)} MB"
                ),
            )

    try:
        detected_mime = validate_file(filename=filename, filecontent=filecontent)

        return {
            "success": True,
            "filename": filename,
            "content_type": detected_mime,
            "size": f"{filesize/1024:.2f} KB",
        }

    except ValueError as e:
        logger.warning("upload_validation_rejected error_type=ValueError")
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(e),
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
