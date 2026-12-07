"""Publish actual scheduler results without exposing account credentials."""

import os
from datetime import datetime

from portal_store import CST, PortalStore, account_key, normalize_phone


def observe(phone, plan, checkin, result, day=None):
    secret = os.environ.get("ATTENDANCE_PORTAL_SECRET", "")
    path = os.environ.get("ATTENDANCE_PORTAL_DB")
    phone = normalize_phone(phone)
    if not path or len(secret) < 32 or not phone or not plan:
        return

    verification = {"304": "face", "303": "liveness", "302": "captcha"}
    status = verification.get(str(result.get("verification_type")), "failed")
    if result.get("success"):
        status = "reported"
    PortalStore(path).record_attempt(account_key(secret, phone), day or datetime.now(CST).date().isoformat(),
                                     checkin["type"], str(plan), status)
