"""Login email + password lewat Supabase Authentication.

Akun dibuat di Supabase: Authentication > Users > Add user.
Password tidak disimpan di aplikasi maupun di tabel project.
"""
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flask import (
    Blueprint, current_app, jsonify, redirect, render_template, request,
    session, url_for,
)

from endpoint.model import SUPABASE_KEY, SUPABASE_URL

auth = Blueprint("auth", __name__)

# Halaman yang boleh dibuka tanpa login
PUBLIC_ENDPOINTS = {"auth.login", "auth.logout", "static"}


class LoginDitolak(Exception):
    """Supabase menolak login dengan alasan yang perlu diketahui pengguna."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def verify_credentials(email: str, password: str):
    """Mengembalikan data user Supabase jika cocok, None jika salah.

    Endpoint Auth dipanggil langsung agar sesi milik client database
    (get_supabase) tidak berubah menjadi sesi user yang login.
    """
    if not SUPABASE_KEY:
        raise RuntimeError("Supabase belum dikonfigurasi (cek SUPABASE_KEY di .env).")
    api_request = Request(
        f"{SUPABASE_URL.rstrip('/')}/auth/v1/token?grant_type=password",
        data=json.dumps({"email": email, "password": password}).encode("utf-8"),
        headers={
            "apikey": SUPABASE_KEY,
            "Content-Type": "application/json",
            "User-Agent": "mushroom-grading-server",
        },
        method="POST",
    )
    try:
        with urlopen(api_request, timeout=10) as response:
            return json.load(response)["user"]
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        if error.code == 429:
            raise LoginDitolak("Terlalu banyak percobaan. Tunggu sebentar.", 429)
        if error.code == 400:
            if "email_not_confirmed" in detail or "Email not confirmed" in detail:
                raise LoginDitolak("Email belum dikonfirmasi di Supabase.", 403)
            if "email_provider_disabled" in detail:
                raise LoginDitolak("Login email dinonaktifkan di Supabase.", 403)
            return None
        raise RuntimeError(f"Supabase Auth HTTP {error.code}: {detail[:200]}")


@auth.before_app_request
def require_login():
    """Semua halaman dan API wajib login."""
    if request.endpoint in PUBLIC_ENDPOINTS or session.get("user"):
        return None
    if request.path.startswith("/api/"):
        message = "Silakan login terlebih dahulu."
        return jsonify({"success": False, "message": message, "error": message}), 401
    return redirect(url_for("auth.login"))


@auth.after_app_request
def no_cache_private_pages(response):
    """Cegah halaman tampil lagi lewat tombol Back setelah logout."""
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def _fail(message: str, status: int):
    return jsonify({"success": False, "message": message}), status


@auth.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if session.get("user"):
            return redirect(url_for("dashboard"))
        return render_template("login.html")

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _fail("Permintaan login tidak valid.", 400)
    email = str(data.get("email") or "").strip()
    password = str(data.get("password") or "")
    if not email or not password:
        return _fail("Email dan password wajib diisi.", 400)

    try:
        user = verify_credentials(email, password)
    except LoginDitolak as e:
        return _fail(str(e), e.status)
    except Exception as e:
        current_app.logger.error(f"Login gagal diproses: {e}")
        return _fail("Tidak dapat terhubung ke Supabase. Coba lagi.", 503)

    if not user:
        return _fail("Email atau password salah.", 401)

    user_email = user.get("email") or email
    name = user_email.split("@")[0]
    session.clear()
    session["user"] = {"id": str(user["id"]), "email": user_email, "username": name}
    session.permanent = data.get("remember") is True
    return jsonify({
        "success": True,
        "message": f"Selamat datang, {name}!",
        "redirect": url_for("dashboard"),
    })


@auth.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"success": True, "redirect": url_for("auth.login")})
