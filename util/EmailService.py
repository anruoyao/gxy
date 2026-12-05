import html as html_lib
import logging
import smtplib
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
                detail_sections: str, footer_time: str) -> str:
    """生成通知邮件 HTML"""
    accent = "#15803d" if success else "#b91c1c"
    badge_bg = "#e9f7ef" if success else "#fdeaea"
    badge_text = "打卡成功" if success else "打卡失败"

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


def _send_mail(title: str, text_body: str, html_body: str) -> bool:
    """按当前用户配置发送邮件"""
    smtp_config = ConfigManager.get("smtp", default={})

    if not smtp_config.get("enable", False):
        logger.info("SMTP 未启用，跳过邮件发送")
        return False

    host = smtp_config.get("host")
    port = smtp_config.get("port", 465)
    username = smtp_config.get("username")
    password = smtp_config.get("password")
    from_name = smtp_config.get("from", "工学云打卡通知")
    to_list = smtp_config.get("to", [])

    if not host or not username or not password:
        logger.warning("SMTP 配置不完整，跳过邮件发送")
        return False

    if not to_list:
        logger.warning("未配置收件人邮箱，跳过邮件发送")
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = formataddr((str(Header(from_name, "utf-8")), username))
        msg["To"] = ", ".join(to_list)
        msg["Subject"] = Header(title, "utf-8")

        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=10)
        else:
            server = smtplib.SMTP(host, port, timeout=10)
            server.starttls()

        server.login(username, password)
        server.sendmail(username, to_list, msg.as_string())
        server.quit()

        logger.info(f"邮件发送成功，收件人: {to_list}")
        return True

    except Exception as e:
        logger.error(f"邮件发送失败: {e}")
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
