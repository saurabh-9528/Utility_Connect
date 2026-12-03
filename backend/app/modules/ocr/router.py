"""Protected media streaming router (`/api/v1/media/{file_id}`)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.core.config import Settings, get_settings
from app.modules.auth.dependencies import require_roles
from app.modules.auth.models import UserRole
from app.modules.ocr.storage import get_storage_backend

router = APIRouter(prefix="/media", tags=["Media"])


@router.get(
    "/{file_id}",
    dependencies=[Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))],
)
async def get_media_file(
    file_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Stream a quarantined media image to authenticated Admin/Staff users."""
    storage = get_storage_backend(settings)
    content, content_type = storage.read_image(file_id)
    return Response(
        content=content,
        media_type=content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
