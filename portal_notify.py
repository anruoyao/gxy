"""304 触发时给账号本人发送门户登录链接。"""

import html
import json
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from portal_store import PortalStore, account_key, normalize_phone
from util.EmailService import _send_mail

logger = logging.getLogger(__name__)
CST = timezone(timedelta(hours=8))
_sent = set()


def notify_face_required(phone, checkin_type, display=None, message=""):
    """给门户中该账号绑定的邮箱发送 24 小时有效的登录链接。"""
    secret = os.environ.get("ATTENDANCE_PORTAL_SECRET", "")
    db_path = os.environ.get("ATTENDANCE_PORTAL_DB")
    config_path = os.environ.get("ATTENDANCE_PORTAL_CONFIG")
    origin = (os.environ.get("ATTENDANCE_PORTAL_ORIGIN") or "").rstrip("/")
    phone = normalize_phone(phone)
    if not (secret and db_path and config_path and origin and phone):
        return False

    day = datetime.now(CST).date().isoformat()
    dedup_key = (phone, checkin_type, day)
    if dedup_key in _sent:
        # 本次运行已经成功发过同一账号/类型的识别邮件
        return True

    data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    items = data if isinstance(data, list) else [data]
    config = None
    for item in items:
        candidate = item.get("config") or {}
        if normalize_phone((candidate.get("user") or {}).get("phone")) == phone:
            config = candidate
            break
    if not config:
        logger.info("门户未配置该账号，跳过人脸通知")
        return False

    portal = config.get("portal") or {}
    email = str(portal.get("login_email") or "").strip()
    subject = portal.get("provider_subject") or None
    smtp = config.get("smtp") or {}
    if not email or not smtp.get("enable"):
        return False

    binding = account_key(secret, json.dumps([email, subject], ensure_ascii=False))
    token = secrets.token_urlsafe(32)
    store = PortalStore(db_path)
    store.save_token(token, account_key(secret, phone), binding,
                     int(time.time()) + 86400, reusable=True)
    link = f"{origin}/confirm#{token}"
    masked_phone = f"{phone[:3]}****{phone[-4:]}"
    title = "工学云打卡需要支付宝人脸识别"
    text = (
        f"账号：{masked_phone}\n"
        f"打卡类型：{display or checkin_type}\n"
        f"服务端提示：{message}\n\n"
        "请打开下面的网页链接（24 小时内有效）：\n"
        f"{link}\n\n"
        "进入网页后点击“开始识别”，用本人支付宝完成刷脸。\n"
        "认证完成后不要打开工学云，请返回网页点击“完成认证”。\n"
    )
    html_body = (
        f"<p>账号：{html.escape(masked_phone)}</p>"
        f"<p>打卡类型：{html.escape(str(display or checkin_type))}</p>"
        f"<p>服务端提示：{html.escape(str(message))}</p>"
        f'<p><a href="{html.escape(link, quote=True)}">打开打卡网页（24 小时内有效）</a></p>'
        "<p>进入网页后点击“开始识别”，用本人支付宝完成刷脸。</p>"
        '<p><strong style="color:#b91c1c">认证完成后不要打开工学云</strong>，'
        "请返回网页点击“完成认证”。</p>"
    )
    try:
        _send_mail(title, text, html_body, to_list=[email], smtp_config=smtp, private=True)
        _sent.add(dedup_key)
        return True
    except Exception as exc:
        logger.warning("发送人脸识别通知邮件失败: %s", exc)
        return False
