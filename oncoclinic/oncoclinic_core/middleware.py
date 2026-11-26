from django.utils import translation


class UserLanguageMiddleware:
    """Each user works in their own language (User.language): Arabic by default, English if chosen.
    Activated per request, so reception can stay Arabic while the doctor works in English."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        language = getattr(user, "language", "") if user is not None and user.is_authenticated else ""
        language = language if language in ("ar", "en") else "ar"
        translation.activate(language)
        request.LANGUAGE_CODE = language
        response = self.get_response(request)
        response.headers.setdefault("Content-Language", language)
        translation.deactivate()
        return response
