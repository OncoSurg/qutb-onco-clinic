"""Uploaded files (patient reports, surgery photos) are patient data: serve them only to
signed-in users whose role may see that kind of file."""
import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.utils._os import safe_join

# upload_to prefix -> capability needed (see patients/surgeries models)
FOLDER_CAPABILITY = {
    "patients": "patients.medical",
    "surgeries": "surgeries.view",
}


@login_required
def protected_media(request, path):
    root = Path(settings.MEDIA_ROOT).resolve()
    try:
        full_path = Path(safe_join(root, path)).resolve()
        relative = full_path.relative_to(root)
    except Exception:  # path escaping MEDIA_ROOT
        raise Http404
    # Check the folder of the *resolved* path: "patients/../x" must not borrow the patients permission
    capability = FOLDER_CAPABILITY.get(relative.parts[0] if relative.parts else "")
    if capability is None or not request.user.can(capability):
        raise PermissionDenied
    if not full_path.is_file():
        raise Http404
    content_type, _ = mimetypes.guess_type(full_path.name)
    response = FileResponse(open(full_path, "rb"), content_type=content_type or "application/octet-stream")
    response["Content-Disposition"] = "inline"
    response["Cache-Control"] = "private, no-store"
    return response
