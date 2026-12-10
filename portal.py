"""Phone-based attendance portal. Start with a production WSGI server behind HTTPS."""

import html
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response, abort, g, redirect, render_template, request, session, url_for

from portal_store import CST_TYPES, PortalStore, account_key, normalize_phone

ROOT = Path(__file__).resolve().parent
CST = timezone(timedelta(hours=8))
STATUSES = {
    "face": "需要支付宝人脸识别", "liveness": "需要活体检测", "captcha": "需要图形验证码",
    "reported": "定时任务报告成功", "confirmed": "已打卡",
    "replace_pending": "补签待确认（需老师/企业导师审核）", "failed": "签到未完成",
}


def create_app(*, secret=None, origin=None, config_path=None, store=None, provider=None, mail=None):
    secret = secret or os.environ["ATTENDANCE_PORTAL_SECRET"]
    origin = (origin or os.environ["ATTENDANCE_PORTAL_ORIGIN"]).rstrip("/")
    parsed_origin = urlsplit(origin)
    local = parsed_origin.hostname in {"localhost", "127.0.0.1", "::1"}
    if (len(secret) < 32 or not parsed_origin.hostname or parsed_origin.path
            or parsed_origin.query or parsed_origin.fragment or parsed_origin.username is not None
            or parsed_origin.password is not None
            or (parsed_origin.scheme != "https" and not (local and parsed_origin.scheme == "http"))):
        raise ValueError("请设置独立随机密钥及有效的 HTTPS 网页地址")
    config_path = Path(config_path or os.environ["ATTENDANCE_PORTAL_CONFIG"])
    store = store or PortalStore(os.environ["ATTENDANCE_PORTAL_DB"])
    adapter = os.environ.get("ATTENDANCE_PORTAL_PROVIDER")
    if provider is None and adapter:
        provider = import_module(adapter).create_provider()
    allowed_hosts = set(os.environ.get("ATTENDANCE_PORTAL_VERIFY_HOSTS", "").lower().split())

    app = Flask(__name__, template_folder=str(ROOT / "templates"))
    app.jinja_env.filters["datetime_cst"] = lambda value: datetime.fromtimestamp(value, CST).strftime("%m-%d %H:%M")
    app.config.update(SECRET_KEY=secret, TRUSTED_HOSTS=[parsed_origin.hostname],
                      SESSION_COOKIE_SECURE=parsed_origin.scheme == "https",
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=2), SESSION_REFRESH_EACH_REQUEST=False,
                      MAX_CONTENT_LENGTH=4096)

    def accounts():
        data = json.loads(config_path.read_text(encoding="utf-8"))
        result = {}
        seen = set()
        emails = set()
        subjects = set()
        for item in data if isinstance(data, list) else [data]:
            config = item["config"]
            if not isinstance(config, dict):
                raise ValueError("打卡账号配置格式无效")
            phone = normalize_phone(config.get("user", {}).get("phone"))
            if not phone:
                continue
            key = account_key(secret, phone)
            if key in seen:
                raise ValueError("打卡配置有重复手机号")
            seen.add(key)
            settings = config.get("portal", {})
            if not isinstance(settings, dict):
                settings = {}
            email = settings.get("login_email", "").strip() if isinstance(settings.get("login_email", ""), str) else ""
            if email and "@" in email and not any(c.isspace() or c in ",;<>" for c in email):
                subject = settings.get("provider_subject") or None
                if email.casefold() in emails or (subject and subject in subjects):
                    raise ValueError("网页账号不能共享登录邮箱或平台主体")
                emails.add(email.casefold())
                if subject:
                    subjects.add(subject)
                try:
                    account_index = int(settings.get("account_index"))
                except (TypeError, ValueError):
                    account_index = None
                result[key] = (phone, email, config.get("smtp", {}), subject, account_index)
        return result

    def binding(account):
        return account_key(secret, json.dumps([account[1], account[3]], ensure_ascii=False))

    def current_account():
        key = session.get("account")
        account = accounts().get(key) if key else None
        if account and session.get("binding") == binding(account):
            return key, account
        return None, None

    def csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    @app.before_request
    def check_post():
        g.nonce = secrets.token_urlsafe(24)
        if request.method == "POST":
            supplied = request.form.get("csrf", "")
            if (request.headers.get("Origin") not in {None, "null", origin}
                    or not session.get("csrf") or not supplied.isascii()
                    or not secrets.compare_digest(session["csrf"], supplied)):
                abort(403)

    @app.after_request
    def secure(response):
        response.headers.update({
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (f"default-src 'none'; img-src 'self'; script-src 'nonce-{g.nonce}'; "
                                        f"style-src 'nonce-{g.nonce}'; frame-ancestors 'none'; "
                                        "base-uri 'none'; form-action 'self'"),
        })
        return response

    def send_link(email, smtp, link):
        if mail is not None:
            return mail(email, smtp, link)
        from util.EmailService import _send_mail
        if smtp and smtp.get("enable"):
            return _send_mail("工学云打卡网页登录", f"请在 15 分钟内打开此链接并确认登录：\n{link}",
                              f'<p>请在 15 分钟内<a href="{html.escape(link, quote=True)}">确认登录</a>。</p>',
                              to_list=[email], smtp_config=smtp, private=True)
        return False

    def run_portal_face(action, task_id, account_index):
        import subprocess
        import sys
        try:
            proc = subprocess.run(
                [sys.executable, str(ROOT / "portal_face.py"), action, str(task_id), str(account_index)],
                capture_output=True, text=True, timeout=30, cwd=str(ROOT),
            )
            lines = [line for line in proc.stdout.splitlines() if line.strip()]
            return json.loads(lines[-1]) if lines else {"ok": False, "reason": "internal"}
        except Exception:
            app.logger.warning("调用刷脸补卡子进程失败")
            return {"ok": False, "reason": "internal"}

    @app.get("/")
    def index():
        key, account = current_account()
        rows = store.rows(key) if account else []
        messages = {"sent": "若账号已开通，请查收本人邮箱中的登录链接。",
                    "pending": "平台尚未确认刷脸完成，请在支付宝或工学云 App 中继续。",
                    "app": "请在工学云 App 中完成本人验证和签到。",
                    "unavailable": "暂时无法核对，请稍后刷新或在工学云 App 内查看。",
                    "verified": "平台已确认人脸验证通过，但尚未查到签到记录。请在工学云 App 中完成签到后返回核对。",
                    "missing": "平台暂未查到本次签到记录。",
                    "expired": "请先开始识别；如果原链接已过期，请重新生成。",
                    "face_ready": "已生成支付宝验证链接，请用本人支付宝完成异地刷脸，然后点击“完成认证”。",
                    "confirmed": "服务器已完成本次打卡。",
                    "replace_pending": "已提交补签申请，需要老师/企业导师在工学云补签审核中确认。",
                    "face_failed": "服务器提交失败，请稍后重试或联系管理员。",
                    "not_verified": "平台尚未确认刷脸完成，请完成后再点一次。"}
        return render_template("attendance.html", csrf=csrf(), account=account,
                               rows=rows, labels=CST_TYPES,
                               statuses={**STATUSES, "pending": "等待平台确认", "unavailable": "暂时无法核实"},
                               today=datetime.now(CST).date().isoformat(), now_ts=int(time.time()),
                               messages=messages, provider_enabled=bool(provider and account and account[3]),
                               viewer_binding=binding(account) if account else None,
                               notice=request.args.get("notice"))

    @app.post("/login")
    def login():
        try:
            account_map = accounts()
        except Exception:
            app.logger.warning("门户账号绑定配置不可用")
            account_map = {}
        phone = normalize_phone(request.form.get("phone"))
        remote = account_key(secret, request.remote_addr or "unknown")
        if phone and store.limit(f"ip:{remote}", 15, 900):
            key = account_key(secret, phone)
            if store.limit(f"phone:{key}", 3, 900):
                account = account_map.get(key)
                if account:
                    token = secrets.token_urlsafe(32)
                    store.save_token(token, key, binding(account), int(time.time()) + 900)
                    try:
                        send_link(account[1], account[2], f"{origin}/confirm#{token}")
                    except Exception:
                        app.logger.warning("登录链接邮件发送失败")
        return redirect(url_for("index", notice="sent"), code=303)

    @app.route("/confirm", methods=["GET", "POST"])
    def confirm():
        if request.method == "GET":
            return render_template("attendance.html", confirm=True, csrf=csrf())
        token = request.form.get("token", "")
        row = store.consume_token(token) if len(token) == 43 else None
        try:
            account = accounts().get(row["account"]) if row else None
        except Exception:
            account = None
        if not account or row["binding"] != binding(account):
            return render_template("attendance.html", confirm=True, csrf=csrf(), invalid=True), 400
        session.clear()
        session.permanent = True
        session.update(account=row["account"], binding=row["binding"])
        return redirect(url_for("index"), code=303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    def valid_url(url):
        if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url) or "\\" in url:
            return False
        parsed = urlsplit(url)
        try:
            port = parsed.port
        except ValueError:
            return False
        if parsed.username is not None or parsed.password is not None or parsed.fragment:
            return False
        if parsed.scheme == "alipays":
            return parsed.netloc == "platformapi" and parsed.path == "/startapp" and port is None
        return (parsed.scheme == "https" and parsed.hostname in allowed_hosts and port in (None, 443)
                and parsed.path.startswith("/") and parsed.netloc.lower() in {parsed.hostname, f"{parsed.hostname}:443"})

    @app.post("/tasks/<int:task_id>/<action>")
    def task_action(task_id, action):
        key, account = current_account()
        if not account:
            abort(401)
        task = store.rows(key, task_id)
        if task is None or action not in {"start", "complete"}:
            abort(404)
        if not provider or not account[3]:
            return redirect(url_for("index", notice="app"), code=303)
        if not store.limit(f"task:{key}:{task_id}:{action}", 8, 60):
            abort(429)
        subject = account[3]
        if not task["plan"]:
            return redirect(url_for("index", notice="unavailable"), code=303)
        current_day = task["day"] == datetime.now(CST).date().isoformat()
        now = int(time.time())
        viewer_binding = binding(account)
        active = task["challenge"] and task["binding"] == viewer_binding and (task["expires"] or 0) > now
        payload = {name: task[name] for name in ("id", "day", "kind", "plan")}
        if active:
            payload["challenge"] = task["challenge"]
        notice = None
        try:
            if action == "start" and task["status"] == "face" and current_day:
                if not active:
                    challenge, url, expires = provider.start(subject, payload)
                    if not isinstance(challenge, str) or not challenge or not now < expires <= now + 3600 or not valid_url(url):
                        raise ValueError("核验链接不可用")
                    if not store.update_challenge(task, challenge, url, expires, viewer_binding):
                        raise ValueError("签到任务状态已变化")
            elif action == "start":
                notice = "app"
            elif action == "complete" and task["status"] != "confirmed":
                confirmed = provider.record(subject, payload)
                if confirmed is True:
                    store.transition(task, "confirmed")
                elif confirmed is not False:
                    notice = "unavailable"
                elif task["status"] != "face":
                    notice = "missing"
                elif not current_day:
                    notice = "app"
                elif not active:
                    notice = "expired"
                else:
                    verified = provider.verified(subject, payload)
                    notice = "verified" if verified is True else "pending" if verified is False else "unavailable"
        except Exception:
            app.logger.warning("核验或签到确认请求失败")
            notice = "unavailable"
        return redirect(url_for("index", notice=notice), code=303)

    @app.get("/tasks/<int:task_id>/qr")
    def task_qr(task_id):
        key, account = current_account()
        if not account:
            abort(401)
        task = store.rows(key, task_id)
        now = int(time.time())
        if (task is None or not task["url"] or task["binding"] != binding(account)
                or (task["expires"] or 0) <= now):
            abort(404)
        try:
            import io
            import qrcode
            image = qrcode.make(task["url"])
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            return Response(buffer.getvalue(), mimetype="image/png")
        except Exception:
            app.logger.warning("生成支付宝验证二维码失败")
            abort(500)

    @app.post("/tasks/<int:task_id>/face-start")
    def face_start(task_id):
        key, account = current_account()
        if not account:
            abort(401)
        task = store.rows(key, task_id)
        today = datetime.now(CST).date().isoformat()
        if (task is None or task["status"] != "face" or task["day"] != today
                or not task["request_data"]):
            return redirect(url_for("index", notice="unavailable"), code=303)
        if account[4] is None:
            return redirect(url_for("index", notice="unavailable"), code=303)
        if not store.limit(f"face:{key}:{task_id}:start", 8, 60):
            abort(429)
        result = run_portal_face("start", task_id, account[4])
        if not result.get("ok"):
            app.logger.warning("生成刷脸链接失败: reason=%s message=%s",
                               result.get("reason"), str(result.get("message") or "")[:200])
        notice = "face_ready" if result.get("ok") else "unavailable"
        return redirect(url_for("index", notice=notice), code=303)

    @app.post("/tasks/<int:task_id>/face-complete")
    def face_complete(task_id):
        key, account = current_account()
        if not account:
            abort(401)
        task = store.rows(key, task_id)
        today = datetime.now(CST).date().isoformat()
        if (task is None or task["status"] != "face" or task["day"] != today
                or not task["request_data"]):
            return redirect(url_for("index", notice="unavailable"), code=303)
        if not task["challenge"]:
            return redirect(url_for("index", notice="expired"), code=303)
        if not task["expires"] or task["expires"] <= int(time.time()):
            return redirect(url_for("index", notice="expired"), code=303)
        if account[4] is None:
            return redirect(url_for("index", notice="unavailable"), code=303)
        if not store.limit(f"face:{key}:{task_id}:complete", 8, 60):
            abort(429)
        result = run_portal_face("submit", task_id, account[4])
        if not result.get("ok"):
            app.logger.warning("刷脸补卡失败: reason=%s message=%s",
                               result.get("reason"), str(result.get("message") or "")[:200])
        if result.get("ok"):
            notice = "replace_pending" if result.get("status") == "replace_pending" else "confirmed"
        elif result.get("reason") == "not_verified":
            notice = "not_verified"
        else:
            notice = "face_failed"
        return redirect(url_for("index", notice=notice), code=303)

    return app
