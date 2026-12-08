"""服务器端支付宝安心卡刷脸与补卡 CLI。

由网页进程以子进程方式调用，避免在 Web 进程里复用全局账号状态。
用法: python portal_face.py start|submit <task_id> <account_index>
"""

import json
import os
import sys
import time
from pathlib import Path

from manager.ConfigManager import ConfigManager
from manager.PlanInfoManager import PlanInfoManager
from manager.UserInfoManager import UserInfoManager
from portal_store import PortalStore, account_key
from util.ApiService import ApiService


def _account(account_index):
    config_path = os.environ.get("ATTENDANCE_PORTAL_CONFIG")
    secret = os.environ.get("ATTENDANCE_PORTAL_SECRET", "")
    if not config_path or len(secret) < 32:
        return None
    data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    items = data if isinstance(data, list) else [data]
    for item in items:
        config = item.get("config") or {}
        portal = config.get("portal") or {}
        if portal.get("account_index") != account_index:
            continue
        phone = str((config.get("user") or {}).get("phone") or "")
        email = portal.get("login_email") or ""
        subject = portal.get("provider_subject") or None
        binding = account_key(secret, json.dumps([email, subject], ensure_ascii=False))
        return phone, binding
    return None


def _store_task(store, phone, task_id):
    secret = os.environ.get("ATTENDANCE_PORTAL_SECRET", "")
    key = account_key(secret, phone)
    task = store.rows(key, task_id)
    if task is None or task["account"] != key:
        return None
    return task


def _record_state(api, day, kind):
    try:
        for record in api.get_checkin_info():
            if str(record.get("createTime", "")).startswith(day) and record.get("type") == kind:
                return record.get("state")
    except Exception:
        return None
    return None


def _fail(reason, message=""):
    print(json.dumps({"ok": False, "reason": reason, "message": message}, ensure_ascii=False))
    return 1


def main():
    if len(sys.argv) != 4:
        return _fail("usage")
    action, task_id, account_index = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    if action not in {"start", "submit"}:
        return _fail("usage")

    db_path = os.environ.get("ATTENDANCE_PORTAL_DB")
    if not db_path:
        return _fail("db_missing")
    account = _account(account_index)
    if not account:
        return _fail("account_missing")
    phone, binding = account

    store = PortalStore(db_path)
    task = _store_task(store, phone, task_id)
    if task is None or task["status"] != "face":
        return _fail("task_missing")
    if not task["request_data"]:
        return _fail("task_incomplete")

    ConfigManager.set_current_user(account_index)
    UserInfoManager.set_current_user(account_index)
    PlanInfoManager.set_current_user(account_index)
    if not UserInfoManager.get_token():
        return _fail("token_missing")

    try:
        api = ApiService()
        if action == "start":
            response = api.create_alipay_register()
            payload = response.get("data") or {}
            out_register_no = payload.get("outRegisterNo")
            register_url = payload.get("registerUrl")
            if response.get("code") != 200 or not out_register_no or not register_url:
                return _fail("create_failed", str(response.get("msg") or ""))
            expires = int(time.time()) + 600
            if not store.set_face_link(task, out_register_no, register_url, expires, binding):
                return _fail("stale")
            print(json.dumps({"ok": True}, ensure_ascii=False))
            return 0

        out_register_no = task["challenge"]
        if not out_register_no:
            return _fail("not_started")
        query = api.query_alipay_register(out_register_no)
        if query.get("code") != 200:
            return _fail("not_verified", str(query.get("msg") or ""))
        request_data = json.loads(task["request_data"])
        result = api.submit_face_clock_in(
            request_data,
            out_register_no,
            task["certify_id"],
        )
        if not result.get("result"):
            reason = "not_verified" if result.get("verification_type") == "304" else "submit_failed"
            return _fail(reason, str(result.get("message") or ""))
        state = _record_state(api, task["day"], task["kind"])
        status = "replace_pending" if state == "APPLYINT" else "confirmed"
        if not store.transition(task, status):
            return _fail("stale")
        print(json.dumps({"ok": True, "status": status}, ensure_ascii=False))
        return 0
    except Exception as exc:
        return _fail("internal", str(exc)[:200])


if __name__ == "__main__":
    sys.exit(main())
