from django.contrib import messages
from django.shortcuts import redirect
from django.urls import Resolver404, resolve

# The only pages open to a user who still has a temporary password
ALLOWED_URL_NAMES = {"password_change", "logout", "login"}


class ForcePasswordChangeMiddleware:
    """Users with must_change_password set can do nothing but choose their own password."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and getattr(user, "must_change_password", False):
            try:
                name = resolve(request.path_info).url_name
            except Resolver404:
                name = None
            if name not in ALLOWED_URL_NAMES:
                messages.info(request, "اختر كلمة مرور جديدة خاصة بك قبل استخدام البرنامج.")
                return redirect("password_change")
        return self.get_response(request)
