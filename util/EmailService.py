import html as html_lib
import logging
import smtplib
import ssl
from datetime import datetime, timezone, timedelta
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

from manager.ConfigManager import ConfigManager
from manager.PlanInfoManager import PlanInfoManager
from manager.UserInfoManager import UserInfoManager
from util.HelperFunctions import desensitize_phone

logger = logging.getLogger(__name__)

# 中国标准时间 (UTC+8)
CST = timezone(timedelta(hours=8))

# 邮件正文第一行署名
SENDER_SIGN = "布卡"

# 管理员邮箱（可通过 config.json 的 smtp.admin 覆盖）
ADMIN_EMAIL = "2195299055@qq.com"

# 本次运行已发送过的人脸验证告警，避免重复发送
_verification_alert_sent: set[str] = set()

# ======================
# 邮件样式常量
# ======================
_FONT = "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',Arial,sans-serif"
_COLOR_TEXT = "#1f2a3a"
_COLOR_MUTED = "#7b8798"
_COLOR_LINE = "#eef1f6"
_COLOR_TITLE = "#13233b"


def _now_str() -> str:
    """当前北京时间字符串"""
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")


def _account_info() -> dict[str, str]:
    """从缓存中提取当前账号的姓名、学校、班级、进行中的实习等信息"""
    org = UserInfoManager.get("orgJson", default={}) or {}
    phone = ConfigManager.get("user", "phone", default="") or ""
    info = {
        "name": UserInfoManager.get("nikeName") or org.get("userName") or "",
        "phone": desensitize_phone(phone) if phone else "",
        "school": org.get("schoolName") or "",
        "department": org.get("depName") or "",
        "major": org.get("majorName") or "",
        "className": org.get("className") or "",
        "studentNumber": org.get("studentNumber") or "",
        "planName": PlanInfoManager.get("planName") or "",
    }
    return {k: (str(v) if v else "—") for k, v in info.items()}


def _rows_html(rows: list[tuple[str, str]]) -> str:
    """生成键值对表格行（邮件客户端兼容的 table 布局）"""
    cells = []
    for label, value in rows:
        cells.append(
            "<tr>"
            f'<td style="padding:9px 0;width:92px;font-size:13px;color:{_COLOR_MUTED};'
            f'vertical-align:top;white-space:nowrap;">{html_lib.escape(label)}</td>'
            f'<td style="padding:9px 0;font-size:13px;color:{_COLOR_TEXT};'
            f'line-height:1.65;word-break:break-all;">{html_lib.escape(str(value))}</td>'
            "</tr>"
        )
    return "".join(cells)


def _section(title: str, rows_html: str, top_padding: str = "22px") -> str:
    """生成带小标题的信息区块"""
    return (
        f'<tr><td style="padding:{top_padding} 32px 0 32px;">'
        f'<div style="font-size:13px;font-weight:700;color:{_COLOR_TITLE};">{html_lib.escape(title)}</div>'
        f'<div style="margin-top:6px;height:2px;width:28px;background:#dbe3ee;'
        f'font-size:0;line-height:0;">&nbsp;</div>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="margin-top:4px;">{rows_html}</table>'
        "</td></tr>"
    )


def _build_html(title: str, subtitle: str, success: bool, account_rows: str,
                detail_sections: str, footer_time: str,
                badge_text: str | None = None,
                accent: str | None = None,
                badge_bg: str | None = None) -> str:
    """生成通知邮件 HTML"""
    accent = accent or ("#15803d" if success else "#b91c1c")
    badge_bg = badge_bg or ("#e9f7ef" if success else "#fdeaea")
    badge_text = badge_text or ("打卡成功" if success else "打卡失败")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html_lib.escape(title)}</title>
</head>
<body style="margin:0;padding:0;background:#eef2f7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#eef2f7;">
  <tr>
    <td align="center" style="padding:28px 12px;">
      <table role="presentation" width="640" cellpadding="0" cellspacing="0" border="0"
             style="width:100%;max-width:640px;background:#ffffff;border-radius:14px;overflow:hidden;
                    box-shadow:0 8px 28px rgba(19,35,59,0.10);font-family:{_FONT};">
        <tr><td style="height:4px;background:{accent};font-size:0;line-height:0;">&nbsp;</td></tr>
        <tr><td style="padding:16px 32px 0 32px;font-size:14px;font-weight:600;color:#5b6b82;letter-spacing:0.5px;">发件： {SENDER_SIGN}</td></tr>
        <tr>
          <td style="padding:12px 32px 22px 32px;border-bottom:1px solid {_COLOR_LINE};">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td style="vertical-align:middle;">
                  <div style="font-size:12px;color:{_COLOR_MUTED};letter-spacing:1px;">工学云自动打卡</div>
                  <div style="margin-top:6px;font-size:21px;font-weight:700;color:{_COLOR_TITLE};">{html_lib.escape(title)}</div>
                  <div style="margin-top:6px;font-size:13px;color:{_COLOR_MUTED};">{html_lib.escape(subtitle)}</div>
                </td>
                <td align="right" style="vertical-align:middle;white-space:nowrap;">
                  <span style="display:inline-block;padding:6px 14px;border-radius:999px;background:{badge_bg};
                               color:{accent};font-size:13px;font-weight:600;">{badge_text}</span>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        {_section("账号信息", account_rows)}
        {detail_sections}
        <tr>
          <td style="padding:20px 32px 26px 32px;background:#fafbfd;border-top:1px solid {_COLOR_LINE};">
            <div style="font-size:12px;color:#94a0b2;">发送时间：{footer_time}（北京时间）</div>
            <div style="margin-top:4px;font-size:12px;color:#94a0b2;">本邮件由工学云自动打卡系统生成，请勿直接回复。</div>
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>
</body>
</html>"""


def _build_text(title: str, subtitle: str, account: dict[str, str],
                details: list[tuple[str, str]], footer_time: str) -> str:
    """生成纯文本兜底内容"""
    lines = [
        f"发件： {SENDER_SIGN}",
        "",
        title,
        subtitle,
        "",
        "【账号信息】",
    ]
    for label, value in [
        ("姓名", account["name"]),
        ("手机号", account["phone"]),
        ("学校", account["school"]),
        ("院系", account["department"]),
        ("专业", account["major"]),
        ("班级", account["className"]),
        ("学号", account["studentNumber"]),
        ("当前实习", account["planName"]),
    ]:
        lines.append(f"{label}：{value}")
    lines.extend(["", "【打卡信息】"])
    for label, value in details:
        lines.append(f"{label}：{value}")
    lines.extend(["", f"发送时间：{footer_time}（北京时间）", "本邮件由工学云自动打卡系统生成，请勿直接回复。"])
    return "\n".join(lines)


def _dedup_recipients(recipients) -> list[str]:
    """收件人去重并过滤空值"""
    if isinstance(recipients, str):
        recipients = [recipients]
    result = []
    seen = set()
    for item in recipients or []:
        email = str(item).strip()
        if not email or email in seen:
            continue
        seen.add(email)
        result.append(email)
    return result


def _get_admin_email() -> str:
    """管理员邮箱，支持 smtp.admin 覆盖"""
    return ConfigManager.get("smtp", "admin", default=ADMIN_EMAIL) or ADMIN_EMAIL


def _send_mail(title: str, text_body: str, html_body: str,
               to_list: list[str] | None = None,
               smtp_config: dict | None = None,
               private: bool = False) -> bool:
    """发送邮件；private 模式只允许指定一个收件人且不记录地址。"""
    if private:
        smtp_config = smtp_config or {}
        recipients = _dedup_recipients(to_list)
        if len(recipients) != 1:
            logger.warning("私密邮件必须指定唯一收件人")
            return False
    else:
        smtp_config = smtp_config or ConfigManager.get("smtp", default={})
        recipients = _dedup_recipients(to_list if to_list is not None else smtp_config.get("to", []))

    if not smtp_config.get("enable", False):
        logger.info("SMTP 未启用，跳过邮件发送")
        return False

    host = smtp_config.get("host")
    port = smtp_config.get("port", 465)
    username = smtp_config.get("username")
    password = smtp_config.get("password")
    from_name = smtp_config.get("from", "工学云打卡通知")
    if not host or not username or not password:
        logger.warning("SMTP 配置不完整，跳过邮件发送")
        return False

    if not recipients:
        logger.warning("未配置收件人邮箱，跳过邮件发送")
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = formataddr((str(Header(from_name, "utf-8")), username))
        msg["To"] = ", ".join(recipients)
        msg["Subject"] = Header(title, "utf-8")

        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        context = ssl.create_default_context() if private else None
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=10, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=10)
            server.starttls(context=context)

        server.login(username, password)
        server.sendmail(username, recipients, msg.as_string())
        server.quit()

        logger.info("私密登录邮件发送成功" if private else f"邮件发送成功，收件人: {recipients}")
        return True

    except Exception as e:
        logger.error("私密登录邮件发送失败" if private else f"邮件发送失败: {e}")
        return False


def send_email_notification(title: str, content: str) -> bool:
    """
    发送通用通知邮件（用于任务汇总等）。

    Args:
        title (str): 邮件标题。
        content (str): 邮件正文（纯文本，支持换行）。

    Returns:
        bool: 发送成功返回 True，否则返回 False。
    """
    footer_time = _now_str()
    account = _account_info()
    details = []
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        for sep in ("：", ":"):
            if sep in line:
                label, value = line.split(sep, 1)
                details.append((label.strip(), value.strip() or "—"))
                break
        else:
            details.append(("说明", line))

    html_body = _build_html(
        title=title,
        subtitle="工学云自动打卡 · 任务汇总",
        success=True,
        account_rows=_rows_html([
            ("姓名", account["name"]),
            ("手机号", account["phone"]),
            ("学校", account["school"]),
            ("班级", account["className"]),
        ]),
        detail_sections=_section("执行结果", _rows_html(details), top_padding="8px"),
        footer_time=footer_time,
    )
    text_body = _build_text(
        title=title,
        subtitle="工学云自动打卡 · 任务汇总",
        account=account,
        details=details,
        footer_time=footer_time,
    )
    return _send_mail(title, text_body, html_body)


def send_clockin_notification(phone: str, location: str, checkin_type: str,
                              success: bool, message: str = "") -> bool:
    """
    发送打卡通知邮件（含账号信息、打卡信息，手机号自动脱敏）。

    Args:
        phone (str): 手机号（将自动脱敏）。
        location (str): 打卡地点。
        checkin_type (str): 打卡类型（上班/下班/休息）。
        success (bool): 是否打卡成功。
        message (str): 附加消息。

    Returns:
        bool: 发送成功返回 True，否则返回 False。
    """
    footer_time = _now_str()
    account = _account_info()
    account["phone"] = desensitize_phone(phone) if phone else account["phone"]

    title = f"{checkin_type}打卡{'成功' if success else '失败'}"
    subtitle = " · ".join(
        part for part in [account["name"], account["school"], footer_time] if part and part != "—"
    )

    details = [
        ("打卡类型", checkin_type),
        ("打卡时间", footer_time),
        ("打卡地点", location or "—"),
        ("打卡结果", "成功" if success else "失败"),
    ]
    if message:
        details.append(("说明", message))

    account_rows = _rows_html([
        ("姓名", account["name"]),
        ("手机号", account["phone"]),
        ("学校", account["school"]),
        ("院系", account["department"]),
        ("专业", account["major"]),
        ("班级", account["className"]),
        ("学号", account["studentNumber"]),
        ("当前实习", account["planName"]),
    ])
    html_body = _build_html(
        title=title,
        subtitle=subtitle,
        success=success,
        account_rows=account_rows,
        detail_sections=_section("打卡信息", _rows_html(details), top_padding="8px"),
        footer_time=footer_time,
    )
    text_body = _build_text(title, subtitle, account, details, footer_time)

    subject = f"【工学云打卡】{account['name']} · {title} · {footer_time[5:16]}"
    return _send_mail(subject, text_body, html_body)


def _extract_verification_fields(data) -> list[tuple[str, str]]:
    """从接口响应中提取人脸/活体验证相关字段"""
    wanted_keys = {
        "certifyid", "outregisterno", "certifyurl", "faceurl",
        "verifyurl", "redirecturl", "url",
    }
    found: list[tuple[str, str]] = []

    def walk(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                lower_key = str(key).lower()
                if lower_key in wanted_keys and value not in (None, "", [], {}):
                    text_value = str(value)
                    # 通用 url 字段只保留真正的链接，避免误报
                    if lower_key == "url" and not text_value.lower().startswith(("http://", "https://")):
                        continue
                    found.append((str(key), text_value))
                walk(value)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(data)

    result: list[tuple[str, str]] = []
    seen = set()
    for key, value in found:
        dedup_key = (key.lower(), value)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        result.append((key, value))
    return result


def send_verification_alert(phone: str, checkin_type: str, message: str = "",
                            response_data=None, location: str = "",
                            portal_email_sent: bool = False) -> bool:
    """
    发送人脸/活体验证告警邮件。

    触发场景：
    - 打卡接口返回 msg=303（活体检测）
    - 打卡接口返回 msg=304（支付宝人脸认证）
    - 302 验证码重试后仍未通过

    Args:
        phone (str): 手机号（自动脱敏）。
        checkin_type (str): 打卡类型。
        message (str): 服务端返回消息。
        response_data: 接口原始响应，用于提取 certifyId/outRegisterNo/URL。
        location (str): 打卡地点。
        portal_email_sent (bool): 是否已发送包含门户登录链接的打卡识别邮件。

    Returns:
        bool: 发送成功返回 True，否则返回 False。
    """
    footer_time = _now_str()
    account = _account_info()
    account["phone"] = desensitize_phone(phone) if phone else account["phone"]

    fields = _extract_verification_fields(response_data)
    dedup_key = (
        f"{account['phone']}|{checkin_type}|"
        f"{datetime.now(CST).strftime('%Y-%m-%d')}|{message}|{fields}"
    )
    if dedup_key in _verification_alert_sent:
        logger.info("本次运行已发送过相同的人脸验证告警，跳过")
        return False
    _verification_alert_sent.add(dedup_key)

    details = [
        ("打卡类型", checkin_type or "—"),
        ("打卡时间", footer_time),
        ("打卡地点", location or "—"),
        ("服务端返回", message or "—"),
    ]
    if fields:
        details.extend(fields)
    else:
        details.append((
            "验证信息",
            "服务端未返回 certifyId/URL，请查看另一封支付宝人脸识别邮件"
            if portal_email_sent else
            "服务端未返回 certifyId/URL，请打开 App 查看",
        ))
    details.append((
        "处理建议",
        "请查看另一封“工学云打卡需要支付宝人脸识别”邮件，在邮件中打开链接完成认证；"
        "认证完成后服务器会提交本次打卡。"
        if portal_email_sent else
        "请尽快在手机 App 完成人脸验证，验证后重新执行打卡；若上方有验证链接，可尝试在异地手机打开。",
    ))

    subtitle = " · ".join(
        part for part in [account["name"], account["school"], footer_time] if part and part != "—"
    )
    account_rows = _rows_html([
        ("姓名", account["name"]),
        ("手机号", account["phone"]),
        ("学校", account["school"]),
        ("班级", account["className"]),
        ("当前实习", account["planName"]),
    ])
    html_body = _build_html(
        title="需要人脸验证",
        subtitle=subtitle,
        success=False,
        account_rows=account_rows,
        detail_sections=_section("验证信息", _rows_html(details), top_padding="8px"),
        footer_time=footer_time,
        badge_text="需要验证",
        accent="#b45309",
        badge_bg="#fef3c7",
    )
    text_body = _build_text("需要人脸验证", subtitle, account, details, footer_time)

    smtp_config = ConfigManager.get("smtp", default={}) or {}
    recipients = _dedup_recipients([_get_admin_email()] + list(smtp_config.get("to", []) or []))
    subject = f"【工学云打卡】需要人脸验证 · {account['name']} · {footer_time[5:16]}"
    return _send_mail(subject, text_body, html_body, to_list=recipients)


def _summary_status(result: dict) -> tuple[str, str]:
    """返回汇总状态文案和颜色"""
    checkins = result.get("checkins") or []
    if result.get("success"):
        if checkins and all(item.get("skipped") for item in checkins):
            return "已打卡", "#6b7280"
        return "成功", "#15803d"
    return "失败", "#b91c1c"


def _checkin_detail_text(checkins: list[dict]) -> str:
    """生成打卡明细文本"""
    parts = []
    for item in checkins or []:
        if item.get("success"):
            status = "成功"
        elif item.get("verification_required"):
            status = "需要验证"
        else:
            status = "失败"
        message = item.get("message") or ""
        text = f"{item.get('display') or item.get('type') or '打卡'}：{status}"
        if message:
            text += f"（{message}）"
        parts.append(text)
    return "；".join(parts) or "—"


def _build_summary_text(results: list[dict], total: int, success_count: int,
                        footer_time: str) -> str:
    """生成管理员汇总邮件纯文本"""
    failure_count = max(total - success_count, 0)
    lines = [
        f"发件： {SENDER_SIGN}",
        "",
        "工学云打卡执行汇总",
        f"时间：{footer_time}",
        f"总计：{total}，成功：{success_count}，失败：{failure_count}",
        "",
    ]
    for index, result in enumerate(results, 1):
        status, _ = _summary_status(result)
        lines.append(
            f"{index}. [{status}] {result.get('name') or '—'} / {result.get('phone') or '—'}"
        )
        if result.get("school"):
            lines.append(f"   学校：{result['school']}")
        if result.get("reason"):
            lines.append(f"   原因：{result['reason']}")
        checkin_text = _checkin_detail_text(result.get("checkins") or [])
        if checkin_text != "—":
            lines.append(f"   打卡明细：{checkin_text}")
    lines.extend(["", "本邮件由工学云自动打卡系统生成，请勿直接回复。"])
    return "\n".join(lines)


def _build_summary_html(results: list[dict], total: int, success_count: int,
                        footer_time: str) -> str:
    """生成管理员汇总邮件 HTML"""
    failure_count = max(total - success_count, 0)
    accent = "#b91c1c" if failure_count else "#15803d"
    badge_bg = "#fdeaea" if failure_count else "#e9f7ef"
    badge_text = "有失败" if failure_count else "全部成功"

    rows_html = []
    for index, result in enumerate(results, 1):
        status, status_color = _summary_status(result)
        rows_html.append(
            "<tr>"
            f'<td style="padding:10px 8px;border-bottom:1px solid {_COLOR_LINE};'
            f'color:{_COLOR_MUTED};font-size:12px;text-align:center;">{index}</td>'
            f'<td style="padding:10px 8px;border-bottom:1px solid {_COLOR_LINE};'
            f'font-size:13px;color:{_COLOR_TEXT};">{html_lib.escape(result.get("name") or "—")}'
            f'<br><span style="font-size:12px;color:{_COLOR_MUTED};">'
            f'{html_lib.escape(result.get("phone") or "—")}</span></td>'
            f'<td style="padding:10px 8px;border-bottom:1px solid {_COLOR_LINE};'
            f'font-size:13px;font-weight:600;color:{status_color};">{status}</td>'
            f'<td style="padding:10px 8px;border-bottom:1px solid {_COLOR_LINE};'
            f'font-size:12px;color:{_COLOR_TEXT};line-height:1.6;">'
            f'{html_lib.escape(result.get("reason") or "—")}'
            f'<br><span style="color:{_COLOR_MUTED};">'
            f'{html_lib.escape(_checkin_detail_text(result.get("checkins") or []))}</span></td>'
            "</tr>"
        )

    failure_blocks = []
    for result in results:
        if result.get("success"):
            continue
        failure_blocks.append(
            '<div style="margin-top:14px;padding:14px 16px;background:#fff7f7;'
            'border:1px solid #f3d3d3;border-radius:10px;">'
            f'<div style="font-size:13px;font-weight:700;color:#b91c1c;">'
            f'{html_lib.escape(result.get("name") or "—")} / '
            f'{html_lib.escape(result.get("phone") or "—")}</div>'
            f'<div style="margin-top:8px;font-size:13px;color:{_COLOR_TEXT};line-height:1.7;">'
            f'<b>学校：</b>{html_lib.escape(result.get("school") or "—")}<br>'
            f'<b>失败原因：</b>{html_lib.escape(result.get("reason") or "—")}<br>'
            f'<b>打卡明细：</b>'
            f'{html_lib.escape(_checkin_detail_text(result.get("checkins") or []))}'
            "</div></div>"
        )
    failure_html = "".join(failure_blocks) or (
        f'<div style="margin-top:12px;font-size:13px;color:{_COLOR_MUTED};">'
        "本次没有失败账号。</div>"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>工学云打卡执行汇总</title>
</head>
<body style="margin:0;padding:0;background:#eef2f7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#eef2f7;">
  <tr>
    <td align="center" style="padding:28px 12px;">
      <table role="presentation" width="680" cellpadding="0" cellspacing="0" border="0"
             style="width:100%;max-width:680px;background:#ffffff;border-radius:14px;overflow:hidden;
                    box-shadow:0 8px 28px rgba(19,35,59,0.10);font-family:{_FONT};">
        <tr><td style="height:4px;background:{accent};font-size:0;line-height:0;">&nbsp;</td></tr>
        <tr><td style="padding:16px 32px 0 32px;font-size:14px;font-weight:600;color:#5b6b82;letter-spacing:0.5px;">发件： {SENDER_SIGN}</td></tr>
        <tr>
          <td style="padding:12px 32px 22px 32px;border-bottom:1px solid {_COLOR_LINE};">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td style="vertical-align:middle;">
                  <div style="font-size:12px;color:{_COLOR_MUTED};letter-spacing:1px;">工学云自动打卡</div>
                  <div style="margin-top:6px;font-size:21px;font-weight:700;color:{_COLOR_TITLE};">打卡执行汇总</div>
                  <div style="margin-top:6px;font-size:13px;color:{_COLOR_MUTED};">{html_lib.escape(footer_time)}（北京时间）</div>
                </td>
                <td align="right" style="vertical-align:middle;white-space:nowrap;">
                  <span style="display:inline-block;padding:6px 14px;border-radius:999px;background:{badge_bg};
                               color:{accent};font-size:13px;font-weight:600;">{badge_text}</span>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:20px 32px 0 32px;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td align="center" style="padding:12px 6px;background:#f7f9fc;border-radius:10px;">
                  <div style="font-size:12px;color:{_COLOR_MUTED};">总账号</div>
                  <div style="margin-top:4px;font-size:22px;font-weight:700;color:{_COLOR_TITLE};">{total}</div>
                </td>
                <td width="12" style="font-size:0;">&nbsp;</td>
                <td align="center" style="padding:12px 6px;background:#f0fdf4;border-radius:10px;">
                  <div style="font-size:12px;color:{_COLOR_MUTED};">成功</div>
                  <div style="margin-top:4px;font-size:22px;font-weight:700;color:#15803d;">{success_count}</div>
                </td>
                <td width="12" style="font-size:0;">&nbsp;</td>
                <td align="center" style="padding:12px 6px;background:#fef2f2;border-radius:10px;">
                  <div style="font-size:12px;color:{_COLOR_MUTED};">失败</div>
                  <div style="margin-top:4px;font-size:22px;font-weight:700;color:#b91c1c;">{failure_count}</div>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:22px 32px 0 32px;">
            <div style="font-size:13px;font-weight:700;color:{_COLOR_TITLE};">账号执行结果</div>
            <div style="margin-top:6px;height:2px;width:28px;background:#dbe3ee;font-size:0;line-height:0;">&nbsp;</div>
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:8px;border-collapse:collapse;">
              <tr style="background:#f7f9fc;color:#5b6b82;font-size:12px;">
                <th align="center" style="padding:9px 8px;">#</th>
                <th align="left" style="padding:9px 8px;">账号</th>
                <th align="left" style="padding:9px 8px;">结果</th>
                <th align="left" style="padding:9px 8px;">说明 / 打卡明细</th>
              </tr>
              {''.join(rows_html)}
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:22px 32px 0 32px;">
            <div style="font-size:13px;font-weight:700;color:{_COLOR_TITLE};">失败详情</div>
            <div style="margin-top:6px;height:2px;width:28px;background:#dbe3ee;font-size:0;line-height:0;">&nbsp;</div>
            {failure_html}
          </td>
        </tr>
        <tr>
          <td style="padding:20px 32px 26px 32px;background:#fafbfd;border-top:1px solid {_COLOR_LINE};margin-top:20px;">
            <div style="font-size:12px;color:#94a0b2;">发送时间：{html_lib.escape(footer_time)}（北京时间）</div>
            <div style="margin-top:4px;font-size:12px;color:#94a0b2;">本邮件由工学云自动打卡系统生成，请勿直接回复。</div>
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>
</body>
</html>"""


def send_admin_summary(results: list[dict], total: int | None = None,
                       success_count: int | None = None) -> bool:
    """
    全部账号打卡完成后，给管理员发送成功/失败汇总邮件。

    Args:
        results (list[dict]): 每个账号的执行结果。
        total (int | None): 账号总数，默认取 len(results)。
        success_count (int | None): 成功账号数，默认按 results 统计。

    Returns:
        bool: 发送成功返回 True，否则返回 False。
    """
    total = len(results) if total is None else total
    success_count = (
        sum(1 for result in results if result.get("success"))
        if success_count is None else success_count
    )
    failure_count = max(total - success_count, 0)
    footer_time = _now_str()

    text_body = _build_summary_text(results, total, success_count, footer_time)
    html_body = _build_summary_html(results, total, success_count, footer_time)
    subject = (
        f"【工学云打卡】执行汇总 · 成功{success_count}/失败{failure_count} · "
        f"{footer_time[5:16]}"
    )
    return _send_mail(subject, text_body, html_body, to_list=[_get_admin_email()])
