"""
Flask Application for Camiguin Centric Riders Club (CCRC).
On-Demand Island Express Riders: Pahatud, Pakuha, Pasugo & Pabili.
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
import secrets
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from flask import (
    Flask,
    Response,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
)
from werkzeug.security import check_password_hash, generate_password_hash

from qr_svg import render_qr_svg
from db import (
    CAMIGUIN_KNOWN_PLACES,
    export_full_backup,
    restore_full_backup,
    reset_launch_data,
    add_booking_message,
    get_booking_messages,
    accept_booking,
    accept_booking_for_group_slot,
    attach_group_metadata,
    build_booking_group_summary,
    calculate_fare,
    calculate_haversine_km,
    calculate_road_km,
    calculate_road_km_with_source,
    create_booking,
    create_booking_group,
    get_bookings_by_group_code,
    geocode_camiguin_location,
    get_available_broadcast_bookings,
    get_booking_by_code,
    get_booking_by_id,
    get_booking_tracking_trail,
    get_connection,
    get_online_riders,
    get_rider_live_statuses,
    get_rider_active_job,
    get_rider_scheduled_jobs,
    expire_idle_online_riders,
    get_now_pht,
    get_rider_by_id,
    get_rider_by_phone,
    get_settings,
    normalize_ph_phone,
    get_uploaded_media,
    init_db,
    register_rider,
    save_uploaded_media,
    search_camiguin_places,
    update_booking_status,
    update_rider_location,
    update_rider_online_status,
    update_settings,
    CAMIGUIN_TOUR_PACKAGES,
    get_or_create_customer,
    register_customer,
    authenticate_customer,
    toggle_customer_verify,
    get_all_customers,
    get_customer_by_phone,
    get_customer_ride_history,
    get_customer_active_bookings,
    delete_rider,
    delete_customer,
    update_rider_password,
    update_customer_password,
    record_transaction,
    get_all_transactions,
    get_rider_transactions,
    estimate_eta_minutes,
    mark_booking_arrived,
    list_customer_saved_places,
    upsert_customer_saved_place,
    delete_customer_saved_place,
    save_booking_handover_photo,
    create_sos_alert,
    list_sos_alerts,
    resolve_sos_alert,
    admin_assign_booking_rider,
    get_admin_live_ops_snapshot,
    upsert_push_subscription,
    delete_push_subscription,
    list_push_subscriptions,
    get_push_subscription_counts,
    get_rider_transaction_summary,
    get_customer_transactions,
    get_financial_summary,
    get_booking_summary_counts,
    validate_promo_code,
    apply_promo_code,
    create_review,
    get_rider_reviews,
    COMPLIMENT_TAG_CATALOG,
    normalize_compliment_tags,
    get_rider_compliment_summary,
    update_rider_wallet_profile,
    calculate_nearest_rider_eta,
    is_hinterland_route,
    create_call_session,
    respond_to_call,
    get_latest_call_state,
    add_call_signal,
    get_call_session,
    create_rider_call_session,
    respond_to_rider_call,
    get_latest_rider_call_state,
    add_rider_call_signal,
    get_rider_call_session,
)
from push_service import get_or_create_vapid_config, dispatch_web_push_async


_RATE_BUCKETS: dict[tuple[str, str], deque] = {}
_WEAK_ADMIN_PASSWORDS = ("admin1234", "admin")


def _bootstrap_security(app: Flask, conn) -> None:
    """Persisted random session key + make sure the admin password is never a known default."""
    if not app.secret_key:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
            ("_session_secret", secrets.token_hex(32)),
        )
        conn.commit()
        row = conn.execute("SELECT value FROM settings WHERE key = ?", ("_session_secret",)).fetchone()
        app.secret_key = row["value"]

    if app.config.get("TESTING"):
        return

    settings = get_settings(conn)
    current_hash = settings.get("admin_password_hash") or ""
    env_pwd = (os.environ.get("ADMIN_PASSWORD") or "").strip()

    def _matches(pwd: str) -> bool:
        try:
            return bool(current_hash) and check_password_hash(current_hash, pwd)
        except Exception:
            return False

    if env_pwd:
        if not _matches(env_pwd):
            update_settings(conn, {"admin_password_hash": generate_password_hash(env_pwd)})
            conn.commit()
    elif (not current_hash) or any(_matches(w) for w in _WEAK_ADMIN_PASSWORDS):
        new_pwd = secrets.token_urlsafe(12)
        update_settings(conn, {"admin_password_hash": generate_password_hash(new_pwd)})
        conn.commit()
        print("=" * 60)
        print("[CCRC SECURITY] Default admin password was replaced.")
        print(f"[CCRC SECURITY] NEW ADMIN PASSWORD: {new_pwd}")
        print("[CCRC SECURITY] Set ADMIN_PASSWORD in your environment to choose your own.")
        print("=" * 60)


def _compute_app_build_id(root_dir: str) -> str:
    """Compute a deterministic short build ID across app, templates, and static assets."""
    digest = hashlib.sha256()
    render_commit = (os.environ.get("RENDER_GIT_COMMIT") or "").strip()
    if render_commit:
        digest.update(render_commit.encode("utf-8", "ignore"))
    scan_dirs = [
        os.path.join(root_dir, "templates"),
        os.path.join(root_dir, "static", "css"),
        os.path.join(root_dir, "static", "js"),
    ]
    files_to_hash: list[str] = []
    for single in ("app.py", "db.py"):
        fp = os.path.join(root_dir, single)
        if os.path.isfile(fp):
            files_to_hash.append(fp)
    for d in scan_dirs:
        if os.path.isdir(d):
            for dirpath, _, filenames in os.walk(d):
                for fn in sorted(filenames):
                    files_to_hash.append(os.path.join(dirpath, fn))
    for fp in sorted(set(files_to_hash)):
        rel = os.path.relpath(fp, root_dir).replace("\\", "/")
        digest.update(rel.encode("utf-8", "ignore"))
        try:
            with open(fp, "rb") as fh:
                digest.update(fh.read())
        except OSError:
            pass
    return digest.hexdigest()[:12]


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app_build_id = _compute_app_build_id(app.root_path)
    app.secret_key = os.environ.get("SECRET_KEY") or None
    app.config.update(
        APP_BUILD_ID=app_build_id,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")) or os.environ.get("SESSION_COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        MAX_CONTENT_LENGTH=32 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    db_path = "riders_club.db"
    if test_config and "DB_PATH" in test_config:
        db_path = test_config["DB_PATH"]

    def get_db():
        if "db" not in g:
            g.db = get_connection(db_path)
        return g.db

    @app.teardown_appcontext
    def close_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        conn = get_db()
        init_db(conn)
        _bootstrap_security(app, conn)

    @app.after_request
    def set_security_headers(response: Response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(self), camera=(self), microphone=(self)"
        if request.is_secure or request.headers.get("X-Forwarded-Proto", "") == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        elif request.path.startswith(("/static/js/", "/static/css/")):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response

    @app.before_request
    def make_session_permanent():
        if request.path not in ("/api/health", "/health", "/healthz"):
            session.permanent = True

    @app.before_request
    def csrf_origin_check():
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not app.config.get("TESTING"):
            fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if fetch_site == "cross-site":
                return jsonify({"error": "Cross-site request blocked."}), 403
            src = (request.headers.get("Origin") or request.headers.get("Referer") or "").strip()
            if src:
                if src.lower() == "null":
                    return jsonify({"error": "Cross-site request blocked."}), 403
                host = urlparse(src).netloc.lower()
                if host and host != request.host.lower():
                    return jsonify({"error": "Cross-site request blocked."}), 403
        return None

    def _client_ip() -> str:
        xff = request.headers.get("X-Forwarded-For", "")
        return (xff.split(",")[0].strip() if xff else request.remote_addr) or "unknown"

    def _throttle(bucket: str, key: str, limit: int, window_sec: int):
        if app.config.get("TESTING") and not app.config.get("RATE_LIMIT_IN_TESTS"):
            return None
        now = time.time()
        dq = _RATE_BUCKETS.setdefault((bucket, key), deque())
        while dq and now - dq[0] > window_sec:
            dq.popleft()
        if len(dq) >= limit:
            return jsonify({"error": "Too many attempts. Please wait a few minutes and try again."}), 429
        dq.append(now)
        if len(_RATE_BUCKETS) > 20000:
            for k in list(_RATE_BUCKETS)[:5000]:
                _RATE_BUCKETS.pop(k, None)
        return None

    def _admin_ok() -> bool:
        return bool(session.get("is_admin")) and (time.time() - float(session.get("admin_ts") or 0)) < 12 * 3600

    def _rider_id_from_session():
        rid = session.get("rider_id")
        if rid:
            try:
                return int(rid)
            except (TypeError, ValueError):
                pass
        return None

    def _notify_push(
        conn,
        *,
        title: str,
        body: str,
        url: str = "/",
        tag: str = "ccrc-push",
        role: str | None = None,
        rider_id: int | None = None,
        customer_phone: str | None = None,
        booking_code: str | None = None,
        online_riders_only: bool = False,
    ) -> int:
        """Queues non-blocking Web Push notifications for matching subscribed devices."""
        if app.config.get("TESTING"):
            return 0
        try:
            subs = list_push_subscriptions(
                conn,
                role=role,
                rider_id=rider_id,
                customer_phone=customer_phone,
                booking_code=booking_code,
                online_riders_only=online_riders_only,
            )
            if not subs:
                return 0
            vapid_cfg = get_or_create_vapid_config(conn)
            dispatch_web_push_async(
                app.config.get("DB_PATH"),
                subs,
                vapid_cfg,
                title=title,
                body=body,
                url=url,
                tag=tag,
            )
            return len(subs)
        except Exception:
            return 0

    def _is_booking_customer(booking: dict) -> bool:
        if not booking:
            return False
        phone = (session.get("customer_phone") or "").strip()
        if phone and normalize_ph_phone(phone) == normalize_ph_phone(booking.get("customer_phone") or ""):
            return True
        cust_id = session.get("customer_id")
        if cust_id:
            try:
                c_row = get_db().execute("SELECT phone FROM customers WHERE id = ?", (int(cust_id),)).fetchone()
                if c_row and normalize_ph_phone(c_row["phone"] or "") == normalize_ph_phone(booking.get("customer_phone") or ""):
                    return True
            except Exception:
                pass
        known_codes = {
            c.strip().upper()
            for c in (
                session.get("active_booking_code"),
                session.get("last_completed_code"),
            )
            if c and str(c).strip()
        }
        b_code = (booking.get("booking_code") or "").strip().upper()
        b_grp = (booking.get("group_code") or "").strip().upper()
        if b_code and b_code in known_codes:
            return True
        if b_grp and b_grp in known_codes:
            return True
        if known_codes:
            conn = get_db()
            for code in known_codes:
                ref = conn.execute(
                    "SELECT group_code, customer_phone, created_at FROM bookings WHERE UPPER(booking_code) = ? OR UPPER(group_code) = ? LIMIT 1",
                    (code, code),
                ).fetchone()
                if not ref:
                    continue
                ref_grp = (ref["group_code"] or "").strip().upper()
                if b_grp and ref_grp and b_grp == ref_grp:
                    return True
                if (
                    ref["customer_phone"]
                    and booking.get("customer_phone")
                    and ref["created_at"]
                    and booking.get("created_at")
                    and normalize_ph_phone(ref["customer_phone"]) == normalize_ph_phone(booking["customer_phone"])
                    and ref["created_at"] == booking["created_at"]
                ):
                    return True
        return False

    def _is_booking_participant(booking: dict) -> bool:
        if not booking:
            return False
        if _admin_ok():
            return True
        rid = _rider_id_from_session()
        if rid and booking.get("rider_id") == rid:
            return True
        return _is_booking_customer(booking)

    def _decode_image(data_url: str, max_bytes: int = 8 * 1024 * 1024):
        if not data_url or "," not in data_url:
            raise ValueError("Invalid image data.")
        b64str = data_url.split(",", 1)[1]
        if len(b64str) > int(max_bytes * 1.4):
            raise ValueError("Image file too large.")
        raw = base64.b64decode(b64str, validate=False)
        if len(raw) > max_bytes:
            raise ValueError("Image file too large.")
        if raw[:3] == b"\xff\xd8\xff":
            return raw, "image/jpeg", "jpg"
        if raw[:8] == b"\x89PNG\r\n\x1a\n":
            return raw, "image/png", "png"
        if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            return raw, "image/webp", "webp"
        raise ValueError("Only JPG, PNG or WebP images are allowed.")

    def _build_advisory_payload(settings: dict[str, str]) -> dict[str, Any]:
        cat = (settings.get("advisory_category") or "info").strip().lower()
        if cat not in ("info", "ferry", "weather", "night_fare", "promo", "urgent"):
            cat = "info"
        meta_map = {
            "info": ("📢", "Club Advisory"),
            "ferry": ("⛴️", "Ferry & Port Schedule"),
            "weather": ("🌧️", "Weather & Road Alert"),
            "night_fare": ("🌙", "Night-Fare Notice"),
            "promo": ("🎉", "Club Promo / Update"),
            "urgent": ("🚨", "Urgent Club Notice"),
        }
        default_icon, default_label = meta_map[cat]
        msg = (settings.get("advisory_message") or "").strip()
        title = (settings.get("advisory_title") or "Camiguin Centric Advisory").strip()
        expires_at = (settings.get("advisory_expires_at") or "").strip()
        is_expired = False
        if expires_at:
            try:
                exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                if exp_dt.tzinfo is not None:
                    exp_dt = exp_dt.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)
                if get_now_pht() > exp_dt:
                    is_expired = True
            except Exception:
                pass
        enabled_flag = str(settings.get("advisory_enabled", "1")).lower() not in ("0", "false", "no")
        show_cust = enabled_flag and not is_expired and bool(msg) and str(settings.get("advisory_show_customers", "0")).lower() in ("1", "true", "yes")
        show_rid = enabled_flag and not is_expired and bool(msg) and str(settings.get("advisory_show_riders", "0")).lower() in ("1", "true", "yes")
        return {
            "enabled": enabled_flag,
            "is_expired": is_expired,
            "category": cat,
            "category_icon": settings.get("advisory_icon") or default_icon,
            "category_label": settings.get("advisory_label") or default_label,
            "revision": int(settings.get("advisory_revision", 1) or 1),
            "show_customers": show_cust,
            "show_riders": show_rid,
            "raw_show_customers": str(settings.get("advisory_show_customers", "0")).lower() in ("1", "true", "yes"),
            "raw_show_riders": str(settings.get("advisory_show_riders", "0")).lower() in ("1", "true", "yes"),
            "message": msg,
            "title": title,
            "expires_at": expires_at,
            "updated_label": settings.get("advisory_updated_label", ""),
        }

    def _build_maintenance_payload(settings: dict[str, str]) -> dict[str, Any]:
        enabled = str(settings.get("maintenance_enabled", "0")).strip().lower() in ("1", "true", "yes", "on")
        title = (settings.get("maintenance_title") or "Scheduled System Maintenance").strip()
        default_msg = (
            "We are upgrading Camiguin Centric Riders Club for a faster, smoother experience. "
            "New bookings are temporarily paused — ongoing trips continue safely, and we'll be back shortly!"
        )
        message = (settings.get("maintenance_message") or default_msg).strip()
        eta = (settings.get("maintenance_eta") or "").strip()
        contact = (settings.get("maintenance_contact") or settings.get("hotline") or "0956 459 6949").strip()
        return {
            "enabled": enabled,
            "title": title,
            "message": message,
            "eta": eta,
            "contact": contact,
            "updated_label": (settings.get("maintenance_updated_label") or "").strip(),
        }

    def _get_csrf_token() -> str:
        tok = session.get("_csrf_token")
        if not tok:
            tok = secrets.token_urlsafe(24)
            session["_csrf_token"] = tok
        return tok

    @app.context_processor
    def inject_club_context():
        conn = get_db()
        settings = get_settings(conn)
        advisory_data = _build_advisory_payload(settings)
        maintenance_data = _build_maintenance_payload(settings)
        return {
            "app_version": app_build_id,
            "csrf_token": _get_csrf_token(),
            "club": {
                "name": settings.get("club_name", "Camiguin Centric Riders Club"),
                "tagline": settings.get("tagline", "Express Ride-Hailing, Courier, & Errand Services in Camiguin Island"),
                "hotline": settings.get("hotline", "0917 555 0199"),
                "base_fare": settings.get("base_fare", "40"),
                "base_km": settings.get("base_km", "2"),
                "per_km_rate": settings.get("per_km_rate", "18"),
                "min_fare": settings.get("min_fare", "40"),
                "pabili_service_fee": settings.get("pabili_service_fee", "20"),
                "pasugo_service_fee": settings.get("pasugo_service_fee", "20"),
                "surprise_service_fee": settings.get("surprise_service_fee", "50"),
                "queuing_fee": settings.get("queuing_fee", "30"),
                "extra_store_fee": settings.get("extra_store_fee", "20"),
                "bulky_order_fee": settings.get("bulky_order_fee", "20"),
                "hinterland_fee": settings.get("hinterland_fee", "30"),
                "tour_guide_day_rate": settings.get("tour_guide_day_rate", "1500"),
            },
            "club_advisory": advisory_data,
            "maintenance_mode": maintenance_data,
            "active_group_summary": None,
            "db_backend": getattr(conn, "backend", "sqlite"),
            "year": datetime.now().year,
        }

    @app.template_filter("service_label")
    def _service_label_filter(val: Any) -> str:
        raw = str(val or "").strip()
        low = raw.lower()
        if low in ("tour_guide", "tour"):
            return "1-Day Tour Guide"
        if low in ("surprise", "surprise_delivery"):
            return "Surprise Delivery"
        return raw

    def _build_tariff_context(settings: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        def _f(key: str, default: float) -> float:
            val = settings.get(key)
            if val is None or str(val).strip() == "":
                return default
            try:
                return float(val)
            except (TypeError, ValueError):
                return default

        def _fmt_num(val: float) -> str:
            return str(int(val)) if val == int(val) else f"{val:g}"

        base_fare = _f("base_fare", 40.0)
        base_km = _f("base_km", 2.0)
        per_km_rate = _f("per_km_rate", 18.0)
        min_fare = _f("min_fare", 40.0)
        pabili_fee = _f("pabili_service_fee", 20.0)
        pasugo_fee = _f("pasugo_service_fee", pabili_fee)
        surprise_fee = _f("surprise_service_fee", 50.0)
        queuing_fee = _f("queuing_fee", 30.0)
        extra_store_fee = _f("extra_store_fee", 20.0)
        bulky_fee = _f("bulky_order_fee", 20.0)
        hinterland_fee = _f("hinterland_fee", 30.0)
        tour_guide_day_rate = _f("tour_guide_day_rate", 1500.0)

        tariff = {
            "base_fare": int(round(base_fare)),
            "base_km": base_km,
            "base_km_label": _fmt_num(base_km),
            "per_km_rate": int(round(per_km_rate)) if per_km_rate == int(per_km_rate) else round(per_km_rate, 2),
            "min_fare": int(round(min_fare)),
            "pabili_fee": int(round(pabili_fee)),
            "pasugo_fee": int(round(pasugo_fee)),
            "surprise_fee": int(round(surprise_fee)),
            "queuing_fee": int(round(queuing_fee)),
            "extra_store_fee": int(round(extra_store_fee)),
            "bulky_fee": int(round(bulky_fee)),
            "hinterland_fee": int(round(hinterland_fee)),
            "tour_guide_day_rate": int(round(tour_guide_day_rate)),
        }
        matrix_rows = []
        for km in range(1, 31):
            fare_val, _, _ = calculate_fare(float(km), "pahatud", settings)
            matrix_rows.append({
                "km": km,
                "label": "1 KM" if km == 1 else f"{km} KMS",
                "fare": int(round(fare_val)),
            })
        return tariff, matrix_rows

    def _build_tour_packages(settings: dict[str, Any]) -> list[dict[str, Any]]:
        raw = settings.get("tour_guide_day_rate")
        try:
            day_rate = int(round(float(raw))) if (raw is not None and str(raw).strip() != "") else 1500
        except (TypeError, ValueError):
            day_rate = 1500
        out = []
        for pkg in CAMIGUIN_TOUR_PACKAGES:
            item = dict(pkg)
            item["rate"] = day_rate
            item["base_fare"] = day_rate
            item["highlights"] = list(pkg.get("highlights") or pkg.get("itinerary") or [])
            item["itinerary"] = list(pkg.get("itinerary") or pkg.get("highlights") or [])
            out.append(item)
        return out

    @app.get("/manifest.webmanifest")
    def manifest():
        conn = get_db()
        settings = get_settings(conn)
        club_name = settings.get("club_name", "Camiguin Centric Riders Club")
        payload = {
            "id": "/",
            "name": club_name,
            "short_name": "Centric Riders",
            "description": "On-Demand Island Rider & Express Delivery Booking — Passenger Ride-Hailing, Parcel Courier, & Buy-For-Me in Camiguin.",
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": "#ffffff",
            "theme_color": "#f97316",
            "orientation": "any",
            "prefer_related_applications": False,
            "categories": ["travel", "transportation"],
            "icons": [
                {
                    "src": "/static/icons/icon-192.png",
                    "sizes": "192x192",
                    "type": "image/png",
                    "purpose": "any",
                },
                {
                    "src": "/static/icons/icon-maskable-192.png",
                    "sizes": "192x192",
                    "type": "image/png",
                    "purpose": "maskable",
                },
                {
                    "src": "/static/icons/icon-512.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "any",
                },
                {
                    "src": "/static/icons/icon-maskable-512.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "maskable",
                },
            ],
        }
        response = jsonify(payload)
        response.mimetype = "application/manifest+json"
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response

    @app.get("/sw.js")
    def service_worker():
        sw_root_path = os.path.join(app.static_folder or "static", "sw.js")
        if os.path.isfile(sw_root_path):
            sw_file = sw_root_path
        else:
            sw_file = os.path.join(app.static_folder or "static", "js", "sw.js")
        with open(sw_file, "r", encoding="utf-8") as fh:
            sw_body = fh.read()
        sw_body = sw_body.replace(
            'const CACHE_NAME = "ccrc-pwa-v28";',
            f'const CACHE_NAME = "ccrc-pwa-v28-{app_build_id}";',
            1,
        )
        response = Response(sw_body, mimetype="application/javascript")
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Service-Worker-Allowed"] = "/"
        return response

    @app.get("/offline")
    def offline_page():
        return render_template("offline.html")

    @app.get("/api/health")
    @app.get("/health")
    @app.get("/healthz")
    def health():
        raw_url = (os.environ.get("DATABASE_URL") or "").strip()
        is_pg = (not app.config.get("TESTING")) and raw_url.startswith(("postgres://", "postgresql://"))
        backend = "postgresql" if is_pg else "sqlite"
        if (request.args.get("db") or "").strip().lower() in ("1", "true", "yes"):
            conn = get_db()
            conn.execute("SELECT 1").fetchone()
            backend = getattr(conn, "backend", backend)
        resp = jsonify({
            "status": "ok",
            "backend": backend,
            "version": app_build_id,
            "date": get_now_pht().date().isoformat(),
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/media/<path:filename>")
    def serve_uploaded_media(filename: str):
        conn = get_db()
        res = get_uploaded_media(conn, filename)
        if not res:
            return "File not found", 404
        data, mimetype = res
        if mimetype not in ("image/jpeg", "image/png", "image/webp"):
            mimetype = "application/octet-stream"
        resp = Response(data, mimetype=mimetype)
        resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        resp.headers["Content-Disposition"] = "inline"
        return resp

    @app.get("/")
    @app.get("/customer")
    @app.get("/bookings")
    def index():
        if session.get("rider_id"):
            return redirect("/rider")
        conn = get_db()
        online_riders = get_online_riders(conn)
        settings = get_settings(conn)
        tariff, fare_matrix_rows = _build_tariff_context(settings)

        active_booking = None
        active_group_summary = None
        active_tracking_url = None
        active_trips: list[dict[str, Any]] = []
        sess_phone = (session.get("customer_phone") or "").strip()
        code = (session.get("active_booking_code") or "").strip()
        if code:
            b = get_booking_by_code(conn, code)
            grp_list: list[dict[str, Any]] = []
            if not b:
                grp_list = get_bookings_by_group_code(conn, code)
                if grp_list:
                    active_slots = [gb for gb in grp_list if gb.get("status") in ("broadcast", "accepted", "in_progress")]
                    b = attach_group_metadata(conn, active_slots[0] if active_slots else grp_list[0])
            elif b.get("group_code"):
                b = attach_group_metadata(conn, b)
                grp_list = get_bookings_by_group_code(conn, b["group_code"])

            if grp_list and len(grp_list) > 1:
                grp_sum = build_booking_group_summary(grp_list)
                if grp_sum and int(grp_sum.get("active_count") or 0) > 0:
                    active_booking = b
                    active_group_summary = grp_sum
                    active_tracking_url = f"/track/{b['group_code']}"
                else:
                    session.pop("active_booking_code", None)
            elif b and b.get("status") in ("broadcast", "accepted", "in_progress"):
                active_booking = b
                active_tracking_url = f"/track/{b['booking_code']}"
            else:
                session.pop("active_booking_code", None)

        if sess_phone:
            active_trips = get_customer_active_bookings(conn, phone=sess_phone, limit=20)

        return render_template(
            "index.html",
            online_riders_count=len(online_riders),
            settings=settings,
            tariff=tariff,
            fare_matrix_rows=fare_matrix_rows,
            active_nav="book",
            active_booking=active_booking,
            active_group_summary=active_group_summary,
            active_tracking_url=active_tracking_url,
            active_trips=active_trips,
        )

    @app.get("/api/road-route")
    def api_road_route():
        try:
            p_lat = float(request.args.get("p_lat") or 0.0)
            p_lng = float(request.args.get("p_lng") or 0.0)
            d_lat = float(request.args.get("d_lat") or 0.0)
            d_lng = float(request.args.get("d_lng") or 0.0)
        except (ValueError, TypeError):
            return jsonify({"error": "Invalid coordinates"}), 400

        if not (p_lat and p_lng and d_lat and d_lng):
            return jsonify({"error": "Missing pickup or dropoff coordinates"}), 400

        road_km, coords, route_source = calculate_road_km_with_source(p_lat, p_lng, d_lat, d_lng)
        return jsonify({
            "code": "Ok",
            "road_km": road_km,
            "distance_km": road_km,
            "route_coords": coords,
            "route_source": route_source,
            "is_exact_road": route_source != "fallback",
        })

    @app.post("/api/fare-estimate")
    def estimate_fare():
        conn = get_db()
        settings = get_settings(conn)
        data = request.get_json(silent=True) or {}
        p_lat = float(data.get("pickup_lat") or 0.0)
        p_lng = float(data.get("pickup_lng") or 0.0)
        d_lat = float(data.get("dropoff_lat") or 0.0)
        d_lng = float(data.get("dropoff_lng") or 0.0)
        p_addr = (data.get("pickup_address") or "").strip()
        d_addr = (data.get("dropoff_address") or "").strip()
        service = (data.get("service_type") or "pahatud").lower().strip()
        if service == "tour":
            service = "tour_guide"
        elif service == "surprise_delivery":
            service = "surprise"

        if service == "tour_guide":
            if (not p_lat or not p_lng) and p_addr:
                geo_p = geocode_camiguin_location(p_addr)
                if geo_p:
                    p_lat, p_lng = geo_p["lat"], geo_p["lng"]
            fare, estimated_km, breakdown = calculate_fare(
                km=0.0,
                service_type="tour_guide",
                settings=settings,
            )
            return jsonify({
                "estimated_km": 0,
                "road_km": 0,
                "fare_amount": fare,
                "fixed_package": True,
                "service_type": "tour_guide",
                "breakdown": breakdown,
                "resolved_pickup": {"lat": p_lat, "lng": p_lng} if p_lat and p_lng else None,
                "resolved_dropoff": None,
                "route_coords": None,
            })

        def _parse_extra_passenger(payload: dict[str, Any], svc: str) -> bool:
            if (svc or "").strip().lower() not in ("pahatud", "pakuha"):
                return False
            raw = payload.get("extra_passenger")
            if isinstance(raw, bool):
                if raw:
                    return True
            elif str(raw or "").strip().lower() in ("1", "true", "yes", "on"):
                return True
            try:
                if int(payload.get("passengers_per_rider") or 1) >= 2:
                    return True
            except (TypeError, ValueError):
                pass
            return False

        is_passenger_svc = service in ("pahatud", "pakuha")
        is_extra_passenger = _parse_extra_passenger(data, service)
        is_large_store = False if is_passenger_svc else bool(data.get("is_large_store", False))
        try:
            extra_stores_count = 0 if is_passenger_svc else max(0, int(data.get("extra_stores_count") or 0))
        except (ValueError, TypeError):
            extra_stores_count = 0
        is_bulky = False if is_passenger_svc else bool(data.get("is_bulky_or_high_value", False))

        if (not p_lat or not p_lng) and p_addr:
            geo_p = geocode_camiguin_location(p_addr)
            if geo_p:
                p_lat, p_lng = geo_p["lat"], geo_p["lng"]

        if (not d_lat or not d_lng) and d_addr:
            geo_d = geocode_camiguin_location(d_addr)
            if geo_d:
                d_lat, d_lng = geo_d["lat"], geo_d["lng"]

        is_hinterland = (
            bool(data.get("is_hinterland", False))
            or is_hinterland_route(p_addr, d_addr, "", p_lat, p_lng, d_lat, d_lng)
        )

        client_road_km = None
        raw_rkm = data.get("road_km")
        try:
            if raw_rkm is not None and str(raw_rkm).strip() != "":
                client_road_km = float(raw_rkm)
        except (ValueError, TypeError):
            client_road_km = None

        road_coords = None
        route_source = None
        if p_lat and p_lng and d_lat and d_lng:
            if client_road_km is not None and client_road_km >= 0:
                km = round(client_road_km, 2)
            else:
                road_km, road_coords, route_source = calculate_road_km_with_source(p_lat, p_lng, d_lat, d_lng)
                km = road_km
        else:
            km = 1.5

        raw_care = data.get("surprise_careful_handling")
        if isinstance(raw_care, bool):
            is_careful_handling = (service == "surprise") and raw_care
        else:
            is_careful_handling = (service == "surprise") and str(raw_care or "").strip().lower() in ("1", "true", "yes", "on")

        fare, estimated_km, breakdown = calculate_fare(
            km=km,
            service_type=service,
            settings=settings,
            is_large_store=is_large_store,
            extra_stores_count=extra_stores_count,
            is_bulky_or_high_value=is_bulky,
            is_hinterland=is_hinterland,
            extra_passenger=is_extra_passenger,
            is_careful_handling=is_careful_handling,
        )
        return jsonify({
            "estimated_km": estimated_km,
            "road_km": estimated_km,
            "fare_amount": fare,
            "service_type": service,
            "extra_passenger": is_extra_passenger,
            "passengers_per_rider": 2 if is_extra_passenger else 1,
            "auto_hinterland": is_hinterland,
            "breakdown": breakdown,
            "resolved_pickup": {"lat": p_lat, "lng": p_lng} if p_lat and p_lng else None,
            "resolved_dropoff": {"lat": d_lat, "lng": d_lng} if d_lat and d_lng else None,
            "route_coords": road_coords,
            "route_source": route_source,
            "is_exact_road": bool(route_source and route_source != "fallback"),
        })

    @app.get("/tours")
    def tours_page():
        conn = get_db()
        settings = get_settings(conn)
        online_riders = get_online_riders(conn)
        tariff, _ = _build_tariff_context(settings)
        tour_packages = _build_tour_packages(settings)
        return render_template(
            "tours.html",
            active_nav="tours",
            club=settings,
            tariff=tariff,
            online_riders_count=len(online_riders),
            tour_packages=tour_packages,
            packages=tour_packages,
            year=datetime.now().year,
        )

    @app.get("/history")
    def history_page():
        conn = get_db()
        settings = get_settings(conn)
        return render_template(
            "history.html",
            active_nav="history",
            club=settings,
            year=datetime.now().year,
        )

    @app.get("/about")
    def about_page():
        conn = get_db()
        settings = get_settings(conn)
        return render_template(
            "about.html",
            active_nav="about",
            club=settings,
            year=datetime.now().year,
        )

    @app.get("/faq")
    def faq_page():
        conn = get_db()
        settings = get_settings(conn)
        return render_template(
            "faq.html",
            active_nav="faq",
            club=settings,
            year=datetime.now().year,
        )

    @app.get("/terms")
    def terms_page():
        conn = get_db()
        settings = get_settings(conn)
        return render_template(
            "terms.html",
            active_nav="terms",
            club=settings,
            year=datetime.now().year,
        )

    @app.get("/rider/<int:rider_id>/id-card")
    def rider_id_card_view(rider_id: int):
        conn = get_db()
        rider = get_rider_by_id(conn, rider_id)
        if not rider:
            return "Wala makit-i ang rider account.", 404

        qr_code_svg = ""
        try:
            verify_url = f"{request.host_url.rstrip('/')}/verify/rider/{rider['id']}"
            qr_code_svg = render_qr_svg(verify_url, border=1)
        except Exception as e:
            print("QR render notice:", e)
            qr_code_svg = ""

        try:
            return render_template("id_card.html", rider=rider, qr_svg=qr_code_svg)
        except Exception:
            name = rider.get("name") or "CCRC Rider"
            plate = rider.get("plate_number") or "N/A"
            bike = rider.get("bike_model") or "Motorcycle"
            mun = rider.get("municipality") or "Mambajao"
            lic = rider.get("license_no") or "N/A"
            avatar = rider.get("avatar_url") or ""
            name, plate, bike, mun, lic = (html.escape(str(v), quote=True) for v in (name, plate, bike, mun, lic))
            avatar = html.escape(avatar, quote=True) if str(avatar).startswith("/media/") else ""
            photo_html = f'<img src="{avatar}" style="width:100%;height:100%;object-fit:cover;">' if avatar else '<span style="font-size:26pt;">👤</span>'

            return f"""<!DOCTYPE html>
<html lang="ceb">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CCRC ID - {name}</title>
  <style>
    body {{ background: #0b1120; font-family: sans-serif; display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 100vh; margin: 0; padding: 16px; }}
    .btn {{ background: #f97316; color: #fff; border: none; padding: 10px 20px; border-radius: 999px; font-weight: bold; cursor: pointer; margin-bottom: 20px; }}
    .cards-wrap {{ display: flex; flex-wrap: wrap; gap: 20px; justify-content: center; }}
    .pvc-card {{ width: 85.6mm; height: 53.98mm; background: #fff; border-radius: 3.2mm; overflow: hidden; box-shadow: 0 10px 25px rgba(0,0,0,0.5); display: flex; flex-direction: column; }}
    .front-head {{ background: #0f172a; color: #fff; padding: 5px 8px; display: flex; align-items: center; gap: 6px; border-bottom: 2.5px solid #f97316; }}
    .front-head img {{ width: 26px; height: 26px; border-radius: 50%; }}
    .front-head h1 {{ margin: 0; font-size: 7.8pt; font-weight: 900; color: #fff; }}
    .front-head p {{ margin: 0; font-size: 5pt; color: #f97316; font-weight: 700; }}
    .front-body {{ flex: 1; display: flex; padding: 6px 8px; gap: 8px; align-items: center; }}
    .photo-box {{ width: 24mm; height: 30mm; border: 1.5px solid #0f172a; border-radius: 2mm; overflow: hidden; display: flex; align-items: center; justify-content: center; background: #f1f5f9; flex-shrink: 0; }}
    .info-box {{ flex: 1; line-height: 1.25; }}
    .r-name {{ font-size: 9pt; font-weight: 900; color: #0f172a; text-transform: uppercase; margin-bottom: 3px; }}
    .row {{ font-size: 5.2pt; color: #64748b; margin-bottom: 1.5px; text-transform: uppercase; }}
    .row strong {{ color: #0f172a; font-size: 6.2pt; }}
    .front-foot {{ background: #0f172a; color: #94a3b8; font-size: 4.8pt; padding: 3px 8px; display: flex; justify-content: space-between; }}
    .qr-box {{ width: 26mm; height: 26mm; background: #fff; border: 1px solid #cbd5e1; border-radius: 2mm; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }}
    .qr-box svg {{ width: 100%; height: 100%; }}
    @media print {{ body {{ background: transparent; padding: 0; }} .btn {{ display: none; }} .pvc-card {{ box-shadow: none; border: 0.1mm solid #cbd5e1; }} }}
  </style>
</head>
<body>
  <button class="btn" onclick="window.print()">🖨️ Print PVC ID (Front &amp; Back)</button>
  <div class="cards-wrap">
    <div class="pvc-card">
      <div class="front-head">
        <img src="/static/icons/logo.png" onerror="this.src='/static/icons/icon-192.png'">
        <div>
          <h1>CAMIGUIN CENTRIC RIDERS CLUB</h1>
          <p>Verified Island Express Driver</p>
        </div>
      </div>
      <div class="front-body">
        <div class="photo-box">{photo_html}</div>
        <div class="info-box">
          <div class="r-name">{name}</div>
          <div class="row">ID No: <strong style="color:#ea580c;font-family:monospace;">CCRC-{rider['id']:04d}-R</strong></div>
          <div class="row">Motorcycle: <strong>{bike}</strong></div>
          <div class="row">Plate: <strong style="font-family:monospace;">{plate}</strong></div>
          <div class="row">License: <strong style="font-family:monospace;">{lic}</strong></div>
          <div class="row">Station: <strong>{mun}, Camiguin</strong></div>
        </div>
      </div>
      <div class="front-foot">
        <span>Hotline: 0917 555 0199</span>
        <span>ISSUED: 2026</span>
      </div>
    </div>
    <div class="pvc-card" style="padding: 10px; justify-content: space-between;">
      <div style="display:flex; gap:10px; align-items:center;">
        <div class="qr-box">{qr_code_svg}</div>
        <div>
          <h3 style="margin:0 0 4px; font-size:7pt; font-weight:900; color:#0f172a;">SCAN TO VERIFY</h3>
          <p style="margin:0; font-size:4.8pt; color:#475569; line-height:1.3;">Gamita ang camera sa selpon aron masubay ang official active verification status niining rider sa Camiguin.</p>
        </div>
      </div>
      <div style="border-top:1px dashed #cbd5e1; padding-top:4px; font-size:4.2pt; color:#64748b;">
        Kini nga kard gipanag-iya sa Camiguin Centric Riders Club. Non-transferable.
      </div>
    </div>
  </div>
</body>
</html>"""

    @app.get("/api/rider/<int:rider_id>/id-qr.svg")
    def api_rider_qr_svg(rider_id: int):
        conn = get_db()
        rider = get_rider_by_id(conn, rider_id)
        if not rider:
            return "Rider not found", 404

        verify_url = f"{request.host_url.rstrip('/')}/verify/rider/{rider['id']}"
        svg_content = render_qr_svg(verify_url, border=1)
        return Response(svg_content, mimetype="image/svg+xml")

    @app.get("/verify/rider/<int:rider_id>")
    def verify_rider_public_page(rider_id: int):
        conn = get_db()
        settings = get_settings(conn)
        club_id_str = f"CCRC-{rider_id:04d}-R"
        rider = get_rider_by_id(conn, rider_id)
        if not rider:
            return render_template(
                "verify_rider.html",
                rider=None,
                rider_card=None,
                requested_club_id=club_id_str,
                error="Wala makit-i ang rider account.",
            ), 404

        raw_license = (rider.get("license_no") or "").strip()
        if len(raw_license) >= 6:
            masked_license = f"{raw_license[:3]}-••-•••{raw_license[-3:]}"
        elif raw_license:
            masked_license = "VERIFIED-LIC"
        else:
            masked_license = ""

        rev_row = conn.execute("SELECT COUNT(*) AS cnt FROM reviews WHERE rider_id = ?", (rider_id,)).fetchone()
        review_count = int(rev_row["cnt"] or 0) if rev_row else 0
        status_low = (rider.get("status") or "").strip().lower()
        rider_card = {
            "club_name": settings.get("club_name", "Camiguin Centric Riders Club"),
            "club_id": club_id_str,
            "is_verified": status_low == "active",
            "status": status_low,
            "avatar_url": rider.get("avatar_url") or "",
            "name": rider.get("name") or "CCRC Rider",
            "municipality": rider.get("municipality") or "Mambajao",
            "rating_avg": float(rider.get("rating_avg") or 5.0),
            "review_count": review_count,
            "total_trips": int(rider.get("total_trips") or 0),
            "is_online": bool(rider.get("is_online")),
            "bike_model": rider.get("bike_model") or "Motorcycle",
            "plate_number": rider.get("plate_number") or "N/A",
            "has_license_on_file": bool(raw_license),
            "license_no": masked_license or "Verified on File",
            "member_since": str(rider.get("created_at") or "")[:10] or "2026",
            "verified_at_pht": get_now_pht().strftime("%B %d, %Y - %I:%M %p PHT"),
            "club_hotline": settings.get("hotline", "0917 555 0199"),
        }

        return render_template(
            "verify_rider.html",
            rider=rider,
            rider_card=rider_card,
            requested_club_id=club_id_str,
            masked_license=masked_license,
            verify_time=rider_card["verified_at_pht"],
        )

    @app.get("/api/rider/id-card")
    def api_rider_id_card():
        rider_id = session.get("rider_id")
        if not rider_id:
            return jsonify({"error": "Unauthorized"}), 401

        conn = get_db()
        rider = get_rider_by_id(conn, int(rider_id))
        if not rider:
            return jsonify({"error": "Rider not found"}), 404

        return jsonify({
            "success": True,
            "rider": {
                "id": rider["id"],
                "club_id_no": f"CCRC-{rider['id']:04d}",
                "name": rider["name"],
                "phone": rider["phone"],
                "bike_model": rider["bike_model"],
                "plate_number": rider["plate_number"],
                "license_no": rider.get("license_no", ""),
                "municipality": rider.get("municipality", "Mambajao"),
                "avatar_url": rider.get("avatar_url", ""),
                "status": rider.get("status", "active"),
                "rating_avg": rider.get("rating_avg", 5.0),
                "total_trips": rider.get("total_trips", 0),
                "created_at": rider.get("created_at", ""),
            }
        })

    @app.get("/api/tour-packages")
    def api_tour_packages():
        conn = get_db()
        settings = get_settings(conn)
        return jsonify({"success": True, "packages": _build_tour_packages(settings)})

    def _promos_on() -> bool:
        """Promo codes / vouchers are OFF by default. Set PROMOS_ENABLED=1 to bring them back."""
        return bool(app.config.get("PROMOS_ENABLED")) or os.environ.get("PROMOS_ENABLED") == "1"

    @app.post("/api/promo/validate")
    def api_validate_promo():
        if not _promos_on():
            return jsonify({"success": False, "error": "Promo codes are not available right now."}), 400
        conn = get_db()
        data = request.get_json(silent=True) or {}
        code = (data.get("code") or "").strip()
        try:
            fare = float(data.get("fare_amount") or 0.0)
        except (ValueError, TypeError):
            fare = 0.0
        result = validate_promo_code(conn, code, fare)
        if not result["valid"]:
            return jsonify({"success": False, "error": result["error"]}), 400
        return jsonify({"success": True, "promo": result})

    @app.get("/api/customer/active-booking")
    def api_customer_active_booking():
        conn = get_db()
        req_code = (request.args.get("code") or "").strip()
        req_phone = (request.args.get("phone") or "").strip()
        sess_code = (session.get("active_booking_code") or "").strip()
        sess_phone = (session.get("customer_phone") or "").strip()

        def _scrub_if_not_participant(b_obj: dict[str, Any]) -> dict[str, Any]:
            if _is_booking_participant(b_obj):
                return b_obj
            return {k: v for k, v in b_obj.items() if k != "customer_phone"}

        code = req_code or ("" if req_phone else sess_code)
        booking = None
        grp_bookings: list[dict[str, Any]] = []
        if code:
            booking = get_booking_by_code(conn, code)
            if not booking:
                grp_bookings = get_bookings_by_group_code(conn, code)
                if grp_bookings:
                    active_slots = [gb for gb in grp_bookings if gb.get("status") in ("broadcast", "accepted", "in_progress")]
                    booking = attach_group_metadata(conn, active_slots[0] if active_slots else grp_bookings[0])
            elif booking.get("group_code"):
                booking = attach_group_metadata(conn, booking)
                grp_bookings = get_bookings_by_group_code(conn, booking["group_code"])
        elif req_phone or sess_phone:
            target_phone = req_phone or sess_phone
            can_lookup_phone = _admin_ok() or (
                bool(sess_phone) and normalize_ph_phone(sess_phone) == normalize_ph_phone(target_phone)
            )
            if not can_lookup_phone:
                return jsonify({"active": False, "booking": None, "active_trips": []})
            digits = "".join(filter(str.isdigit, target_phone))
            last10 = digits[-10:] if len(digits) >= 10 else digits
            norm_p = normalize_ph_phone(target_phone) or target_phone
            if len(digits) >= 10:
                cur = conn.execute("""
                    SELECT b.*,
                           r.name AS rider_name, r.phone AS rider_phone, r.bike_model AS rider_bike,
                           r.plate_number AS rider_plate, r.color AS rider_color, r.last_lat AS rider_lat,
                           r.last_lng AS rider_lng, r.rating_avg AS rider_rating,
                           r.avatar_url AS rider_avatar
                    FROM bookings b
                    LEFT JOIN riders r ON b.rider_id = r.id
                    WHERE (b.customer_phone = ? OR b.customer_phone = ? OR b.customer_phone LIKE ? OR b.customer_phone LIKE ?)
                      AND b.status IN ('broadcast', 'accepted', 'in_progress')
                    ORDER BY b.id DESC LIMIT 1
                """, (target_phone, norm_p, f"%{last10}", f"0{last10}"))
            else:
                cur = conn.execute("""
                    SELECT b.*,
                           r.name AS rider_name, r.phone AS rider_phone, r.bike_model AS rider_bike,
                           r.plate_number AS rider_plate, r.color AS rider_color, r.last_lat AS rider_lat,
                           r.last_lng AS rider_lng, r.rating_avg AS rider_rating,
                           r.avatar_url AS rider_avatar
                    FROM bookings b
                    LEFT JOIN riders r ON b.rider_id = r.id
                    WHERE (b.customer_phone = ? OR b.customer_phone = ?)
                      AND b.status IN ('broadcast', 'accepted', 'in_progress')
                    ORDER BY b.id DESC LIMIT 1
                """, (target_phone, norm_p))
            row = cur.fetchone()
            if row:
                booking = attach_group_metadata(conn, dict(row))
                if booking.get("group_code"):
                    grp_bookings = get_bookings_by_group_code(conn, booking["group_code"])

        active_trips: list[dict[str, Any]] = []
        if sess_phone:
            active_trips = [
                _scrub_if_not_participant(t)
                for t in get_customer_active_bookings(conn, phone=sess_phone, limit=20)
            ]

        grp_summary = build_booking_group_summary(grp_bookings) if len(grp_bookings) > 1 else None
        is_grp = bool(grp_summary and booking and booking.get("group_code"))
        grp_code_val = (booking.get("group_code") or "") if is_grp else ""
        has_active_group = bool(grp_summary and int(grp_summary.get("active_count") or 0) > 0)

        if booking and (booking.get("status") in ("broadcast", "accepted", "in_progress") or has_active_group):
            safe_booking = _scrub_if_not_participant(booking)
            track_ref = grp_code_val if is_grp else safe_booking["booking_code"]
            return jsonify({
                "active": True,
                "booking": safe_booking,
                "is_group": is_grp,
                "group_code": grp_code_val,
                "group_summary": grp_summary,
                "active_trips": active_trips,
                "tracking_url": f"/track/{track_ref}",
            })

        if booking:
            if sess_code and sess_code.upper() in ((booking.get("booking_code") or "").upper(), (booking.get("group_code") or "").upper()):
                session.pop("active_booking_code", None)
            safe_booking = _scrub_if_not_participant(booking)
            return jsonify({
                "active": False,
                "booking": safe_booking,
                "status": safe_booking.get("status"),
                "is_group": is_grp,
                "group_code": grp_code_val,
                "group_summary": grp_summary,
                "active_trips": active_trips,
            })

        recent_completed_booking = None
        if not booking and not active_trips:
            lookup_phone = (req_phone or sess_phone or "").strip()
            can_lookup_recent = bool(lookup_phone) and (
                _admin_ok() or (bool(sess_phone) and normalize_ph_phone(sess_phone) == normalize_ph_phone(lookup_phone))
            )
            if can_lookup_recent:
                digits_r = "".join(filter(str.isdigit, lookup_phone))
                last10_r = digits_r[-10:] if len(digits_r) >= 10 else digits_r
                norm_r = normalize_ph_phone(lookup_phone) or lookup_phone
                if len(digits_r) >= 10:
                    rcur = conn.execute("""
                        SELECT b.*,
                               r.name AS rider_name, r.bike_model AS rider_bike,
                               r.plate_number AS rider_plate, r.color AS rider_color,
                               r.rating_avg AS rider_rating, r.avatar_url AS rider_avatar
                        FROM bookings b
                        LEFT JOIN riders r ON b.rider_id = r.id
                        WHERE (b.customer_phone = ? OR b.customer_phone = ? OR b.customer_phone LIKE ? OR b.customer_phone LIKE ?)
                          AND b.status = 'completed'
                        ORDER BY b.id DESC LIMIT 1
                    """, (lookup_phone, norm_r, f"%{last10_r}", f"0{last10_r}"))
                else:
                    rcur = conn.execute("""
                        SELECT b.*,
                               r.name AS rider_name, r.bike_model AS rider_bike,
                               r.plate_number AS rider_plate, r.color AS rider_color,
                               r.rating_avg AS rider_rating, r.avatar_url AS rider_avatar
                        FROM bookings b
                        LEFT JOIN riders r ON b.rider_id = r.id
                        WHERE (b.customer_phone = ? OR b.customer_phone = ?)
                          AND b.status = 'completed'
                        ORDER BY b.id DESC LIMIT 1
                    """, (lookup_phone, norm_r))
                rrow = rcur.fetchone()
                if rrow:
                    rc_dict = dict(rrow)
                    comp_raw = (rc_dict.get("completed_at") or rc_dict.get("created_at") or "").strip()
                    is_recent = True
                    if comp_raw:
                        try:
                            comp_dt = datetime.fromisoformat(comp_raw.replace("Z", "+00:00"))
                            if comp_dt.tzinfo is not None:
                                comp_dt = comp_dt.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)
                            age_sec = (get_now_pht() - comp_dt).total_seconds()
                            is_recent = (-120 <= age_sec <= 1800)
                        except ValueError:
                            is_recent = False
                    if is_recent:
                        recent_completed_booking = _scrub_if_not_participant(attach_group_metadata(conn, rc_dict))

        if sess_code and (not req_code or req_code.upper() == sess_code.upper()):
            session.pop("active_booking_code", None)
        return jsonify({
            "active": False,
            "booking": None,
            "active_trips": active_trips,
            "recent_completed_booking": recent_completed_booking,
        })

    @app.post("/api/customer/register")
    def api_customer_register():
        _lim = _throttle("cust-reg", _client_ip(), 10, 3600)
        if _lim:
            return _lim
        conn = get_db()
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        phone = (data.get("phone") or "").strip()
        password = (data.get("password") or "").strip()
        barangay = (data.get("barangay") or "").strip()
        email = (data.get("email") or "").strip()
        avatar_b64 = (data.get("avatar_base64") or "").strip()

        if not name:
            return jsonify({"success": False, "error": "Please enter your full name."}), 400
        clean_phone = normalize_ph_phone(phone)
        if not clean_phone or len(clean_phone) < 7:
            return jsonify({"success": False, "error": "Please provide a valid Philippine phone number."}), 400
        if not email or "@" not in email:
            return jsonify({"success": False, "error": "Please enter a valid email address (e.g. maria@gmail.com)."}), 400
        if not password or len(password) < 6:
            return jsonify({"success": False, "error": "Password must be at least 6 characters long."}), 400

        existing_c = get_customer_by_phone(conn, clean_phone)
        if existing_c and ((existing_c.get("password_hash") or "").strip() or existing_c.get("is_verified")):
            return jsonify({"success": False, "error": "This phone number is already registered. Please log in instead."}), 409
        existing_e = get_customer_by_phone(conn, email)
        if existing_e and (not existing_c or existing_e.get("id") != existing_c.get("id")) and ((existing_e.get("password_hash") or "").strip() or existing_e.get("is_verified")):
            return jsonify({"success": False, "error": "This email address is already registered. Please log in instead."}), 409

        avatar_url = ""
        if avatar_b64 and "," in avatar_b64:
            try:
                raw_bytes, mimetype, _ext = _decode_image(avatar_b64, 5 * 1024 * 1024)
                safe_p = "".join(c for c in clean_phone if c.isalnum()) or "cust"
                ts = int(datetime.now().timestamp())
                fname = f"cust_{safe_p}_{ts}.jpg"
                avatar_url = save_uploaded_media(conn, fname, raw_bytes, mimetype)
            except ValueError as e:
                return jsonify({"success": False, "error": str(e)}), 400
            except Exception as e:
                print("Failed to save customer avatar:", e)
                try:
                    conn.rollback()
                except Exception:
                    pass
                return jsonify({"success": False, "error": "Failed to save profile photo."}), 500

        try:
            cust = register_customer(conn, name=name, phone=phone, password=password, barangay=barangay, email=email, avatar_url=avatar_url)
            conn.commit()
            clean_cust = {k: v for k, v in cust.items() if k != "password_hash"}
            session["customer_phone"] = clean_cust["phone"]
            session["customer_name"] = clean_cust["name"]
            session["customer_id"] = clean_cust["id"]
            session["customer_avatar"] = clean_cust.get("avatar_url", "")
            return jsonify({"success": True, "message": "Account registered and verified!", "customer": clean_cust})
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            return jsonify({"success": False, "error": str(e)}), 500

    @app.post("/api/customer/login")
    def api_customer_login():
        _lim = _throttle("cust-login", _client_ip(), 10, 900)
        if _lim:
            return _lim
        conn = get_db()
        data = request.get_json(silent=True) or {}
        identifier = (data.get("phone") or data.get("email") or data.get("identifier") or "").strip()
        password = (data.get("password") or "").strip()

        if not identifier or not password:
            return jsonify({"success": False, "error": "Please enter your Phone Number or Email and Password."}), 400

        _lim2 = _throttle("cust-login-id", identifier.lower(), 8, 900)
        if _lim2:
            return _lim2
        cust = authenticate_customer(conn, identifier, password)
        if not cust:
            return jsonify({"success": False, "error": "Incorrect phone number/email or password. Please check your credentials and try again."}), 401

        conn.commit()
        session["customer_phone"] = cust["phone"]
        session["customer_name"] = cust["name"]
        session["customer_id"] = cust["id"]
        session["customer_avatar"] = cust.get("avatar_url", "")
        return jsonify({"success": True, "message": "Successfully logged in!", "customer": cust})

    @app.post("/api/customer/logout")
    def api_customer_logout():
        session.pop("customer_phone", None)
        session.pop("customer_name", None)
        session.pop("customer_id", None)
        session.pop("customer_avatar", None)
        session.pop("active_booking_code", None)
        session.pop("last_completed_code", None)
        return jsonify({"success": True, "message": "Logged out successfully."})

    @app.post("/api/customer/forgot-password")
    def api_customer_forgot_password():
        _lim = _throttle("cust-forgot", _client_ip(), 5, 3600)
        if _lim:
            return _lim
        conn = get_db()
        data = request.get_json(silent=True) or {}
        phone = (data.get("phone") or "").strip()
        email = (data.get("email") or "").strip().lower()
        new_password = (data.get("new_password") or "").strip()

        if not phone:
            return jsonify({"success": False, "error": "Please enter your registered mobile phone number."}), 400
        if not email:
            return jsonify({"success": False, "error": "Please enter your registered email address for verification."}), 400
        if not new_password or len(new_password) < 6:
            return jsonify({"success": False, "error": "New password must be at least 6 characters."}), 400

        cust = get_customer_by_phone(conn, phone)
        if not cust:
            return jsonify({"success": False, "error": "No customer account found for this phone number."}), 404

        cust_email = (cust.get("email") or "").strip().lower()
        name_input = (data.get("name") or "").strip().lower()
        cust_name = (cust.get("name") or "").strip().lower()

        matches = False
        if cust_email and cust_email == email:
            matches = True
        elif not cust_email and name_input and cust_name and name_input == cust_name:
            matches = True

        if not matches:
            return jsonify({
                "success": False,
                "error": "Email address does not match this account. Please check or contact Admin."
            }), 400

        pwd_hash = generate_password_hash(new_password)
        update_customer_password(conn, cust["id"], pwd_hash)
        return jsonify({
            "success": True,
            "message": "Your passenger password has been reset! You can now log in."
        })

    @app.get("/api/customer/me")
    def api_customer_me():
        conn = get_db()
        phone = (session.get("customer_phone") or "").strip()
        if not phone:
            return jsonify({"logged_in": False, "customer": None})
        cust = get_customer_by_phone(conn, phone)
        if not cust:
            return jsonify({"logged_in": False, "customer": None})
        cust = {k: v for k, v in cust.items() if k != "password_hash"}
        return jsonify({"logged_in": True, "customer": cust})

    @app.get("/api/customer/saved-places")
    def api_customer_saved_places_list():
        conn = get_db()
        phone = (session.get("customer_phone") or "").strip()
        if not phone:
            return jsonify({"authenticated": False, "saved_places": []})
        return jsonify({
            "authenticated": True,
            "saved_places": list_customer_saved_places(conn, phone),
        })

    @app.post("/api/customer/saved-places")
    def api_customer_saved_places_save():
        conn = get_db()
        phone = (session.get("customer_phone") or "").strip()
        if not phone:
            return jsonify({"error": "Please sign in to sync saved places across devices."}), 401
        data = request.get_json(silent=True) or {}
        label = (data.get("label") or "").strip()
        address = (data.get("address") or "").strip()
        icon = (data.get("icon") or "📍").strip()[:8] or "📍"
        if not label or not address:
            return jsonify({"error": "Label and address are required."}), 400
        try:
            lat = float(data["lat"]) if data.get("lat") not in (None, "") else None
            lng = float(data["lng"]) if data.get("lng") not in (None, "") else None
        except (TypeError, ValueError):
            lat, lng = None, None
        place = upsert_customer_saved_place(
            conn,
            phone=phone,
            label=label,
            address=address,
            icon=icon,
            lat=lat,
            lng=lng,
        )
        conn.commit()
        return jsonify({
            "success": True,
            "place": place,
            "saved_places": list_customer_saved_places(conn, phone),
        }), 201

    @app.delete("/api/customer/saved-places/<int:place_id>")
    def api_customer_saved_places_delete(place_id: int):
        conn = get_db()
        phone = (session.get("customer_phone") or "").strip()
        if not phone:
            return jsonify({"error": "Please sign in first."}), 401
        deleted = delete_customer_saved_place(conn, phone, place_id)
        if not deleted:
            return jsonify({"error": "Saved place not found."}), 404
        conn.commit()
        return jsonify({
            "success": True,
            "saved_places": list_customer_saved_places(conn, phone),
        })

    @app.get("/api/customer/history/<phone>")
    def api_customer_history(phone: str):
        conn = get_db()
        clean_p = phone.strip()
        _sess_phone = (session.get("customer_phone") or "").strip()
        _own = False
        if _sess_phone:
            if normalize_ph_phone(_sess_phone) == normalize_ph_phone(clean_p):
                _own = True
            else:
                _c = get_customer_by_phone(conn, clean_p)
                _own = bool(_c and session.get("customer_id") and _c.get("id") == session.get("customer_id"))
        if not _admin_ok() and not _own:
            return jsonify({"success": False, "error": "Please log in to view your ride history.", "rides": [], "history": [], "total_rides": 0}), 403
        customer = get_customer_by_phone(conn, clean_p)
        history = get_customer_ride_history(conn, clean_p)
        if not customer and history:
            customer = {
                "name": history[0].get("customer_name") or "Passenger",
                "phone": clean_p,
                "is_verified": 0,
                "total_rides": len(history),
                "total_spent": sum(float(b.get("fare_amount") or 0) for b in history if b.get("status") == "completed")
            }
        if customer and isinstance(customer, dict):
            customer = {k: v for k, v in customer.items() if k != "password_hash"}
        return jsonify({
            "success": True,
            "customer": customer,
            "rides": history,
            "history": history,
            "total_rides": len(history)
        })

    @app.post("/api/reviews")
    def api_submit_review():
        conn = get_db()
        data = request.get_json(silent=True) or {}

        def _resolve_slot_booking(b_id: int | None, r_id: int) -> dict[str, Any] | None:
            bk = get_booking_by_id(conn, b_id) if b_id else None
            if not bk:
                return None
            if bk.get("rider_id") == r_id:
                return bk
            grp_code = (bk.get("group_code") or "").strip().upper()
            if grp_code:
                sib = conn.execute(
                    "SELECT * FROM bookings WHERE UPPER(group_code) = ? AND rider_id = ? ORDER BY id ASC LIMIT 1",
                    (grp_code, r_id),
                ).fetchone()
                if sib:
                    return dict(sib)
            if bk.get("customer_phone") and bk.get("created_at"):
                sib = conn.execute(
                    "SELECT * FROM bookings WHERE customer_phone = ? AND created_at = ? AND rider_id = ? ORDER BY id ASC LIMIT 1",
                    (bk["customer_phone"], bk["created_at"], r_id),
                ).fetchone()
                if sib:
                    return dict(sib)
            return bk

        # Multi-rider batch mode: {"reviews": [{"booking_id": ..., "rider_id": ..., "rating": ..., "comment": ...}, ...]}
        if isinstance(data.get("reviews"), list):
            items = data.get("reviews") or []
            if not items:
                return jsonify({"error": "At least one rider rating is required."}), 400

            default_customer_name = (data.get("customer_name") or "Passenger").strip()
            default_booking_id = data.get("booking_id")
            saved_reviews: list[dict[str, Any]] = []
            already_reviewed_count = 0
            unauthorized_count = 0
            invalid_count = 0

            for item in items:
                if not isinstance(item, dict):
                    invalid_count += 1
                    continue
                raw_rid = item.get("rider_id")
                raw_rating = item.get("rating")
                raw_bid = item.get("booking_id") or default_booking_id
                if not raw_rid or not raw_rating:
                    invalid_count += 1
                    continue
                try:
                    b_id = int(raw_bid) if raw_bid else None
                    r_id = int(raw_rid)
                    rating_val = int(raw_rating)
                except (ValueError, TypeError):
                    invalid_count += 1
                    continue

                bk = _resolve_slot_booking(b_id, r_id)
                if not bk or bk.get("rider_id") != r_id or bk.get("status") != "completed":
                    invalid_count += 1
                    continue
                if not _is_booking_customer(bk):
                    unauthorized_count += 1
                    continue

                slot_bid = int(bk["id"])
                if conn.execute(
                    "SELECT 1 FROM reviews WHERE booking_id = ? AND rider_id = ?",
                    (slot_bid, r_id),
                ).fetchone():
                    already_reviewed_count += 1
                    continue

                c_name = (item.get("customer_name") or default_customer_name or "Passenger").strip()[:80]
                c_text = (item.get("comment") or "").strip()[:500]
                c_tags = normalize_compliment_tags(item.get("compliment_tags"))
                rating_val = max(1, min(5, rating_val))
                rev = create_review(conn, slot_bid, r_id, c_name, rating_val, c_text, compliment_tags=c_tags)
                if rev:
                    saved_reviews.append(rev)

            if saved_reviews:
                return jsonify({
                    "success": True,
                    "review": saved_reviews[0],
                    "reviews": saved_reviews,
                    "saved_count": len(saved_reviews),
                    "already_reviewed_count": already_reviewed_count,
                }), 201
            if already_reviewed_count > 0:
                return jsonify({"error": "All selected riders were already reviewed.", "already_reviewed": True}), 409
            if unauthorized_count > 0:
                return jsonify({"error": "Only the passenger of this trip can review it."}), 403
            return jsonify({"error": "You can only review completed trips."}), 403

        # Single-rider mode (backward compatible)
        rider_id = data.get("rider_id")
        rating = data.get("rating")
        if not rider_id or not rating:
            return jsonify({"error": "Rider ID and rating are required."}), 400
        customer_name = (data.get("customer_name") or "Passenger").strip()
        comment = (data.get("comment") or "").strip()
        compliment_tags = normalize_compliment_tags(data.get("compliment_tags"))
        booking_id = data.get("booking_id")
        try:
            booking_id = int(booking_id) if booking_id else None
            rider_id = int(rider_id)
            rating = int(rating)
        except (ValueError, TypeError):
            return jsonify({"error": "Invalid IDs or rating value."}), 400

        booking = _resolve_slot_booking(booking_id, rider_id) if booking_id else None
        if not booking or booking.get("rider_id") != rider_id or booking.get("status") != "completed":
            return jsonify({"error": "You can only review a completed trip."}), 403
        if not _is_booking_customer(booking):
            return jsonify({"error": "Only the passenger of this trip can review it."}), 403
        slot_booking_id = int(booking["id"])
        if conn.execute(
            "SELECT 1 FROM reviews WHERE booking_id = ? AND rider_id = ?",
            (slot_booking_id, rider_id),
        ).fetchone():
            return jsonify({"error": "This trip was already reviewed."}), 409
        rating = max(1, min(5, rating))
        comment = comment[:500]
        customer_name = customer_name[:80]
        review = create_review(conn, slot_booking_id, rider_id, customer_name, rating, comment, compliment_tags=compliment_tags)
        return jsonify({"success": True, "review": review, "reviews": [review], "saved_count": 1}), 201

    @app.get("/api/reviews/<int:rider_id>")
    def api_get_rider_reviews(rider_id: int):
        conn = get_db()
        limit = request.args.get("limit", 10, type=int) or 10
        limit = max(1, min(200, limit))
        reviews = get_rider_reviews(conn, rider_id, limit=limit)
        compliment_badges = get_rider_compliment_summary(conn, rider_id)
        stats = conn.execute(
            "SELECT COUNT(*) AS n, AVG(rating) AS avg_rating FROM reviews WHERE rider_id = ?", (rider_id,)
        ).fetchone()
        total = int((stats["n"] if stats else 0) or 0)
        average = round(float(stats["avg_rating"]), 2) if total and stats["avg_rating"] is not None else None
        return jsonify({
            "success": True,
            "reviews": reviews,
            "compliment_badges": compliment_badges,
            "catalog": COMPLIMENT_TAG_CATALOG,
            "total": total,
            "average": average,
        })

    @app.get("/api/riders/online")
    def api_online_riders():
        conn = get_db()
        riders = get_online_riders(conn)
        safe_list = []
        for r in riders:
            safe_list.append({
                "id": r["id"],
                "name": r["name"],
                "bike_model": r["bike_model"],
                "plate_number": r["plate_number"],
                "color": r.get("color") or "Orange",
                "lat": r.get("last_lat"),
                "lng": r.get("last_lng"),
                "rating_avg": r.get("rating_avg", 5.0),
                "total_trips": r.get("total_trips", 0),
            })
        return jsonify({"success": True, "riders": safe_list, "count": len(safe_list)})

    @app.get("/api/places/search")
    def api_places_search():
        q = (request.args.get("q") or "").strip()
        if not q:
            return jsonify({"places": []})
        results = search_camiguin_places(q, limit=10)
        return jsonify({"places": results})

    @app.get("/api/places/all")
    def api_places_all():
        return jsonify({"places": CAMIGUIN_KNOWN_PLACES})

    @app.post("/api/bookings")
    def api_create_booking():
        _lim = _throttle("booking-create", _client_ip(), 20, 3600)
        if _lim:
            return _lim
        conn = get_db()
        settings = get_settings(conn)
        maint = _build_maintenance_payload(settings)
        if maint["enabled"]:
            eta_part = f" (Estimated return: {maint['eta']})" if maint["eta"] else ""
            hotline_part = f" For urgent rides, please call/text {maint['contact']}." if maint["contact"] else ""
            return jsonify({
                "error": f"🛠️ {maint['title']}: New bookings are temporarily paused{eta_part}.{hotline_part}",
                "maintenance": True,
                "maintenance_info": maint,
            }), 503
        data = request.get_json(silent=True) or {}

        service_type = (data.get("service_type") or "pahatud").strip().lower()
        if service_type == "tour":
            service_type = "tour_guide"
        elif service_type == "surprise_delivery":
            service_type = "surprise"
        if service_type not in ("pahatud", "pakuha", "pasugo", "pabili", "pabayad", "tour_guide", "surprise"):
            service_type = "pahatud"

        customer_name = (data.get("customer_name") or "").strip()
        customer_phone = (data.get("customer_phone") or "").strip()
        pickup_address = (data.get("pickup_address") or "").strip()
        dropoff_address = (data.get("dropoff_address") or "").strip()

        if service_type == "tour_guide" and not dropoff_address:
            dropoff_address = "Camiguin 1-Day Island Tour (Multiple Stops)"

        if not customer_name:
            return jsonify({"error": "Please enter your full name."}), 400
        if not customer_phone or len(customer_phone) < 7:
            return jsonify({"error": "Please provide a valid Mobile / WhatsApp phone number."}), 400
        if not pickup_address:
            return jsonify({"error": "Please specify a Pickup / Store location."}), 400
        if not dropoff_address:
            return jsonify({"error": "Please specify a Drop-off / Destination address."}), 400

        try:
            pickup_lat = float(data.get("pickup_lat")) if data.get("pickup_lat") else None
            pickup_lng = float(data.get("pickup_lng")) if data.get("pickup_lng") else None
            dropoff_lat = float(data.get("dropoff_lat")) if data.get("dropoff_lat") else None
            dropoff_lng = float(data.get("dropoff_lng")) if data.get("dropoff_lng") else None
        except (ValueError, TypeError):
            pickup_lat = pickup_lng = dropoff_lat = dropoff_lng = None

        if (not pickup_lat or not pickup_lng) and pickup_address:
            geo_p = geocode_camiguin_location(pickup_address)
            if geo_p:
                pickup_lat, pickup_lng = geo_p["lat"], geo_p["lng"]

        if service_type != "tour_guide" and (not dropoff_lat or not dropoff_lng) and dropoff_address:
            geo_d = geocode_camiguin_location(dropoff_address)
            if geo_d:
                dropoff_lat, dropoff_lng = geo_d["lat"], geo_d["lng"]

        client_road_km = None
        raw_rkm = data.get("road_km")
        try:
            if raw_rkm is not None and str(raw_rkm).strip() != "":
                client_road_km = float(raw_rkm)
        except (ValueError, TypeError):
            client_road_km = None

        if service_type == "tour_guide":
            km = 0.0
        elif pickup_lat and pickup_lng and dropoff_lat and dropoff_lng:
            if client_road_km is not None and client_road_km >= 0:
                km = round(client_road_km, 2)
            else:
                km, _ = calculate_road_km(pickup_lat, pickup_lng, dropoff_lat, dropoff_lng)
        else:
            km = 1.5

        raw_care = data.get("surprise_careful_handling")
        if isinstance(raw_care, bool):
            is_careful_handling = (service_type == "surprise") and raw_care
        else:
            is_careful_handling = (service_type == "surprise") and str(raw_care or "").strip().lower() in ("1", "true", "yes", "on")

        item_notes = (data.get("item_notes") or "").strip()
        if service_type == "surprise" and "[🎁 SURPRISE" not in item_notes:
            s_occasion = (data.get("surprise_occasion") or "").strip()[:80]
            s_mode = (data.get("surprise_mode") or "").strip().lower()
            s_recip = (data.get("surprise_recipient_name") or "").strip()[:120]
            s_rphone = (data.get("surprise_recipient_phone") or "").strip()[:80]
            s_msg = (data.get("surprise_message") or "").strip()[:300]
            raw_secret = data.get("surprise_keep_secret")
            if isinstance(raw_secret, bool):
                s_secret = raw_secret
            elif raw_secret is None:
                s_secret = False
            else:
                s_secret = str(raw_secret).strip().lower() in ("1", "true", "yes", "on")

            s_parts = []
            s_parts.append(f"[🎁 SURPRISE: {s_occasion or 'Special Occasion'}]")
            if s_mode == "buy":
                s_parts.append("Mode: Buy Cake/Flowers/Gift for Customer")
            elif s_mode == "pickup":
                s_parts.append("Mode: Pick Up Ready/Pre-Ordered Gift")
            if s_recip:
                recip_str = f"{s_recip} ({s_rphone})" if s_rphone else s_recip
                s_parts.append(f"Recipient: {recip_str}")
            elif s_rphone:
                s_parts.append(f"Recipient Contact: {s_rphone}")
            if s_msg:
                s_parts.append(f'Card Message: "{s_msg}"')
            if s_secret:
                s_parts.append("🤫 Keep Secret Until Arrival")
            if is_careful_handling:
                s_parts.append("🎂 Extra Careful Handling Requested")
            if item_notes:
                s_parts.append(f"Gift/Items: {item_notes}")
            item_notes = " | ".join(s_parts)

        try:
            estimated_budget = float(data.get("estimated_budget") or 0.0)
        except (ValueError, TypeError):
            estimated_budget = 0.0

        no_errand_extras = service_type in ("tour_guide", "pahatud", "pakuha")
        is_large_store = False if no_errand_extras else bool(data.get("is_large_store", False))
        try:
            extra_stores_count = 0 if no_errand_extras else max(0, int(data.get("extra_stores_count") or 0))
        except (ValueError, TypeError):
            extra_stores_count = 0
        is_bulky = False if no_errand_extras else (bool(data.get("is_bulky_or_high_value", False)) or (estimated_budget >= 2000.0))

        is_hinterland = False if service_type == "tour_guide" else (
            bool(data.get("is_hinterland", False))
            or is_hinterland_route(pickup_address, dropoff_address, "", pickup_lat, pickup_lng, dropoff_lat, dropoff_lng)
        )

        if is_hinterland and "hinterland" not in item_notes.lower() and "bukid" not in item_notes.lower():
            h_raw = settings.get("hinterland_fee")
            try:
                h_fee_val = int(round(float(h_raw))) if (h_raw is not None and str(h_raw).strip() != "") else 30
            except (TypeError, ValueError):
                h_fee_val = 30
            tag = f"[🏔️ Hinterland / Bukid Route +₱{h_fee_val}]"
            item_notes = f"{tag} {item_notes}".strip()

        is_extra_passenger = False
        if service_type in ("pahatud", "pakuha"):
            raw_ep = data.get("extra_passenger")
            if isinstance(raw_ep, bool):
                is_extra_passenger = raw_ep
            elif str(raw_ep or "").strip().lower() in ("1", "true", "yes", "on"):
                is_extra_passenger = True
            if not is_extra_passenger:
                try:
                    if int(data.get("passengers_per_rider") or 1) >= 2:
                        is_extra_passenger = True
                except (TypeError, ValueError):
                    pass

        if is_extra_passenger and "passenger +1" not in item_notes.lower():
            pax_tag = "[👥 Passenger +1 (2 Passengers · ×2 Fare)]"
            item_notes = f"{pax_tag} {item_notes}".strip()

        fare_amount, estimated_km, breakdown = calculate_fare(
            km=km,
            service_type=service_type,
            settings=settings,
            is_large_store=is_large_store,
            extra_stores_count=extra_stores_count,
            is_bulky_or_high_value=is_bulky,
            is_hinterland=is_hinterland,
            extra_passenger=is_extra_passenger,
            is_careful_handling=is_careful_handling,
        )

        payment_method = (data.get("payment_method") or "cash").strip().lower()
        if payment_method not in ("cash", "gcash", "maya"):
            payment_method = "cash"

        try:
            riders_count = max(1, min(10, int(data.get("riders_count") or data.get("group_size") or 1)))
        except (ValueError, TypeError):
            riders_count = 1

        scheduled_at = (data.get("scheduled_at") or "").strip() or None
        promo_code = (data.get("promo_code") or "").strip().upper() if _promos_on() else ""
        discount_amount = 0.0
        promo_code_id = None

        if promo_code:
            group_base_total = round(fare_amount * riders_count, 2)
            promo_res = validate_promo_code(conn, promo_code, group_base_total)
            if promo_res["valid"] and apply_promo_code(conn, promo_code):
                discount_amount = promo_res["discount_amount"]
                promo_code_id = promo_res.get("promo_id")

        customer_password = (data.get("customer_password") or "").strip()
        customer_barangay = (data.get("customer_barangay") or "").strip()
        norm_cust_phone = normalize_ph_phone(customer_phone) or customer_phone
        is_authenticated = bool(
            session.get("customer_phone")
            and normalize_ph_phone(session.get("customer_phone") or "") == norm_cust_phone
        )

        if not app.config.get("TESTING") and not is_authenticated and not customer_password:
            return jsonify({
                "error": "Kinahanglan mo-Sign In o mag-Register una aron ma-verify ang imong account sa dili pa mo-broadcast sa mga riders."
            }), 401

        if not is_authenticated and customer_password:
            if len(customer_password) < 6:
                return jsonify({"error": "Password must be at least 6 characters long."}), 400
            existing_c = get_customer_by_phone(conn, norm_cust_phone)
            if existing_c and (existing_c.get("password_hash") or "").strip():
                if not check_password_hash(existing_c["password_hash"], customer_password):
                    return jsonify({"error": "This phone number is already registered. Please Sign In with your password."}), 401
                session["customer_id"] = existing_c["id"]
                session["customer_phone"] = existing_c["phone"]
                session["customer_name"] = existing_c["name"]
                session["customer_avatar"] = existing_c.get("avatar_url", "")
            else:
                cust = register_customer(conn, customer_name, norm_cust_phone, customer_password, customer_barangay)
                session["customer_id"] = cust["id"]
                session["customer_phone"] = cust["phone"]
                session["customer_name"] = cust["name"]
                session["customer_avatar"] = cust.get("avatar_url", "")
        elif is_authenticated:
            if customer_barangay and session.get("customer_id"):
                try:
                    conn.execute(
                        "UPDATE customers SET barangay = COALESCE(NULLIF(barangay, ''), ?) WHERE id = ?",
                        (customer_barangay, int(session["customer_id"])),
                    )
                except Exception:
                    pass
        else:
            try:
                get_or_create_customer(conn, norm_cust_phone, customer_name)
            except Exception:
                pass

        group_code, created_bookings = create_booking_group(
            conn=conn,
            service_type=service_type,
            customer_name=customer_name,
            customer_phone=customer_phone,
            pickup_address=pickup_address,
            pickup_lat=pickup_lat,
            pickup_lng=pickup_lng,
            dropoff_address=dropoff_address,
            dropoff_lat=dropoff_lat,
            dropoff_lng=dropoff_lng,
            item_notes=item_notes,
            estimated_budget=estimated_budget,
            per_rider_fare=fare_amount,
            estimated_km=estimated_km,
            payment_method=payment_method,
            scheduled_at=scheduled_at,
            promo_code=promo_code,
            promo_code_id=promo_code_id,
            total_discount=discount_amount,
            riders_count=riders_count,
        )
        conn.commit()

        booking = attach_group_metadata(conn, created_bookings[0]) if created_bookings else None
        group_summary = build_booking_group_summary(created_bookings) if len(created_bookings) > 1 else None

        if booking:
            session["active_booking_code"] = group_code if (group_code and riders_count > 1) else booking["booking_code"]
            session["customer_phone"] = booking["customer_phone"]
            session["customer_name"] = booking["customer_name"]

        msg_text = (
            f"Your group booking for {riders_count} riders ({group_code}) has been broadcasted to all active riders!"
            if riders_count > 1
            else "Your booking has been broadcasted to all active riders!"
        )

        track_ref = group_code if (group_code and riders_count > 1) else (booking["booking_code"] if booking else "")
        per_rider_out = group_summary["per_rider_fare"] if group_summary else (booking["fare_amount"] if booking else fare_amount)
        total_fare_out = group_summary["total_fare"] if group_summary else (booking["fare_amount"] if booking else fare_amount)

        if booking:
            _notify_push(
                conn,
                title=f"🛵 New {service_type.replace('_', ' ').title()} Request • ₱{round(float(per_rider_out or 0))}",
                body=f"{booking.get('pickup_address', '')} → {booking.get('dropoff_address', '')}",
                url="/rider",
                tag=f"ccrc-new-{booking.get('booking_code', '')}",
                role="rider",
                online_riders_only=True,
            )

        return jsonify({
            "success": True,
            "message": msg_text,
            "booking": booking,
            "bookings": created_bookings,
            "group_code": group_code,
            "group_summary": group_summary,
            "per_rider_fare": per_rider_out,
            "total_fare": total_fare_out,
            "riders_count": riders_count,
            "breakdown": breakdown,
            "tracking_url": f"/track/{track_ref}" if track_ref else "/",
        }), 201

    # -------------------------------------------------------------------------
    # In-App Chat Routes
    # -------------------------------------------------------------------------
    @app.get("/api/chat/<code_or_id>/messages")
    def get_chat_messages(code_or_id: str):
        conn = get_db()
        booking = None
        if code_or_id.isdigit():
            booking = get_booking_by_id(conn, int(code_or_id))
        if not booking:
            booking = get_booking_by_code(conn, code_or_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        if not _is_booking_participant(booking):
            return jsonify({"error": "Not allowed."}), 403

        try:
            after_id = int(request.args.get("after") or 0)
        except (ValueError, TypeError):
            after_id = 0
        messages = get_booking_messages(conn, booking["id"], after_id=after_id)
        return jsonify({
            "success": True,
            "booking_id": booking["id"],
            "booking_code": booking["booking_code"],
            "messages": messages,
        })

    @app.post("/api/chat/<code_or_id>/messages")
    def post_chat_message(code_or_id: str):
        conn = get_db()
        booking = None
        if code_or_id.isdigit():
            booking = get_booking_by_id(conn, int(code_or_id))
        if not booking:
            booking = get_booking_by_code(conn, code_or_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404

        if not _is_booking_participant(booking):
            return jsonify({"error": "Not allowed."}), 403
        limited = _throttle("chat", _client_ip(), 120, 600)
        if limited:
            return limited
        data = request.get_json(silent=True) or {}
        text = (data.get("message") or "").strip()[:2000]
        if not text:
            return jsonify({"error": "Message cannot be empty."}), 400

        _rid = _rider_id_from_session()
        sender_role = "rider" if (_rid and booking.get("rider_id") == _rid) else "customer"

        if sender_role == "rider":
            sender_name = booking.get("rider_name") or "Club Rider"
        elif _admin_ok() and not _is_booking_customer(booking):
            sender_name = "CCRC Admin"
        else:
            sender_name = booking.get("customer_name") or "Passenger"

        new_msg = add_booking_message(conn, booking["id"], sender_role, sender_name, text)
        conn.commit()

        try:
            after_id = int(request.args.get("after") or 0)
        except (ValueError, TypeError):
            after_id = 0
        messages = get_booking_messages(conn, booking["id"], after_id=after_id)
        return jsonify({
            "success": True,
            "message": new_msg,
            "messages": messages,
        })

    @app.post("/api/chat/<code_or_id>/photo")
    def post_chat_photo(code_or_id: str):
        conn = get_db()
        booking = None
        if code_or_id.isdigit():
            booking = get_booking_by_id(conn, int(code_or_id))
        if not booking:
            booking = get_booking_by_code(conn, code_or_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404

        if not _is_booking_participant(booking):
            return jsonify({"error": "Not allowed."}), 403
        limited = _throttle("upload", _client_ip(), 30, 600)
        if limited:
            return limited

        data = request.get_json(silent=True) or {}
        img_b64 = (data.get("image") or data.get("photo") or "").strip()
        caption = (data.get("caption") or "").strip()[:200]
        if not img_b64 or "," not in img_b64:
            return jsonify({"error": "Invalid or missing image data."}), 400

        try:
            raw_bytes, mimetype, ext = _decode_image(img_b64, 8 * 1024 * 1024)
            ts = int(datetime.now().timestamp())
            safe_ext = ext if ext in ("jpg", "png", "webp", "gif") else "jpg"
            fname = f"chat_{booking['id']}_{ts}_{secrets.token_hex(3)}.{safe_ext}"
            photo_url = save_uploaded_media(conn, fname, raw_bytes, mimetype)

            _rid = _rider_id_from_session()
            sender_role = "rider" if (_rid and booking.get("rider_id") == _rid) else "customer"
            if sender_role == "rider":
                sender_name = booking.get("rider_name") or "Club Rider"
            elif _admin_ok() and not _is_booking_customer(booking):
                sender_name = "CCRC Admin"
            else:
                sender_name = booking.get("customer_name") or "Passenger"

            msg_text = f"📸 {caption}\n{photo_url}" if caption else f"📸 Photo: {photo_url}"
            new_msg = add_booking_message(conn, booking["id"], sender_role, sender_name, msg_text)
            conn.commit()

            return jsonify({
                "success": True,
                "photo_url": photo_url,
                "message": new_msg,
            })
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return jsonify({"error": f"Failed to send photo: {str(e)}"}), 500

    # -------------------------------------------------------------------------
    # In-App Free Voice Call (WebRTC Signaling Endpoints)
    # -------------------------------------------------------------------------
    def _get_rtc_ice_servers() -> list[dict[str, Any]]:
        servers: list[dict[str, Any]] = [
            {"urls": "stun:stun.l.google.com:19302"},
            {"urls": "stun:stun1.l.google.com:19302"},
            {"urls": "stun:stun.cloudflare.com:3478"},
        ]
        turn_url = (os.environ.get("TURN_URL") or "").strip()
        if turn_url:
            entry: dict[str, Any] = {"urls": [u.strip() for u in turn_url.split(",") if u.strip()]}
            turn_user = (os.environ.get("TURN_USERNAME") or "").strip()
            turn_cred = (os.environ.get("TURN_CREDENTIAL") or "").strip()
            if turn_user:
                entry["username"] = turn_user
            if turn_cred:
                entry["credential"] = turn_cred
            servers.append(entry)
        return servers

    def _resolve_booking_for_call(code_or_id: str) -> dict[str, Any] | None:
        conn = get_db()
        booking = get_booking_by_id(conn, int(code_or_id)) if code_or_id.isdigit() else None
        if not booking:
            booking = get_booking_by_code(conn, code_or_id)
        return booking

    def _call_actor_role(booking: dict[str, Any]) -> str | None:
        rid = _rider_id_from_session()
        if rid and booking.get("rider_id") == rid:
            return "rider"
        if _is_booking_customer(booking):
            return "customer"
        if _admin_ok():
            return "customer"
        return None

    @app.get("/api/rtc/ice-config")
    def api_rtc_ice_config():
        return jsonify({"success": True, "ice_servers": _get_rtc_ice_servers()})

    @app.post("/api/calls/<code_or_id>/start")
    def api_start_booking_call(code_or_id: str):
        booking = _resolve_booking_for_call(code_or_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        role = _call_actor_role(booking)
        if not role:
            return jsonify({"error": "Not authorized for this trip."}), 403

        data = request.get_json(silent=True) or {}
        caller_name = booking.get("rider_name") if role == "rider" else booking.get("customer_name")
        conn = get_db()
        ok, msg, call_obj, status_code = create_call_session(
            conn=conn,
            booking=booking,
            caller_role=role,
            caller_name=caller_name or "CCRC Member",
            offer_data=data.get("offer"),
        )
        conn.commit()
        if not ok:
            return jsonify({"success": False, "error": msg, "call": call_obj}), status_code
        return jsonify({
            "success": True,
            "message": msg,
            "call": call_obj,
            "ice_servers": _get_rtc_ice_servers(),
        }), status_code

    @app.get("/api/calls/<code_or_id>/state")
    def api_get_booking_call_state(code_or_id: str):
        booking = _resolve_booking_for_call(code_or_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        role = _call_actor_role(booking)
        if not role:
            return jsonify({"error": "Not authorized for this trip."}), 403

        active_call_id = request.args.get("call_id", type=int)
        after_sig = request.args.get("after_signal_id", default=0, type=int)
        conn = get_db()
        call_obj, signals = get_latest_call_state(
            conn=conn,
            booking_id=int(booking["id"]),
            active_call_id=active_call_id,
            after_signal_id=after_sig,
        )
        conn.commit()
        peer_name = booking.get("rider_name") if role == "customer" else booking.get("customer_name")
        peer_phone = booking.get("rider_phone") if role == "customer" else booking.get("customer_phone")
        return jsonify({
            "success": True,
            "call": call_obj,
            "signals": signals,
            "peer_name": peer_name or "CCRC Member",
            "peer_phone": peer_phone or "",
            "ice_servers": _get_rtc_ice_servers(),
        })

    @app.post("/api/calls/session/<int:call_id>/respond")
    def api_respond_booking_call(call_id: int):
        conn = get_db()
        call = get_call_session(conn, call_id)
        if not call:
            return jsonify({"error": "Call session not found."}), 404
        booking = get_booking_by_id(conn, int(call["booking_id"]))
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        role = _call_actor_role(booking)
        if not role:
            return jsonify({"error": "Unauthorized."}), 403

        data = request.get_json(silent=True) or {}
        ok, msg, updated_call, status_code = respond_to_call(
            conn=conn,
            call_id=call_id,
            actor_role=role,
            action=data.get("action") or "",
            answer_data=data.get("answer"),
            reason=data.get("reason") or "",
        )
        conn.commit()
        if not ok:
            return jsonify({"success": False, "error": msg, "call": updated_call}), status_code
        return jsonify({"success": True, "message": msg, "call": updated_call}), status_code

    @app.post("/api/calls/session/<int:call_id>/signal")
    def api_signal_booking_call(call_id: int):
        conn = get_db()
        call = get_call_session(conn, call_id)
        if not call:
            return jsonify({"error": "Call session not found."}), 404
        booking = get_booking_by_id(conn, int(call["booking_id"]))
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        role = _call_actor_role(booking)
        if not role:
            return jsonify({"error": "Unauthorized."}), 403

        data = request.get_json(silent=True) or {}
        candidates = data.get("candidates") or []
        if isinstance(candidates, list):
            for cand in candidates[:30]:
                add_call_signal(conn, call_id, int(booking["id"]), role, "candidate", cand)
        elif data.get("candidate"):
            add_call_signal(conn, call_id, int(booking["id"]), role, "candidate", data.get("candidate"))
        conn.commit()
        return jsonify({"success": True})

    # Rider-to-Rider Free In-App Call Routes
    @app.post("/api/rider/calls/<int:target_rider_id>/start")
    def api_start_rider_call(target_rider_id: int):
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Rider login required."}), 401
        data = request.get_json(silent=True) or {}
        conn = get_db()
        ok, msg, call_obj, status_code = create_rider_call_session(
            conn=conn,
            caller_rider_id=rider_id,
            target_rider_id=target_rider_id,
            offer_data=data.get("offer"),
        )
        conn.commit()
        if call_obj:
            call_obj["caller_role"] = f"rider:{call_obj['caller_rider_id']}"
            call_obj["callee_role"] = f"rider:{call_obj['callee_rider_id']}"
            call_obj["call_kind"] = "rider_to_rider"
        if not ok:
            return jsonify({"success": False, "error": msg, "call": call_obj}), status_code
        return jsonify({
            "success": True,
            "message": msg,
            "call": call_obj,
            "ice_servers": _get_rtc_ice_servers(),
        }), status_code

    @app.get("/api/rider/calls/state")
    def api_get_rider_call_state():
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Rider login required."}), 401
        active_call_id = request.args.get("call_id", type=int)
        after_sig = request.args.get("after_signal_id", default=0, type=int)
        conn = get_db()
        call_obj, signals = get_latest_rider_call_state(
            conn=conn,
            rider_id=rider_id,
            active_call_id=active_call_id,
            after_signal_id=after_sig,
        )
        conn.commit()
        peer_name = ""
        peer_phone = ""
        if call_obj:
            call_obj["caller_role"] = f"rider:{call_obj['caller_rider_id']}"
            call_obj["callee_role"] = f"rider:{call_obj['callee_rider_id']}"
            for s in signals:
                s["sender_role"] = f"rider:{s['sender_rider_id']}"
            is_caller = int(call_obj["caller_rider_id"]) == int(rider_id)
            peer_name = call_obj["callee_name"] if is_caller else call_obj["caller_name"]
            peer_phone = call_obj.get("callee_phone", "") if is_caller else call_obj.get("caller_phone", "")

        return jsonify({
            "success": True,
            "viewer_role": f"rider:{rider_id}",
            "call": call_obj,
            "signals": signals,
            "peer_name": peer_name,
            "peer_phone": peer_phone,
            "ice_servers": _get_rtc_ice_servers(),
        })

    @app.post("/api/rider/calls/session/<int:call_id>/respond")
    def api_respond_rider_call(call_id: int):
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Rider login required."}), 401
        data = request.get_json(silent=True) or {}
        conn = get_db()
        ok, msg, updated_call, status_code = respond_to_rider_call(
            conn=conn,
            call_id=call_id,
            acting_rider_id=rider_id,
            action=data.get("action") or "",
            answer_data=data.get("answer"),
            reason=data.get("reason") or "",
        )
        conn.commit()
        if updated_call:
            updated_call["caller_role"] = f"rider:{updated_call['caller_rider_id']}"
            updated_call["callee_role"] = f"rider:{updated_call['callee_rider_id']}"
            updated_call["call_kind"] = "rider_to_rider"
        if not ok:
            return jsonify({"success": False, "error": msg, "call": updated_call}), status_code
        return jsonify({"success": True, "message": msg, "call": updated_call}), status_code

    @app.post("/api/rider/calls/session/<int:call_id>/signal")
    def api_signal_rider_call(call_id: int):
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Rider login required."}), 401
        conn = get_db()
        call = get_rider_call_session(conn, call_id)
        if not call or int(rider_id) not in (int(call["caller_rider_id"]), int(call["callee_rider_id"])):
            return jsonify({"error": "Unauthorized."}), 403

        data = request.get_json(silent=True) or {}
        candidates = data.get("candidates") or []
        if isinstance(candidates, list):
            for cand in candidates[:30]:
                add_rider_call_signal(conn, call_id, rider_id, "candidate", cand)
        elif data.get("candidate"):
            add_rider_call_signal(conn, call_id, rider_id, "candidate", data.get("candidate"))
        conn.commit()
        return jsonify({"success": True})

    # -------------------------------------------------------------------------
    # Live Tracking Routes
    # -------------------------------------------------------------------------
    @app.get("/track/<booking_code>")
    def track_view(booking_code: str):
        conn = get_db()
        booking = get_booking_by_code(conn, booking_code)
        if not booking:
            grp_list = get_bookings_by_group_code(conn, booking_code)
            if grp_list:
                req_slot = (request.args.get("slot") or "").strip().upper()
                booking = next((gb for gb in grp_list if (gb.get("booking_code") or "").upper() == req_slot), grp_list[0])
        if not booking:
            return render_template("track.html", booking=None, error="Booking not found."), 404
        if booking.get("status") not in ("broadcast", "accepted", "in_progress"):
            if session.get("active_booking_code") == booking["booking_code"]:
                session.pop("active_booking_code", None)
        if _is_booking_participant(booking):
            safe_booking = booking
        else:
            safe_booking = {k: v for k, v in booking.items() if k not in ("customer_phone",)}
        rider_badges = get_rider_compliment_summary(conn, int(booking["rider_id"])) if booking.get("rider_id") else []
        return render_template("track.html", booking=safe_booking, rider_compliment_badges=rider_badges, active_nav="track")

    @app.get("/api/bookings/track/<booking_code>")
    def api_track_booking(booking_code: str):
        conn = get_db()
        booking = get_booking_by_code(conn, booking_code)
        if not booking:
            grp_list = get_bookings_by_group_code(conn, booking_code)
            if grp_list:
                booking = grp_list[0]
        if not booking:
            return jsonify({"error": "Booking not found."}), 404

        trail = []
        if booking.get("id"):
            trail = get_booking_tracking_trail(conn, booking["id"], limit=20)

        distance_to_pickup_km = None
        if booking.get("rider_lat") and booking.get("rider_lng") and booking.get("pickup_lat") and booking.get("pickup_lng"):
            distance_to_pickup_km, _ = calculate_road_km(
                booking["rider_lat"], booking["rider_lng"], booking["pickup_lat"], booking["pickup_lng"]
            )

        distance_to_dropoff_km = None
        if booking.get("rider_lat") and booking.get("rider_lng") and booking.get("dropoff_lat") and booking.get("dropoff_lng"):
            distance_to_dropoff_km, _ = calculate_road_km(
                booking["rider_lat"], booking["rider_lng"], booking["dropoff_lat"], booking["dropoff_lng"]
            )

        attach_group_metadata(conn, booking)
        grp_code = (booking.get("group_code") or "").strip().upper()
        group_bookings = get_bookings_by_group_code(conn, grp_code) if grp_code else []
        if len(group_bookings) <= 1 and booking.get("customer_phone") and booking.get("created_at"):
            sib_rows = conn.execute(
                """
                SELECT b.*,
                       r.name AS rider_name, r.phone AS rider_phone, r.bike_model AS rider_bike,
                       r.plate_number AS rider_plate, r.color AS rider_color, r.last_lat AS rider_lat,
                       r.last_lng AS rider_lng, r.rating_avg AS rider_rating,
                       r.avatar_url AS rider_avatar, r.license_no AS rider_license,
                       COALESCE(r.gcash_number, '') AS rider_gcash_number,
                       COALESCE(r.gcash_qr_url, '') AS rider_gcash_qr,
                       COALESCE(r.maya_number, '') AS rider_maya_number,
                       COALESCE(r.maya_qr_url, '') AS rider_maya_qr
                FROM bookings b
                LEFT JOIN riders r ON r.id = b.rider_id
                WHERE b.customer_phone = ? AND b.created_at = ?
                  AND b.status IN ('broadcast', 'accepted', 'in_progress', 'completed')
                ORDER BY b.id ASC
                """,
                (booking["customer_phone"], booking["created_at"]),
            ).fetchall()
            if len(sib_rows) > 1:
                group_bookings = [dict(sr) for sr in sib_rows]
                for idx_s, sb in enumerate(group_bookings, start=1):
                    sb["rider_slot"] = sb.get("rider_slot") or idx_s
                    sb["group_size"] = len(group_bookings)
        group_summary = build_booking_group_summary(group_bookings) if len(group_bookings) > 1 else None

        # Preserve review authorization when booking completes while tracking page stays open
        any_completed = booking.get("status") == "completed" or any(
            gb.get("status") == "completed" for gb in group_bookings
        )
        if any_completed and session.get("active_booking_code") in (
            booking.get("booking_code"),
            booking.get("group_code"),
        ):
            session["last_completed_code"] = booking["booking_code"]

        # Attach per-slot review state so customer UI knows which riders are already rated
        review_booking_ids = sorted({
            int(x["id"])
            for x in ([booking] + list(group_bookings))
            if x and x.get("id")
        })
        reviewed_map: dict[int, int] = {}
        if review_booking_ids:
            placeholders = ", ".join(["?"] * len(review_booking_ids))
            rev_rows = conn.execute(
                f"SELECT booking_id, rating FROM reviews WHERE booking_id IN ({placeholders})",
                tuple(review_booking_ids),
            ).fetchall()
            for rr in rev_rows:
                if rr["booking_id"] is not None:
                    reviewed_map[int(rr["booking_id"])] = int(rr["rating"] or 5)

        if booking.get("id"):
            b_id_int = int(booking["id"])
            booking["is_reviewed"] = b_id_int in reviewed_map
            booking["review_rating"] = reviewed_map.get(b_id_int)
        for gb in group_bookings:
            gb_id = int(gb["id"]) if gb.get("id") else None
            gb["is_reviewed"] = bool(gb_id and gb_id in reviewed_map)
            gb["review_rating"] = reviewed_map.get(gb_id) if gb_id else None

        rider_compliment_badges = (
            get_rider_compliment_summary(conn, int(booking["rider_id"]))
            if booking.get("rider_id")
            else []
        )

        if not _is_booking_participant(booking):
            booking = {k: v for k, v in booking.items() if k not in ("customer_phone",)}
            group_bookings = [
                {k: v for k, v in gb.items() if k not in ("customer_phone",)}
                for gb in group_bookings
            ]

        return jsonify({
            "booking": booking,
            "group_bookings": group_bookings,
            "group_summary": group_summary,
            "trail": trail,
            "distance_to_pickup_km": distance_to_pickup_km,
            "distance_to_dropoff_km": distance_to_dropoff_km,
            "eta_to_pickup_mins": estimate_eta_minutes(distance_to_pickup_km),
            "eta_to_dropoff_mins": estimate_eta_minutes(distance_to_dropoff_km),
            "rider_compliment_badges": rider_compliment_badges,
        })

    # -------------------------------------------------------------------------
    # Rider Portal & Dispatch Board Routes
    # -------------------------------------------------------------------------
    @app.get("/rider")
    def rider_view():
        return render_template("rider.html", active_nav="rider")

    @app.post("/api/rider/logout")
    def rider_logout():
        rider_id = session.pop("rider_id", None)
        if rider_id:
            try:
                conn = get_db()
                update_rider_online_status(conn, int(rider_id), False)
                conn.commit()
            except Exception as e:
                print("Error updating rider offline status on logout:", e)
        return jsonify({"success": True})

    @app.get("/api/rider/wallet")
    def api_get_rider_wallet():
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Rider login required."}), 401
        conn = get_db()
        row = conn.execute(
            "SELECT id, name, phone, gcash_number, gcash_qr_url, maya_number, maya_qr_url FROM riders WHERE id = ?",
            (rider_id,),
        ).fetchone()
        if not row:
            return jsonify({"error": "Rider not found."}), 404
        return jsonify({"success": True, "wallet": dict(row)})

    @app.post("/api/rider/wallet")
    def api_save_rider_wallet():
        """Saves authenticated rider's GCash & Maya account numbers and QR code images."""
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Rider login required."}), 401
        limited = _throttle("upload", _client_ip(), 30, 600)
        if limited:
            return limited

        conn = get_db()
        data = request.get_json(silent=True) or {}
        gcash_num = data.get("gcash_number") if "gcash_number" in data else None
        maya_num = data.get("maya_number") if "maya_number" in data else None
        gcash_qr_url = "" if data.get("clear_gcash_qr") else None
        maya_qr_url = "" if data.get("clear_maya_qr") else None

        try:
            ts = int(datetime.now().timestamp())
            raw_gcash_img = (data.get("gcash_qr_image") or "").strip()
            if raw_gcash_img and "," in raw_gcash_img:
                raw_bytes, mimetype, _ext = _decode_image(raw_gcash_img, 6 * 1024 * 1024)
                gcash_qr_url = save_uploaded_media(conn, f"wallet_gcash_{rider_id}_{ts}.jpg", raw_bytes, mimetype)

            raw_maya_img = (data.get("maya_qr_image") or "").strip()
            if raw_maya_img and "," in raw_maya_img:
                raw_bytes, mimetype, _ext = _decode_image(raw_maya_img, 6 * 1024 * 1024)
                maya_qr_url = save_uploaded_media(conn, f"wallet_maya_{rider_id}_{ts}.jpg", raw_bytes, mimetype)

            wallet = update_rider_wallet_profile(
                conn,
                rider_id=rider_id,
                gcash_number=gcash_num,
                gcash_qr_url=gcash_qr_url,
                maya_number=maya_num,
                maya_qr_url=maya_qr_url,
            )
            conn.commit()
            return jsonify({"success": True, "wallet": wallet, "message": "E-Wallet QR & numbers saved!"})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return jsonify({"error": f"Could not save E-Wallet profile: {str(e)}"}), 500

    @app.post("/api/rider/login")
    def rider_login():
        _lim = _throttle("rider-login", _client_ip(), 10, 900)
        if _lim:
            return _lim
        conn = get_db()
        data = request.get_json(silent=True) or {}
        identifier = (data.get("phone") or data.get("email") or data.get("identifier") or "").strip()
        password = (data.get("password") or "").strip()

        if not identifier or not password:
            return jsonify({"error": "Please enter your Mobile Phone Number or Email and Password."}), 400

        _lim2 = _throttle("rider-login-id", identifier.lower(), 8, 900)
        if _lim2:
            return _lim2
        rider = get_rider_by_phone(conn, identifier)
        if not rider:
            return jsonify({"error": "No rider account found with that Phone Number or Email. Please check or register."}), 404

        if not check_password_hash(rider["password_hash"], password):
            return jsonify({"error": "Incorrect password. Please try again."}), 401

        status = (rider.get("status") or "").lower()
        if status == "pending":
            return jsonify({
                "error": "Your account is still PENDING APPROVAL. Please visit the CCRC Club Admin in person with your Driver's License, OR/CR, and motorcycle for inspection, verification, and activation.",
                "pending": True,
            }), 403

        if status in ("suspended", "rejected"):
            return jsonify({
                "error": "Your account has been suspended or declined by the Club Admin. Please contact the CCRC Admin.",
                "suspended": True,
            }), 403

        session["rider_id"] = rider["id"]
        update_rider_online_status(conn, rider["id"], True)
        conn.commit()

        clean_rider = {k: v for k, v in rider.items() if k != "password_hash"}
        clean_rider["is_online"] = 1
        return jsonify({"success": True, "rider": clean_rider})

    @app.post("/api/rider/forgot-password")
    def rider_forgot_password():
        _lim = _throttle("rider-forgot", _client_ip(), 5, 3600)
        if _lim:
            return _lim
        conn = get_db()
        data = request.get_json(silent=True) or {}
        phone = (data.get("phone") or "").strip()
        identifier = (data.get("identifier") or "").strip()
        new_password = (data.get("new_password") or "").strip()

        if not phone:
            return jsonify({"success": False, "error": "Please enter your registered mobile phone number."}), 400
        if not identifier:
            return jsonify({"success": False, "error": "Please enter your Plate Number or Driver's License Number for verification."}), 400
        if not new_password or len(new_password) < 6:
            return jsonify({"success": False, "error": "New password must be at least 6 characters."}), 400

        rider = get_rider_by_phone(conn, phone)
        if not rider:
            return jsonify({"success": False, "error": "No rider account found for this phone number."}), 404

        clean_input = identifier.replace(" ", "").replace("-", "").upper()
        clean_plate = (rider.get("plate_number") or "").replace(" ", "").replace("-", "").upper()
        clean_license = (rider.get("license_no") or "").replace(" ", "").replace("-", "").upper()

        if clean_input != clean_plate and clean_input != clean_license:
            return jsonify({
                "success": False,
                "error": "Plate Number or Driver's License Number does not match this account. Please check or contact Admin."
            }), 400

        pwd_hash = generate_password_hash(new_password)
        update_rider_password(conn, rider["id"], pwd_hash)
        return jsonify({
            "success": True,
            "message": "Your rider password has been reset! You can now log in."
        })

    @app.post("/api/rider/register")
    def rider_register():
        _lim = _throttle("rider-reg", _client_ip(), 10, 3600)
        if _lim:
            return _lim
        conn = get_db()
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        phone = (data.get("phone") or "").strip()
        email = (data.get("email") or "").strip().lower()
        password = (data.get("password") or "").strip()
        license_no = (data.get("license_no") or "").strip().upper()
        bike_model = (data.get("bike_model") or "").strip()
        plate_number = (data.get("plate_number") or "").strip()
        municipality = (data.get("municipality") or "Mambajao").strip()
        avatar_b64 = (data.get("avatar_base64") or "").strip()

        if not name or not phone or not password or not bike_model or not plate_number:
            return jsonify({"error": "Please complete all required fields."}), 400

        if not license_no:
            return jsonify({"error": "Driver's License Number is required."}), 400

        existing = get_rider_by_phone(conn, phone)
        if existing:
            return jsonify({"error": "This phone number is already registered. Please log in."}), 409

        if email:
            existing_email = get_rider_by_phone(conn, email)
            if existing_email:
                return jsonify({"error": "This email address is already registered as a rider. Please log in."}), 409

        avatar_url = ""
        if avatar_b64 and "," in avatar_b64:
            try:
                raw_bytes, mimetype, _ext = _decode_image(avatar_b64, 5 * 1024 * 1024)
                clean_p = phone.replace(" ", "").replace("-", "")
                ts = int(datetime.now().timestamp())
                fname = f"rider_{clean_p}_{ts}.jpg"
                avatar_url = save_uploaded_media(conn, fname, raw_bytes, mimetype)
            except Exception as e:
                print("Failed to save avatar:", e)

        rider_id = register_rider(
            conn=conn,
            name=name,
            phone=phone,
            password=password,
            bike_model=bike_model,
            plate_number=plate_number,
            municipality=municipality,
            license_no=license_no,
            avatar_url=avatar_url,
            email=email,
        )
        conn.commit()

        rider = get_rider_by_id(conn, rider_id)
        clean_rider = {k: v for k, v in rider.items() if k != "password_hash"}
        clean_rider["is_online"] = 0

        return jsonify({
            "success": True,
            "pending": True,
            "rider": clean_rider,
            "message": f"✅ Your Rider Application has been submitted, {name}! Status: PENDING APPROVAL. Please visit the CCRC Club Admin in person with your Driver's License, OR/CR, and motorcycle for inspection, verification, and activation."
        }), 201

    @app.get("/api/rider/co-riders")
    def get_rider_co_riders():
        conn = get_db()
        current_rider_id = _rider_id_from_session()
        if not current_rider_id:
            return jsonify({
                "success": False,
                "error": "Rider login required.",
                "total_online": 0,
                "available_count": 0,
                "status_counts": {},
                "co_riders": [],
            }), 401
        riders = get_online_riders(conn)
        live_statuses = get_rider_live_statuses(conn, recent_completed_minutes=15)

        status_label_map = {
            "accepted": "Accepted Booking",
            "in_progress": "In Transit",
            "completed": "Completed • Available",
            "available": "Available",
        }
        status_counts = {
            "available": 0,
            "completed": 0,
            "accepted": 0,
            "in_progress": 0,
        }
        clean_list = []
        for r in riders:
            st_info = live_statuses.get(int(r["id"]), {
                "has_active_job": False,
                "has_scheduled_job": False,
                "work_status": "available",
                "work_status_label": "Available",
                "trip_status": "available",
                "last_completed_at": None,
            })
            trip_status = st_info.get("trip_status", "available")
            if trip_status not in status_label_map:
                trip_status = "available"
            has_active_job = bool(st_info.get("has_active_job"))
            is_available = not has_active_job
            status_counts[trip_status] = status_counts.get(trip_status, 0) + 1

            clean_list.append({
                "id": r["id"],
                "name": r["name"],
                "phone": r["phone"],
                "bike_model": r["bike_model"],
                "plate_number": r["plate_number"],
                "municipality": r.get("municipality") or "Mambajao",
                "avatar_url": r.get("avatar_url") or "",
                "rating_avg": r.get("rating_avg") or 5.0,
                "last_lat": r.get("last_lat"),
                "last_lng": r.get("last_lng"),
                "last_active_at": r.get("last_active_at"),
                "is_self": bool(current_rider_id and int(r["id"]) == int(current_rider_id)),
                "has_active_job": has_active_job,
                "has_scheduled_job": bool(st_info.get("has_scheduled_job")),
                "is_available": is_available,
                "trip_status": trip_status,
                "work_status": st_info.get("work_status", "available"),
                "work_status_label": status_label_map[trip_status],
                "last_completed_at": st_info.get("last_completed_at"),
            })
        return jsonify({
            "success": True,
            "total_online": len(clean_list),
            "available_count": status_counts["available"] + status_counts["completed"],
            "status_counts": status_counts,
            "co_riders": clean_list,
        })

    @app.post("/api/rider/status")
    def rider_toggle_status():
        conn = get_db()
        data = request.get_json(silent=True) or {}
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Unauthorized"}), 401

        is_online = bool(data.get("is_online", True))
        update_rider_online_status(conn, int(rider_id), is_online)
        conn.commit()
        return jsonify({"success": True, "is_online": 1 if is_online else 0})

    @app.get("/api/rider/available-jobs")
    def rider_available_jobs():
        conn = get_db()
        rid = _rider_id_from_session()
        if not rid:
            return jsonify({"error": "Rider login required.", "jobs": [], "count": 0}), 401
        jobs = get_available_broadcast_bookings(conn, rider_id=int(rid))
        return jsonify({"jobs": jobs, "count": len(jobs)})

    @app.get("/api/rider/active-job")
    def rider_active_job():
        conn = get_db()
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"job": None, "scheduled_jobs": [], "is_online": 0})

        r_row = get_rider_by_id(conn, int(rider_id))
        current_online = int((r_row and r_row.get("is_online")) or 0) if r_row else 0
        job = get_rider_active_job(conn, int(rider_id))
        scheduled_jobs = get_rider_scheduled_jobs(conn, int(rider_id))
        return jsonify({
            "job": job,
            "scheduled_jobs": scheduled_jobs,
            "is_online": current_online,
        })

    @app.post("/api/bookings/<int:booking_id>/accept")
    def rider_accept_booking(booking_id: int):
        conn = get_db()
        data = request.get_json(silent=True) or {}
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Please log in as a rider before accepting bookings."}), 401

        rider = get_rider_by_id(conn, int(rider_id))
        if not rider or rider.get("status") != "active":
            return jsonify({"error": "Your rider account is pending approval or suspended."}), 403

        target_booking = get_booking_by_id(conn, booking_id)
        if not target_booking:
            return jsonify({"error": "Booking not found."}), 404

        target_sched = (target_booking.get("scheduled_at") or "").strip()
        is_target_advance = False
        if target_sched:
            try:
                diff_m = (datetime.fromisoformat(target_sched) - get_now_pht()).total_seconds() / 60
                if diff_m > 30:
                    is_target_advance = True
            except Exception:
                pass

        active = get_rider_active_job(conn, int(rider_id))
        if active and active["id"] != booking_id and not is_target_advance:
            is_active_advance = False
            act_sched = (active.get("scheduled_at") or "").strip()
            if act_sched and active.get("status") != "in_progress":
                try:
                    m_left = (datetime.fromisoformat(act_sched) - get_now_pht()).total_seconds() / 60
                    if m_left > 15:
                        is_active_advance = True
                except Exception:
                    pass
            if not is_active_advance:
                return jsonify({"error": "You already have an active ongoing trip that must be completed first."}), 400

        claimed, claimed_id, claim_reason = accept_booking_for_group_slot(conn, booking_id, int(rider_id))
        if not claimed or not claimed_id:
            conn.rollback()
            return jsonify({"error": claim_reason or "This booking has already been claimed by another rider."}), 409

        conn.commit()
        updated_job = attach_group_metadata(conn, get_booking_by_id(conn, int(claimed_id)))
        if updated_job:
            _notify_push(
                conn,
                title="🛵 Rider Accepted Your Booking!",
                body=f"{updated_job.get('rider_name') or 'Your CCRC Rider'} is heading to your pickup now.",
                url=f"/track/{updated_job.get('booking_code', '')}",
                tag=f"ccrc-acc-{updated_job.get('booking_code', '')}",
                role="customer",
                customer_phone=updated_job.get("customer_phone"),
                booking_code=updated_job.get("booking_code"),
            )
        return jsonify({
            "success": True,
            "message": "Booking accepted successfully!",
            "job": updated_job,
            "claimed_booking_id": int(claimed_id),
            "is_advance": is_target_advance,
        })

    @app.post("/api/bookings/<int:booking_id>/start-now")
    def rider_start_scheduled_job(booking_id: int):
        conn = get_db()
        data = request.get_json(silent=True) or {}
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Unauthorized"}), 401
        booking = get_booking_by_id(conn, booking_id)
        if not booking or booking.get("rider_id") != int(rider_id):
            return jsonify({"error": "Booking not found or not assigned to you."}), 404
        update_booking_status(conn, booking_id, "in_progress")
        conn.commit()
        return jsonify({"success": True, "job": get_booking_by_id(conn, booking_id)})

    @app.post("/api/bookings/<int:booking_id>/status")
    def update_job_status(booking_id: int):
        conn = get_db()
        data = request.get_json(silent=True) or {}
        new_status = (data.get("status") or "").strip().lower()

        if new_status not in ("in_progress", "completed", "cancelled"):
            return jsonify({"error": "Invalid status transition"}), 400

        target = get_booking_by_id(conn, booking_id)
        if not target:
            return jsonify({"error": "Booking not found."}), 404
        rid = _rider_id_from_session()
        if not (_admin_ok() or (rid and target.get("rider_id") == rid)):
            return jsonify({"error": "Only the assigned rider can update this booking."}), 403

        update_booking_status(conn, booking_id, new_status)
        conn.commit()
        updated_job = get_booking_by_id(conn, booking_id)
        return jsonify({"success": True, "job": updated_job})

    @app.post("/api/bookings/<int:booking_id>/arrived")
    def mark_job_arrived_at_pickup(booking_id: int):
        conn = get_db()
        target = get_booking_by_id(conn, booking_id)
        if not target:
            return jsonify({"error": "Booking not found."}), 404
        rid = _rider_id_from_session()
        if not (_admin_ok() or (rid and target.get("rider_id") == rid)):
            return jsonify({"error": "Only the assigned rider can mark arrival at pickup."}), 403
        if target.get("status") != "accepted":
            return jsonify({"error": "Arrival alert is only available while heading to pickup."}), 400

        arrived_at, newly_marked = mark_booking_arrived(conn, booking_id)
        if newly_marked:
            rider_name = (target.get("rider_name") or "Club Rider").strip()
            add_booking_message(
                conn,
                booking_id=booking_id,
                sender_role="rider",
                sender_name=rider_name,
                message="📍 I have arrived at your pickup point! Please head out when ready.",
            )
            _notify_push(
                conn,
                title="📍 Your Rider Has Arrived at Pickup!",
                body=f"{rider_name} is waiting outside at {target.get('pickup_address', 'your pickup point')}.",
                url=f"/track/{target.get('booking_code', '')}",
                tag=f"ccrc-arr-{target.get('booking_code', '')}",
                role="customer",
                customer_phone=target.get("customer_phone"),
                booking_code=target.get("booking_code"),
            )
        conn.commit()
        updated_job = get_booking_by_id(conn, booking_id)
        return jsonify({
            "success": True,
            "arrived_at": arrived_at,
            "newly_marked": newly_marked,
            "job": updated_job,
        })

    @app.post("/api/bookings/<int:booking_id>/receipt")
    def upload_booking_receipt(booking_id: int):
        conn = get_db()
        data = request.get_json(silent=True) or {}
        _bk = get_booking_by_id(conn, booking_id)
        if not _bk:
            return jsonify({"error": "Booking not found."}), 404
        if not _is_booking_participant(_bk):
            return jsonify({"error": "Not allowed."}), 403
        limited = _throttle("upload", _client_ip(), 30, 600)
        if limited:
            return limited
        receipt_b64 = (data.get("receipt_image") or "").strip()
        if not receipt_b64 or "," not in receipt_b64:
            return jsonify({"error": "Invalid or missing receipt image data."}), 400

        try:
            raw_bytes, mimetype, _ext = _decode_image(receipt_b64, 8 * 1024 * 1024)

            ts = int(datetime.now().timestamp())
            fname = f"receipt_{booking_id}_{ts}.jpg"
            receipt_url = save_uploaded_media(conn, fname, raw_bytes, mimetype)
            conn.execute("UPDATE bookings SET receipt_url = ? WHERE id = ?", (receipt_url, booking_id))
            booking_row = get_booking_by_id(conn, booking_id)
            sender_role = "rider" if (_rider_id_from_session() and booking_row and booking_row.get("rider_id") == _rider_id_from_session()) else "customer"
            sender_name = (booking_row.get("rider_name") or "Club Rider") if sender_role == "rider" else (booking_row.get("customer_name") if booking_row else "Passenger")
            add_booking_message(
                conn,
                booking_id,
                sender_role,
                sender_name,
                f"📸 Receipt uploaded: {receipt_url}",
            )
            conn.commit()

            return jsonify({
                "success": True,
                "receipt_url": receipt_url,
                "message": "Receipt photo uploaded successfully!",
            })
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return jsonify({"error": f"Failed to upload receipt: {str(e)}"}), 500

    @app.post("/api/bookings/<int:booking_id>/handover-photo")
    def upload_booking_handover_photo(booking_id: int):
        """Uploads a Proof of Handover / Delivery photo (ideal for Surprise Delivery & Errands/Courier)."""
        conn = get_db()
        data = request.get_json(silent=True) or {}
        booking = get_booking_by_id(conn, booking_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        rid = _rider_id_from_session()
        if not (_admin_ok() or (rid and booking.get("rider_id") == rid)):
            return jsonify({"error": "Only the assigned rider can upload a proof of handover photo."}), 403
        limited = _throttle("upload", _client_ip(), 30, 600)
        if limited:
            return limited

        photo_b64 = (data.get("handover_image") or data.get("photo") or "").strip()
        recipient_name = (data.get("recipient_name") or "").strip()[:120]
        if not photo_b64 or "," not in photo_b64:
            return jsonify({"error": "Invalid or missing handover photo data."}), 400

        try:
            raw_bytes, mimetype, _ext = _decode_image(photo_b64, 8 * 1024 * 1024)
            ts = int(datetime.now().timestamp())
            fname = f"handover_{booking_id}_{ts}.jpg"
            handover_url = save_uploaded_media(conn, fname, raw_bytes, mimetype)
            saved = save_booking_handover_photo(conn, booking_id, handover_url, recipient_name)
            sender_name = (booking.get("rider_name") or "Club Rider").strip()
            rec_suffix = f" (Received by: {saved['handover_recipient_name']})" if saved["handover_recipient_name"] else ""
            svc = (booking.get("service_type") or "").lower()
            prefix = "🎁 Surprise Handover Proof" if svc in ("surprise", "surprise_delivery") else "📦 Proof of Handover"
            add_booking_message(
                conn,
                booking_id,
                "rider",
                sender_name,
                f"{prefix}{rec_suffix}: {handover_url}",
            )
            conn.commit()
            updated_job = get_booking_by_id(conn, booking_id)
            return jsonify({
                "success": True,
                "handover_photo_url": saved["handover_photo_url"],
                "handover_recipient_name": saved["handover_recipient_name"],
                "handover_photo_at": saved["handover_photo_at"],
                "job": updated_job,
                "message": "Proof of handover photo saved successfully!",
            })
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return jsonify({"error": f"Failed to upload handover photo: {str(e)}"}), 500

    @app.post("/api/bookings/<booking_code>/sos")
    def trigger_booking_sos(booking_code: str):
        """Triggers a live Emergency SOS alert with exact GPS coordinates for Admin Dispatch."""
        limited = _throttle("sos", _client_ip(), 10, 300)
        if limited:
            return limited

        conn = get_db()
        booking = get_booking_by_code(conn, booking_code.strip().upper())
        if not booking:
            return jsonify({"error": "Booking not found."}), 404

        data = request.get_json(silent=True) or {}
        def _safe_coord(val: Any, lo: float, hi: float) -> float | None:
            if val is None or val == "":
                return None
            try:
                f = float(val)
                return f if lo <= f <= hi else None
            except (TypeError, ValueError):
                return None

        lat = _safe_coord(data.get("lat"), -90.0, 90.0)
        lng = _safe_coord(data.get("lng"), -180.0, 180.0)
        # Fall back to live rider GPS or pickup pin so Dispatch always gets a valid coordinate
        if lat is None or lng is None:
            if booking.get("rider_lat") is not None and booking.get("rider_lng") is not None:
                lat = float(booking["rider_lat"])
                lng = float(booking["rider_lng"])
            elif booking.get("pickup_lat") is not None and booking.get("pickup_lng") is not None:
                lat = float(booking["pickup_lat"])
                lng = float(booking["pickup_lng"])

        rid = _rider_id_from_session()
        is_rider_sender = bool(rid and booking.get("rider_id") == rid and (data.get("reporter_role") or "").lower() == "rider")
        reporter_role = "rider" if is_rider_sender else "customer"
        reporter_name = (booking.get("rider_name") if is_rider_sender else booking.get("customer_name")) or "Passenger"
        reporter_phone = (booking.get("rider_phone") if is_rider_sender else booking.get("customer_phone")) or ""
        note = (data.get("note") or "").strip()[:300]

        alert = create_sos_alert(
            conn,
            booking_id=int(booking["id"]),
            booking_code=booking["booking_code"],
            reporter_role=reporter_role,
            reporter_name=reporter_name,
            reporter_phone=reporter_phone,
            lat=lat,
            lng=lng,
            note=note,
        )

        maps_url = f"https://maps.google.com/?q={lat:.6f},{lng:.6f}" if (lat is not None and lng is not None) else ""
        note_part = f" Note: {note}." if note else ""
        gps_part = f" Exact GPS: {lat:.5f}, {lng:.5f} ({maps_url})" if maps_url else ""
        add_booking_message(
            conn,
            int(booking["id"]),
            reporter_role,
            reporter_name,
            f"🚨 EMERGENCY SOS ALERT sent to CCRC Dispatch!{note_part}{gps_part}",
        )
        conn.commit()
        _notify_push(
            conn,
            title=f"🚨 EMERGENCY SOS — {booking['booking_code']}",
            body=f"{reporter_name} needs help!{note_part}" + (f" GPS: {lat:.4f}, {lng:.4f}" if (lat is not None and lng is not None) else ""),
            url="/admin",
            tag="ccrc-sos",
            role="admin",
        )
        return jsonify({
            "success": True,
            "alert": alert,
            "maps_url": maps_url,
            "message": "Emergency SOS alert sent to CCRC Dispatch with your exact GPS location!",
        }), 201

    @app.post("/api/bookings/<int:booking_id>/purchase")
    def set_booking_purchase_amount(booking_id: int):
        """Rider enters the real amount paid for the items (e.g. lechon manok P275).
        The customer sees it live; total to pay = delivery fare + purchase amount."""
        conn = get_db()
        booking = get_booking_by_id(conn, booking_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        rid = _rider_id_from_session()
        if not (_admin_ok() or (rid and booking.get("rider_id") == rid)):
            return jsonify({"error": "Only the assigned rider can enter the purchase amount."}), 403
        if str(booking.get("service_type") or "").lower() in ("pahatud", "pakuha", "tour_guide", "tour"):
            return jsonify({"error": "Passenger and Tour Guide rides have no purchase amount."}), 400
        if booking.get("status") in ("completed", "cancelled"):
            return jsonify({"error": "This trip is already closed."}), 400
        limited = _throttle("purchase", _client_ip(), 60, 600)
        if limited:
            return limited

        data = request.get_json(silent=True) or {}
        try:
            amount = round(float(data.get("amount")), 2)
        except (TypeError, ValueError):
            return jsonify({"error": "Please enter a valid amount."}), 400
        if amount != amount or amount < 0 or amount > 100000:
            return jsonify({"error": "Amount must be between 0 and 100,000."}), 400

        previous = float(booking.get("purchase_amount") or 0)
        fare = float(booking.get("fare_amount") or 0)
        budget = float(booking.get("estimated_budget") or 0)
        total_due = round(fare + amount, 2)

        conn.execute("UPDATE bookings SET purchase_amount = ? WHERE id = ?", (amount, booking_id))
        note = f"🧾 Purchased items paid by rider: ₱{amount:,.2f} + Delivery fare ₱{fare:,.0f} = Total amount due ₱{total_due:,.2f}"
        if previous > 0 and abs(previous - amount) > 0.001:
            note += f" (updated from ₱{previous:,.2f})"
        if budget > 0 and amount > budget:
            note += f" ⚠️ Exceeds estimated budget of ₱{budget:,.0f}"
        add_booking_message(conn, booking_id, "system", "CCRC", note)
        conn.commit()
        return jsonify({
            "success": True,
            "purchase_amount": amount,
            "fare_amount": fare,
            "total_due": total_due,
        })

    @app.post("/api/bookings/<int:booking_id>/discount")
    def set_booking_fare_discount(booking_id: int):
        """Assigned rider (or admin) applies a passenger fare discount / hangyo (e.g. ₱83 -> ₱80).
        Idempotent against original fare (fare_amount + discount_amount), never allows overcharging."""
        conn = get_db()
        booking = get_booking_by_id(conn, booking_id)
        if not booking:
            return jsonify({"error": "Booking not found."}), 404
        rid = _rider_id_from_session()
        if not (_admin_ok() or (rid and booking.get("rider_id") == rid)):
            return jsonify({"error": "Only the assigned rider can apply a fare discount."}), 403
        if booking.get("status") in ("completed", "cancelled"):
            return jsonify({"error": "This trip is already closed."}), 400
        limited = _throttle("discount", _client_ip(), 60, 600)
        if limited:
            return limited

        data = request.get_json(silent=True) or {}
        cur_fare = float(booking.get("fare_amount") or 0.0)
        cur_disc = float(booking.get("discount_amount") or 0.0)
        original_fare = round(max(0.0, cur_fare + cur_disc), 2)

        raw_final = data.get("final_fare")
        raw_disc = data.get("discount_amount")
        if raw_final is not None and str(raw_final).strip() != "":
            try:
                new_fare = round(float(raw_final), 2)
            except (TypeError, ValueError):
                return jsonify({"error": "Please enter a valid final fare amount."}), 400
            if new_fare != new_fare or new_fare < 0:
                return jsonify({"error": "Final fare cannot be negative."}), 400
            if new_fare > original_fare + 0.001:
                return jsonify({
                    "error": f"Final fare (₱{new_fare:,.0f}) cannot exceed the original fare (₱{original_fare:,.0f})."
                }), 400
            new_discount = round(max(0.0, original_fare - new_fare), 2)
            new_fare = round(max(0.0, original_fare - new_discount), 2)
        elif raw_disc is not None and str(raw_disc).strip() != "":
            try:
                new_discount = round(float(raw_disc), 2)
            except (TypeError, ValueError):
                return jsonify({"error": "Please enter a valid discount amount."}), 400
            if new_discount != new_discount or new_discount < 0:
                return jsonify({"error": "Discount cannot be negative."}), 400
            if new_discount > original_fare + 0.001:
                return jsonify({
                    "error": f"Discount (₱{new_discount:,.0f}) cannot exceed the original fare (₱{original_fare:,.0f})."
                }), 400
            new_fare = round(max(0.0, original_fare - new_discount), 2)
        else:
            return jsonify({"error": "Please provide either final_fare or discount_amount."}), 400

        reason = (data.get("reason") or "").strip()[:100]
        purchase_amt = float(booking.get("purchase_amount") or 0.0)
        total_due = round(new_fare + purchase_amt, 2)

        conn.execute(
            "UPDATE bookings SET fare_amount = ?, discount_amount = ? WHERE id = ?",
            (new_fare, new_discount, booking_id),
        )
        conn.execute(
            "UPDATE transactions SET amount = ? WHERE booking_id = ?",
            (new_fare, booking_id),
        )

        def _fmt_peso(val: float) -> str:
            return f"₱{val:,.0f}" if abs(val - round(val)) < 0.005 else f"₱{val:,.2f}"

        if new_discount > 0:
            note = f"🏷️ Fare discount applied: {_fmt_peso(original_fare)} − {_fmt_peso(new_discount)} = New Fare {_fmt_peso(new_fare)}"
            if reason:
                note += f" ({reason})"
        else:
            note = f"🏷️ Fare discount removed — restored to original fare {_fmt_peso(original_fare)}"
        add_booking_message(conn, booking_id, "system", "CCRC", note)
        conn.commit()
        return jsonify({
            "success": True,
            "original_fare": original_fare,
            "discount_amount": new_discount,
            "fare_amount": new_fare,
            "purchase_amount": purchase_amt,
            "total_due": total_due,
        })

    @app.post("/api/rider/location")
    def stream_rider_location():
        conn = get_db()
        data = request.get_json(silent=True) or {}
        rider_id = _rider_id_from_session()
        if not rider_id:
            return jsonify({"error": "Rider ID required"}), 400

        try:
            lat = float(data.get("lat"))
            lng = float(data.get("lng"))
            speed = float(data.get("speed") or 0.0)
            heading = float(data.get("heading") or 0.0)
            booking_id = int(data.get("booking_id")) if data.get("booking_id") else None
        except (ValueError, TypeError):
            return jsonify({"error": "Invalid coordinates"}), 400

        update_rider_location(conn, int(rider_id), lat, lng, booking_id, speed, heading)
        conn.commit()
        return jsonify({"success": True, "lat": lat, "lng": lng})

    @app.get("/api/rider/transactions")
    def api_rider_transactions():
        conn = get_db()
        rider_id_val = _rider_id_from_session()
        if not rider_id_val:
            return jsonify({"success": False, "error": "Rider ID is required."}), 400
        try:
            r_id = int(rider_id_val)
        except ValueError:
            return jsonify({"success": False, "error": "Invalid Rider ID."}), 400

        txns = get_rider_transactions(conn, r_id, limit=50)
        now_pht_str = get_now_pht().strftime("%Y-%m-%d")
        summary = get_rider_transaction_summary(conn, r_id, now_pht_str)

        return jsonify({
            "success": True,
            "rider_id": r_id,
            "transactions": txns,
            "today_earnings": summary["today_earnings"],
            "all_time_earnings": summary["all_time_earnings"],
            "total_transactions": summary["total_transactions"],
        })

    # -------------------------------------------------------------------------
    # Admin / Club Management Portal
    # -------------------------------------------------------------------------
    @app.post("/api/admin/riders/<int:rider_id>/status")
    def admin_update_rider_status(rider_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 401
        conn = get_db()
        data = request.get_json(silent=True) or {}
        new_status = (data.get("status") or "").strip().lower()
        if new_status not in ("active", "pending", "suspended", "rejected"):
            return jsonify({"error": "Invalid status."}), 400
        conn.execute("UPDATE riders SET status = ? WHERE id = ?", (new_status, rider_id))
        conn.commit()
        return jsonify({"success": True, "status": new_status})

    @app.post("/api/admin/riders/<int:rider_id>/delete")
    def admin_delete_rider(rider_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        success = delete_rider(conn, rider_id)
        if not success:
            return jsonify({"error": "Rider not found or could not be deleted."}), 404
        return jsonify({"success": True, "message": "Rider account permanently deleted."})

    @app.post("/api/admin/riders/<int:rider_id>/reset-password")
    def admin_reset_rider_password(rider_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        data = request.get_json(silent=True) or {}
        new_password = (data.get("new_password") or "").strip()
        if not new_password or len(new_password) < 6:
            return jsonify({"error": "Password must be at least 6 characters."}), 400
        pwd_hash = generate_password_hash(new_password)
        success = update_rider_password(conn, rider_id, pwd_hash)
        if not success:
            return jsonify({"error": "Rider not found."}), 404
        return jsonify({"success": True, "message": "Rider password updated successfully."})

    @app.post("/api/admin/login")
    def admin_login():
        data = request.get_json(silent=True) or {}
        password = str(data.get("password") or "").strip()
        limited = _throttle("admin-login", _client_ip(), 8, 900) or _throttle("admin-login-global", "all", 40, 900)
        if limited:
            return limited
        conn = get_db()
        settings = get_settings(conn)
        pwd_hash = settings.get("admin_password_hash")
        is_valid = False
        if pwd_hash:
            try:
                is_valid = check_password_hash(pwd_hash, password)
            except Exception:
                is_valid = False

        if is_valid:
            session["is_admin"] = True
            session["admin_ts"] = time.time()
            return jsonify({"success": True})
        return jsonify({"error": "Incorrect admin password."}), 401

    @app.post("/api/admin/logout")
    def admin_logout():
        session.pop("is_admin", None)
        return jsonify({"success": True})

    @app.get("/admin")
    def admin_view():
        is_admin_auth = bool(_admin_ok())
        conn = get_db()
        settings = get_settings(conn)

        if not is_admin_auth:
            return render_template(
                "admin.html",
                settings=settings,
                riders=[],
                bookings=[],
                transactions=[],
                customers=[],
                active_sos_alerts=[],
                fin_summary={"total_transactions": 0, "total_revenue": 0.0, "cash_revenue": 0.0, "digital_revenue": 0.0, "total_customers": 0, "verified_customers": 0},
                stats={"total_bookings": 0, "completed": 0, "active_now": 0, "online_riders": 0, "pending_riders": 0, "total_riders": 0, "total_revenue": 0.0, "total_transactions": 0, "verified_customers": 0, "total_customers": 0},
                active_nav="admin",
                is_admin=False,
            )

        riders = conn.execute("SELECT * FROM riders ORDER BY id DESC").fetchall()
        recent_bookings = conn.execute(
            """
            SELECT b.*, r.name AS rider_name, r.bike_model AS rider_bike,
                   COALESCE(c.is_verified, 0) AS customer_verified
            FROM bookings b
            LEFT JOIN riders r ON r.id = b.rider_id
            LEFT JOIN customers c ON b.customer_phone = c.phone
            ORDER BY b.id DESC
            LIMIT 50
            """
        ).fetchall()
        transactions = get_all_transactions(conn, limit=200)
        customers = get_all_customers(conn)
        fin_summary = get_financial_summary(conn)
        booking_counts = get_booking_summary_counts(conn)
        active_sos_alerts = list_sos_alerts(conn, active_only=True, limit=25)

        stats = {
            "total_bookings": booking_counts["total_bookings"],
            "completed": booking_counts["completed"],
            "active_now": booking_counts["active_now"],
            "online_riders": sum(1 for r in riders if r["is_online"] == 1 and r["status"] == "active"),
            "pending_riders": sum(1 for r in riders if r["status"] == "pending"),
            "total_riders": len(riders),
            "total_revenue": fin_summary["total_revenue"],
            "total_transactions": fin_summary["all_transactions"],
            "verified_customers": fin_summary["verified_customers"],
            "total_customers": fin_summary["total_customers"],
        }

        return render_template(
            "admin.html",
            settings=settings,
            riders=[dict(r) for r in riders],
            bookings=[dict(b) for b in recent_bookings],
            transactions=transactions,
            customers=customers,
            active_sos_alerts=active_sos_alerts,
            fin_summary=fin_summary,
            stats=stats,
            active_nav="admin",
            is_admin=True,
        )

    @app.get("/api/admin/sos-alerts")
    def admin_list_sos_alerts():
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        active_only = (request.args.get("active_only", "1").strip().lower() not in ("0", "false", "no"))
        alerts = list_sos_alerts(conn, active_only=active_only, limit=50)
        return jsonify({"success": True, "alerts": alerts})

    @app.post("/api/admin/sos-alerts/<int:alert_id>/resolve")
    def admin_resolve_sos_alert(alert_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        ok = resolve_sos_alert(conn, alert_id, resolved_by="admin")
        if not ok:
            return jsonify({"error": "SOS alert not found."}), 404
        conn.commit()
        return jsonify({"success": True, "resolved_id": alert_id})

    # -------------------------------------------------------------------------
    # Phase 4: Admin Live Operations Map, 1-Click Dispatch & Web Push APIs
    # -------------------------------------------------------------------------
    @app.get("/api/admin/live-ops")
    def admin_live_ops_snapshot():
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        snap = get_admin_live_ops_snapshot(conn)
        snap["push_counts"] = get_push_subscription_counts(conn)
        return jsonify({"success": True, **snap})

    @app.post("/api/admin/bookings/<int:booking_id>/assign")
    def admin_assign_booking(booking_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        data = request.get_json(silent=True) or {}
        try:
            rider_id = int(data.get("rider_id") or 0)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid rider_id."}), 400
        if rider_id <= 0:
            return jsonify({"error": "Please select an active rider to assign."}), 400

        note = (data.get("note") or "").strip()[:160]
        ok, msg, updated_booking = admin_assign_booking_rider(conn, booking_id, rider_id, note=note)
        if not ok or not updated_booking:
            conn.rollback()
            return jsonify({"error": msg}), 400
        conn.commit()

        _notify_push(
            conn,
            title=f"⚡ Dispatch Assigned Trip {updated_booking.get('booking_code', '')}",
            body=f"Pickup: {updated_booking.get('pickup_address', '')} → {updated_booking.get('dropoff_address', '')}",
            url="/rider",
            tag=f"ccrc-assign-{updated_booking.get('booking_code', '')}",
            role="rider",
            rider_id=rider_id,
        )
        _notify_push(
            conn,
            title="🛵 Rider Assigned by CCRC Dispatch!",
            body=f"{updated_booking.get('rider_name') or 'Your rider'} is heading to your pickup now.",
            url=f"/track/{updated_booking.get('booking_code', '')}",
            tag=f"ccrc-acc-{updated_booking.get('booking_code', '')}",
            role="customer",
            customer_phone=updated_booking.get("customer_phone"),
            booking_code=updated_booking.get("booking_code"),
        )
        return jsonify({"success": True, "message": msg, "booking": updated_booking})

    @app.get("/api/push/vapid-public-key")
    def api_get_vapid_public_key():
        conn = get_db()
        cfg = get_or_create_vapid_config(conn)
        return jsonify({
            "success": True,
            "enabled": bool(cfg.get("public_key")),
            "public_key": cfg.get("public_key", ""),
        })

    @app.post("/api/push/subscribe")
    def api_push_subscribe():
        conn = get_db()
        data = request.get_json(silent=True) or {}
        sub = data.get("subscription") if isinstance(data.get("subscription"), dict) else data
        endpoint = (sub.get("endpoint") or "").strip()
        keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
        p256dh = (keys.get("p256dh") or data.get("p256dh") or "").strip()
        auth = (keys.get("auth") or data.get("auth") or "").strip()
        if not endpoint or not endpoint.startswith(("https://", "http://")) or not p256dh or not auth:
            return jsonify({"error": "Invalid push subscription payload."}), 400

        req_role = (data.get("role") or "customer").strip().lower()
        rider_id = None
        customer_phone = ""
        booking_code = (data.get("booking_code") or "").strip().upper()[:32]

        if req_role == "admin":
            if not _admin_ok():
                return jsonify({"error": "Admin login required for admin push alerts."}), 403
        elif req_role == "rider":
            rider_id = _rider_id_from_session()
            if not rider_id:
                return jsonify({"error": "Rider login required for rider push alerts."}), 401
        else:
            req_role = "customer"
            customer_phone = (session.get("customer_phone") or data.get("customer_phone") or "").strip()
            if not booking_code:
                booking_code = (session.get("active_booking_code") or "").strip().upper()

        saved = upsert_push_subscription(
            conn,
            role=req_role,
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            rider_id=rider_id,
            customer_phone=customer_phone,
            booking_code=booking_code,
            user_agent=request.headers.get("User-Agent", ""),
        )
        conn.commit()
        return jsonify({"success": True, "subscription": saved}), 201

    @app.post("/api/push/unsubscribe")
    def api_push_unsubscribe():
        conn = get_db()
        data = request.get_json(silent=True) or {}
        endpoint = (data.get("endpoint") or "").strip()
        if not endpoint:
            return jsonify({"error": "Missing endpoint."}), 400
        deleted = delete_push_subscription(conn, endpoint)
        conn.commit()
        return jsonify({"success": True, "deleted": deleted})

    @app.post("/api/admin/customers/<int:customer_id>/toggle-verify")
    def admin_toggle_customer_verify(customer_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        cust = toggle_customer_verify(conn, customer_id)
        if not cust:
            return jsonify({"error": "Customer not found."}), 404
        conn.commit()
        return jsonify({"success": True, "customer": cust})

    @app.post("/api/admin/customers/<int:customer_id>/delete")
    def admin_delete_customer(customer_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        success = delete_customer(conn, customer_id)
        if not success:
            return jsonify({"error": "Customer not found or could not be deleted."}), 404
        return jsonify({"success": True, "message": "Customer account permanently deleted."})

    @app.post("/api/admin/customers/<int:customer_id>/reset-password")
    def admin_reset_customer_password(customer_id: int):
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        data = request.get_json(silent=True) or {}
        new_password = (data.get("new_password") or "").strip()
        if not new_password or len(new_password) < 6:
            return jsonify({"error": "Password must be at least 6 characters."}), 400
        pwd_hash = generate_password_hash(new_password)
        success = update_customer_password(conn, customer_id, pwd_hash)
        if not success:
            return jsonify({"error": "Customer not found."}), 404
        return jsonify({"success": True, "message": "Customer password updated successfully."})

    @app.get("/api/admin/transactions")
    def admin_get_transactions():
        if not _admin_ok():
            return jsonify({"error": "Admin access required."}), 403
        conn = get_db()
        status_filter = (request.args.get("status") or "").strip()
        txns = get_all_transactions(conn, limit=200, status_filter=status_filter)
        return jsonify({"success": True, "transactions": txns})

    @app.post("/api/admin/settings")
    def admin_save_settings():
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 401
        conn = get_db()
        data = request.get_json(silent=True) or {}
        updates = {}
        numeric_keys = {
            "base_fare", "base_km", "per_km_rate", "min_fare",
            "pabili_service_fee", "pasugo_service_fee", "surprise_service_fee", "queuing_fee",
            "extra_store_fee", "bulky_order_fee", "hinterland_fee", "tour_guide_day_rate",
        }
        for key in (
            "club_name", "tagline", "hotline", "base_fare", "base_km", "per_km_rate", "min_fare",
            "pabili_service_fee", "pasugo_service_fee", "surprise_service_fee", "queuing_fee", "extra_store_fee", "bulky_order_fee", "hinterland_fee",
            "tour_guide_day_rate", "google_drive_webhook_url"
        ):
            if key in data:
                raw_val = str(data[key]).strip()
                if key in numeric_keys:
                    if raw_val == "":
                        continue
                    try:
                        parsed = float(raw_val)
                    except (TypeError, ValueError):
                        return jsonify({"error": f"Invalid numeric value for {key}."}), 400
                    if parsed < 0:
                        return jsonify({"error": f"{key} cannot be negative."}), 400
                updates[key] = raw_val

        if updates:
            update_settings(conn, updates)
            conn.commit()

        safe_settings = {k: v for k, v in get_settings(conn).items() if k != "admin_password_hash"}
        return jsonify({"success": True, "settings": safe_settings})

    @app.get("/api/advisory")
    def api_get_live_advisory():
        conn = get_db()
        settings = get_settings(conn)
        return jsonify({
            "success": True,
            "advisory": _build_advisory_payload(settings),
            "maintenance": _build_maintenance_payload(settings),
        })

    @app.get("/api/maintenance")
    def api_get_maintenance_status():
        conn = get_db()
        settings = get_settings(conn)
        return jsonify({"success": True, "maintenance": _build_maintenance_payload(settings)})

    @app.post("/api/admin/maintenance")
    def admin_toggle_maintenance_mode():
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 403
        conn = get_db()
        prev_settings = get_settings(conn)
        prev_enabled = _build_maintenance_payload(prev_settings)["enabled"]
        data = request.get_json(silent=True) or {}

        raw_enabled = data.get("enabled")
        enabled = bool(raw_enabled) if isinstance(raw_enabled, bool) else str(raw_enabled or "0").strip().lower() in ("1", "true", "yes", "on")
        title = (data.get("title") or prev_settings.get("maintenance_title") or "Scheduled System Maintenance").strip()[:140]
        message = (data.get("message") or prev_settings.get("maintenance_message") or (
            "We are upgrading Camiguin Centric Riders Club for a faster, smoother experience. "
            "New bookings are temporarily paused — ongoing trips continue safely, and we'll be back shortly!"
        )).strip()[:800]
        eta = (data.get("eta") if "eta" in data else prev_settings.get("maintenance_eta", "") or "").strip()[:100]
        contact = (data.get("contact") or prev_settings.get("maintenance_contact") or "0956 459 6949").strip()[:40]
        send_push = bool(data.get("send_push", True))
        updated_label = get_now_pht().strftime("%b %d, %I:%M %p PHT")

        update_settings(conn, {
            "maintenance_enabled": "1" if enabled else "0",
            "maintenance_title": title or "Scheduled System Maintenance",
            "maintenance_message": message,
            "maintenance_eta": eta,
            "maintenance_contact": contact,
            "maintenance_updated_label": updated_label,
        })
        conn.commit()
        maint = _build_maintenance_payload(get_settings(conn))

        active_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM bookings WHERE status IN ('broadcast', 'accepted', 'in_progress')"
        ).fetchone()
        active_trips_count = int((active_row["cnt"] if active_row else 0) or 0)

        push_dispatched = False
        if send_push and (enabled != prev_enabled or bool(data.get("force_push"))):
            push_dispatched = True
            if enabled:
                eta_txt = f" Back online: {maint['eta']}." if maint["eta"] else ""
                body_rider = f"{maint['message']}{eta_txt} Ongoing trips remain active."
                body_cust = f"{maint['message']}{eta_txt}"
                _notify_push(
                    conn,
                    title=f"🛠️ {maint['title']}",
                    body=body_rider,
                    url="/rider",
                    tag="ccrc-maintenance",
                    role="rider",
                )
                _notify_push(
                    conn,
                    title=f"🛠️ {maint['title']}",
                    body=body_cust,
                    url="/",
                    tag="ccrc-maintenance",
                    role="customer",
                )
            else:
                _notify_push(
                    conn,
                    title="✅ CCRC Is Back Online!",
                    body="System upgrade complete! Riders can now accept live bookings again.",
                    url="/rider",
                    tag="ccrc-maintenance",
                    role="rider",
                )
                _notify_push(
                    conn,
                    title="✅ Camiguin Centric Riders Club Is Back Online!",
                    body="System upgrade complete! You can now book rides, errands, surprise deliveries & tours.",
                    url="/",
                    tag="ccrc-maintenance",
                    role="customer",
                )

        return jsonify({
            "success": True,
            "maintenance": maint,
            "active_trips_count": active_trips_count,
            "push_dispatched": push_dispatched,
            "message": (
                "🛠️ Maintenance Mode ENABLED — New bookings are paused (ongoing trips stay active)."
                if enabled
                else "✅ Live Operations RESUMED — Customers can book rides again!"
            ),
        })

    @app.post("/api/admin/advisory")
    def admin_save_advisory():
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 401
        conn = get_db()
        settings = get_settings(conn)
        data = request.get_json(silent=True) or {}

        cat = (data.get("category") or "info").strip().lower()
        if cat not in ("info", "ferry", "weather", "night_fare", "promo", "urgent"):
            cat = "info"
        meta_map = {
            "info": ("📢", "Club Advisory"),
            "ferry": ("⛴️", "Ferry & Port Schedule"),
            "weather": ("🌧️", "Weather & Road Alert"),
            "night_fare": ("🌙", "Night-Fare Notice"),
            "promo": ("🎉", "Club Promo / Update"),
            "urgent": ("🚨", "Urgent Club Notice"),
        }
        icon, label = meta_map[cat]
        title = (data.get("title") or "Camiguin Centric Advisory").strip()[:140]
        message = (data.get("message") or "").strip()[:1000]
        expires_at = (data.get("expires_at") or "").strip()[:40]
        show_customers = "1" if data.get("show_customers") else "0"
        show_riders = "1" if data.get("show_riders") else "0"
        enabled = "1" if (message and (show_customers == "1" or show_riders == "1")) else "0"

        if enabled == "1" and expires_at:
            try:
                exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                if exp_dt.tzinfo is not None:
                    exp_dt = exp_dt.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)
                if get_now_pht() > exp_dt:
                    return jsonify({
                        "error": "Ang Auto-Expire Time kay lapas na (expired). Palihug i-clear kini o pilia ang umaabot nga petsa ug oras sa dili pa mo-broadcast."
                    }), 400
            except Exception:
                return jsonify({"error": "Invalid Auto-Expire Time format."}), 400

        prev_rev = int(settings.get("advisory_revision", 0) or 0)
        next_rev = prev_rev + 1
        updated_label = get_now_pht().strftime("%b %d, %I:%M %p PHT")

        update_settings(conn, {
            "advisory_enabled": enabled,
            "advisory_category": cat,
            "advisory_icon": icon,
            "advisory_label": label,
            "advisory_title": title or "Camiguin Centric Advisory",
            "advisory_message": message,
            "advisory_expires_at": expires_at,
            "advisory_show_customers": show_customers,
            "advisory_show_riders": show_riders,
            "advisory_revision": str(next_rev),
            "advisory_updated_label": updated_label,
        })
        conn.commit()
        adv = _build_advisory_payload(get_settings(conn))
        return jsonify({
            "success": True,
            "advisory": adv,
            "message": "Live Club Advisory broadcasted!" if (adv["show_customers"] or adv["show_riders"]) else "Club Advisory cleared / turned off.",
        })

    @app.get("/api/admin/backup")
    def admin_download_backup():
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 401
        conn = get_db()
        backup_data = export_full_backup(conn)

        import json

        def _json_serial(obj):
            if hasattr(obj, "isoformat"):
                return obj.isoformat()
            if isinstance(obj, (bytes, memoryview)):
                return base64.b64encode(bytes(obj)).decode("ascii")
            return str(obj)

        json_str = json.dumps(backup_data, indent=2, default=_json_serial)
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"ccrc_backup_{timestamp_str}.json"
        resp = Response(json_str, mimetype="application/json")
        resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        return resp

    @app.post("/api/admin/restore")
    def admin_restore_backup():
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 401

        import json

        backup_data = None
        wipe_existing = True

        if "backup_file" in request.files:
            file = request.files["backup_file"]
            if not file or not file.filename:
                return jsonify({"error": "No backup file selected."}), 400
            try:
                content = file.read().decode("utf-8")
                backup_data = json.loads(content)
            except Exception as e:
                return jsonify({"error": f"Invalid backup file: {str(e)}"}), 400
            wipe_val = (request.form.get("wipe_existing") or "true").lower()
            wipe_existing = wipe_val in ("true", "1", "yes")
        else:
            payload = request.get_json(silent=True) or {}
            backup_data = payload.get("backup_data") or payload
            wipe_existing = bool(payload.get("wipe_existing", True))

        if not backup_data or not isinstance(backup_data, dict):
            return jsonify({"error": "Missing or invalid backup data."}), 400

        conn = get_db()
        try:
            result = restore_full_backup(conn, backup_data, wipe_existing=wipe_existing)
            conn.commit()
            return jsonify(result)
        except Exception as e:
            conn.rollback()
            return jsonify({"error": f"Restore failed: {str(e)}"}), 500

    @app.post("/api/admin/reset-launch-data")
    def admin_reset_launch_data():
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 401
        if (rl := _throttle("admin_reset", _client_ip(), 5, 900)):
            return rl

        payload = request.get_json(silent=True) or {}
        confirm_text = (payload.get("confirm_text") or "").strip()
        if confirm_text != "RESET":
            return jsonify({"error": "Please type RESET (all caps) to confirm."}), 400

        admin_pwd = (payload.get("admin_password") or "").strip()
        conn = get_db()
        settings = get_settings(conn)
        stored_hash = settings.get("admin_password_hash") or ""
        if not stored_hash or not admin_pwd or not check_password_hash(stored_hash, admin_pwd):
            return jsonify({"error": "Incorrect admin password. Action aborted."}), 403

        wipe_bookings = bool(payload.get("wipe_bookings", False))
        wipe_customers = bool(payload.get("wipe_customers", False))
        wipe_riders = bool(payload.get("wipe_riders", False))

        if not (wipe_bookings or wipe_customers or wipe_riders):
            return jsonify({"error": "Please select at least one category to clear."}), 400

        try:
            result = reset_launch_data(
                conn,
                wipe_bookings=wipe_bookings,
                wipe_customers=wipe_customers,
                wipe_riders=wipe_riders,
            )
            conn.commit()
            if wipe_bookings:
                session.pop("active_booking_code", None)
            return jsonify(result)
        except Exception as e:
            conn.rollback()
            return jsonify({"error": f"Reset failed: {str(e)}"}), 500

    @app.post("/api/admin/backup/google-drive")
    def admin_upload_backup_google_drive():
        if not _admin_ok():
            return jsonify({"error": "Admin login required."}), 401

        conn = get_db()
        settings = get_settings(conn)
        webhook_url = (settings.get("google_drive_webhook_url") or "").strip()

        backup_data = export_full_backup(conn)

        import json
        import urllib.request

        def _json_serial(obj):
            if hasattr(obj, "isoformat"):
                return obj.isoformat()
            if isinstance(obj, (bytes, memoryview)):
                return base64.b64encode(bytes(obj)).decode("ascii")
            return str(obj)

        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"ccrc_backup_{timestamp_str}.json"

        if not webhook_url:
            return jsonify({
                "configured": False,
                "message": "Google Drive Webhook URL is not configured yet in Settings.",
                "backup_data": backup_data,
                "filename": filename,
            })

        try:
            payload = {
                "filename": filename,
                "timestamp": datetime.now().isoformat(),
                "app": "Camiguin Centric Riders Club",
                "content": json.dumps(backup_data, indent=2, default=_json_serial),
                "summary": backup_data.get("summary", {}),
            }
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                webhook_url,
                data=req_data,
                headers={"Content-Type": "application/json", "User-Agent": "CCRC-Backup-Client/1.0"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp_text = resp.read().decode("utf-8")
                try:
                    resp_json = json.loads(resp_text)
                    file_url = resp_json.get("url") or resp_json.get("file_url") or "https://drive.google.com"
                except Exception:
                    file_url = "https://drive.google.com"

            return jsonify({
                "configured": True,
                "success": True,
                "filename": filename,
                "file_url": file_url,
                "message": f"Malampusong na-upload ang backup ({filename}) sa Google Drive!",
            })
        except Exception as e:
            return jsonify({
                "configured": True,
                "success": False,
                "error": f"Failed to upload to Google Drive webhook: {str(e)}",
                "backup_data": backup_data,
                "filename": filename,
            }), 502

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG") == "1")
