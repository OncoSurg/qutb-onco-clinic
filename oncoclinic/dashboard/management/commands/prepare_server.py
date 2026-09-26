"""Write/refresh .env for serving the clinic on the local network (run by run_clinic.bat).

- keeps an existing DJANGO_SECRET_KEY (a new one would sign everybody out)
- DJANGO_DEBUG=0
- DJANGO_ALLOWED_HOSTS = localhost + this computer's name and current LAN addresses
  (+ anything in EXTRA_ALLOWED_HOSTS), refreshed on every start because the IP can change
"""
import socket

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.utils import get_random_secret_key

PORT = 8000


def lan_addresses():
    addresses = set()
    try:
        # No packet is sent: this only asks the OS which interface would route outward
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            addresses.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        addresses.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return sorted(a for a in addresses if not a.startswith("127.") and not a.startswith("169.254."))


def read_env(path):
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


class Command(BaseCommand):
    help = "Create or refresh .env for serving the clinic system on the local network."

    def handle(self, *args, **options):
        path = settings.BASE_DIR / ".env"
        env = read_env(path)
        created = not env.get("DJANGO_SECRET_KEY")
        if created:
            env["DJANGO_SECRET_KEY"] = get_random_secret_key()
        env["DJANGO_DEBUG"] = "0"

        name = socket.gethostname()
        ips = lan_addresses()
        extra = [h for h in env.get("EXTRA_ALLOWED_HOSTS", "").split(",") if h]
        hosts = ["localhost", "127.0.0.1", name, name.lower(), *ips, *extra]
        env["DJANGO_ALLOWED_HOSTS"] = ",".join(dict.fromkeys(hosts))
        env.setdefault("EXTRA_ALLOWED_HOSTS", "")

        lines = [
            "# Qutb Onco Clinic server settings. Keep this file private: never commit or share it.",
            "# Written by `manage.py prepare_server`; ALLOWED_HOSTS is refreshed on every start.",
        ] + [f"{k}={v}" for k, v in env.items()]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        self.stdout.write(self.style.SUCCESS("Server settings ready" + (" (new secret key)" if created else "")))
        self.stdout.write("Open the clinic system from any device on the clinic network:")
        for host in [*ips, name]:
            self.stdout.write(f"   http://{host}:{PORT}")
        if not ips:
            self.stdout.write(self.style.WARNING("   No network address found: is this computer connected to the clinic Wi-Fi?"))
