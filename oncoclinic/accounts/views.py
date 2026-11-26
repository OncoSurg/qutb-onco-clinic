from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from oncoclinic_core.i18n import tr


class ChangePasswordView(PasswordChangeView):
    template_name = "registration/password_change_form.html"
    success_url = reverse_lazy("dashboard-home")

    def form_valid(self, form):
        response = super().form_valid(form)  # also keeps the user signed in
        user = form.user
        if user.must_change_password:
            user.must_change_password = False
            user.save(update_fields=["must_change_password"])
        messages.success(self.request, tr("تم تغيير كلمة المرور"))
        return response


@login_required
@require_POST
def switch_language(request):
    """«EN / ع» in the top bar: this user's screens switch between Arabic and English."""
    user = request.user
    user.language = "ar" if user.language == "en" else "en"
    user.save(update_fields=["language"])
    back = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
        back = reverse("dashboard-home")
    return redirect(back)
