"""Publish actual scheduler results without exposing account credentials."""

import json
import logging
import os
from datetime import datetime

from portal_store import CST, PortalStore, account_key, normalize_phone

logger = logging.getLogger(__name__)


def observe(phone, plan, checkin, result, day=None, *, portal_meta=None, user_index=None):
    secret = os.environ.get("ATTENDANCE_PORTAL_SECRET", "")
    path = os.environ.get("ATTENDANCE_PORTAL_DB")
    phone = normalize_phone(phone)
    if not path or len(secret) < 32 or not phone or not plan:
        return

    verification = {"304": "face", "303": "liveness", "302": "captcha"}
    status = verification.get(str(result.get("verification_type")), "failed")
    if result.get("success"):
        status = "reported"
    meta = portal_meta or {}
    request_data = meta.get("request_data")
    logger.info(
        "门户状态同步: status=%s attendance_id=%s request_data=%s",
        status, bool(meta.get("attendance_id")), bool(request_data),
    )
    PortalStore(path).record_attempt(
        account_key(secret, phone),
        day or datetime.now(CST).date().isoformat(),
        checkin["type"],
        str(plan),
        status,
        attendance_id=meta.get("attendance_id"),
        certify_id=meta.get("certify_id"),
        request_data=json.dumps(request_data, ensure_ascii=False) if request_data else None,
        account_index=user_index,
    )
