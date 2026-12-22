import logging

import magic
from fastapi import APIRouter, HTTPException, UploadFile, status

from ..utils.file_validator import validate_file
from ..utils.upload_config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    BLOCKED_EXTENSIONS,
    UPLOAD_ERROR_MESSAGES,
    max_file_size,
)

router = APIRouter(tags=["Upload Files"])


@router.get("/")
def index_upload():
    return {
        "max_file_size_MB": f"{ max_file_size / (1024 * 1024):.2f} MB",
        "blocked_extensions": BLOCKED_EXTENSIONS,
        "allowed_extensions": ALLOWED_EXTENSIONS,
        "allowed_mime_types": ALLOWED_MIME_TYPES,
    }


@router.post("/validate")
async def upload_file(file: UploadFile):

    if file is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No file uploaded"
        )
    filename = file.filename
    logger = logging.getLogger(__name__)
    filecontent = await file.read()
    logger.debug("Received upload: %s (%d bytes)", filename, len(filecontent))
    filesize = len(filecontent)

    # Validate max size
    if filesize > max_file_size:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File size should not exceed {max_file_size / (1024 * 1024)} MB",
        )

    try:
        detected_mime = validate_file(filename=filename, filecontent=filecontent)

        return {
            "success": True,
            "filename": filename,
            "content_type": detected_mime,
            "size": f"{filesize/1024:.2f} KB",
            # "content": filecontent.decode('utf-8', errors='ignore')
        }

    except magic.MagicException as exc:
        logger.error("upload_mime_detection_failed error=%s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=UPLOAD_ERROR_MESSAGES["mime_unavailable"],
        ) from exc
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(e)
        )
