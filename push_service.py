"""VAPID Web Push Notification manager for Camiguin Centric Riders Club.

Generates & persists P-256 ECDSA VAPID keys in the `settings` table under
underscore-prefixed private keys (`_vapid_public_key`, `_vapid_private_pem`)
so they never leak through `get_settings()`. Uses `pywebpush` when installed
and fails gracefully (non-blocking daemon thread) so core booking/dispatch
operations never stall or crash.
"""
from __future__ import annotations

import base64
import json
import os
import threading
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import db as db_mod


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_vapid_keypair() -> tuple[str, str]:
    """Generates a fresh P-256 ECDSA VAPID keypair: (public_key_b64url, private_key_pem)."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    pub_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    return _b64url(pub_bytes), priv_pem


def get_or_create_vapid_config(conn: Any) -> dict[str, str]:
    """Returns active VAPID keys (env vars take precedence over DB-persisted keys)."""
    subject = (os.environ.get("VAPID_SUBJECT") or "mailto:dispatch@camiguincentric.com").strip()
    env_pub = (os.environ.get("VAPID_PUBLIC_KEY") or "").strip()
    env_priv = (os.environ.get("VAPID_PRIVATE_KEY") or "").strip()
    if env_pub and env_priv:
        return {"public_key": env_pub, "private_key": env_priv, "subject": subject}

    rows = conn.execute(
        "SELECT key, value FROM settings WHERE key IN ('_vapid_public_key', '_vapid_private_pem')"
    ).fetchall()
    stored = {r["key"]: r["value"] for r in rows}
    pub = (stored.get("_vapid_public_key") or "").strip()
    priv = (stored.get("_vapid_private_pem") or "").strip()
    if not pub or not priv:
        pub, priv = generate_vapid_keypair()
        db_mod.update_settings(conn, {
            "_vapid_public_key": pub,
            "_vapid_private_pem": priv,
        })
        conn.commit()
    return {"public_key": pub, "private_key": priv, "subject": subject}


def _send_single_push(sub: dict[str, Any], payload_json: str, vapid_cfg: dict[str, str]) -> str:
    """Attempts to deliver one Web Push message. Returns 'sent', 'gone', or 'skipped'."""
    try:
        from pywebpush import webpush, WebPushException  # type: ignore
    except Exception:
        return "skipped"

    endpoint = (sub.get("endpoint") or "").strip()
    p256dh = (sub.get("p256dh") or "").strip()
    auth = (sub.get("auth") or "").strip()
    if not endpoint or not p256dh or not auth:
        return "skipped"

    try:
        webpush(
            subscription_info={
                "endpoint": endpoint,
                "keys": {"p256dh": p256dh, "auth": auth},
            },
            data=payload_json,
            vapid_private_key=vapid_cfg["private_key"],
            vapid_claims={"sub": vapid_cfg["subject"]},
            ttl=180,
            timeout=6,
        )
        return "sent"
    except WebPushException as exc:  # type: ignore
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):
            return "gone"
        return "error"
    except Exception:
        return "error"


def dispatch_web_push_async(
    db_path: str | None,
    subscriptions: list[dict[str, Any]],
    vapid_cfg: dict[str, str],
    title: str,
    body: str,
    url: str = "/",
    tag: str = "ccrc-push",
) -> None:
    """Dispatches Web Push payloads in a daemon thread and prunes expired 404/410 endpoints."""
    if not subscriptions or not vapid_cfg.get("private_key"):
        return
    # Skip external network pushes during automated unit tests
    if os.environ.get("CCRC_DISABLE_PUSH_NETWORK") == "1":
        return

    payload_json = json.dumps({
        "title": title,
        "body": body,
        "url": url,
        "tag": tag,
        "icon": "/static/icons/icon-192.png",
        "badge": "/static/icons/icon-192.png",
    })

    def _worker() -> None:
        gone_endpoints: list[str] = []
        for sub in subscriptions:
            status = _send_single_push(sub, payload_json, vapid_cfg)
            if status == "gone" and sub.get("endpoint"):
                gone_endpoints.append(sub["endpoint"])
        if gone_endpoints:
            try:
                conn = db_mod.get_connection(db_path)
                try:
                    for ep in gone_endpoints:
                        db_mod.delete_push_subscription(conn, ep)
                    conn.commit()
                finally:
                    conn.close()
            except Exception:
                pass

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
