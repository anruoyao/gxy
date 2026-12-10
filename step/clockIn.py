import logging
# from datetime import datetime
from datetime import datetime, timezone, timedelta

from manager.ConfigManager import ConfigManager
from manager.UserInfoManager import UserInfoManager
from util.ApiService import ApiService
from util.EmailService import send_clockin_notification, send_verification_alert
from util.HelperFunctions import get_checkin_type, desensitize_name, desensitize_phone

logger = logging.getLogger(__name__)

# 中国标准时间 (UTC+8)
CST = timezone(timedelta(hours=8))


def clock_in(force_type: dict[str, str] = None, description: str = "") -> dict:
    logging.info("执行签到打卡")

    # current_time = datetime.now()
    current_time = datetime.now(CST)

    # 获取打卡类型：优先使用传入的强制类型，否则从配置读取
    if force_type:
        checkin = force_type
    else:
        checkin = get_checkin_type()
    checkin_type = checkin.get("type")
    display_type = checkin.get("display")

    # 调用API服务
    api_client = ApiService()
    # 获取打卡信息
    # last_checkin_info = api_client.get_checkin_info()
    # # 检查是否已经打过卡
    # if last_checkin_info and last_checkin_info["type"] == checkin_type:
    #     last_checkin_time = datetime.strptime(
    #         last_checkin_info["createTime"], "%Y-%m-%d %H:%M:%S")
    #     if last_checkin_time.date() == current_time.date():
    #         log = f"今日[{display_type}]卡已打，无需重复打卡"
    #         logger.info(log)
    #         return {"title": "工学云签到任务通知", "content": log}
    checkin_list = api_client.get_checkin_info()
    # 遍历所有打卡记录，检查今日是否已打过同类型卡
    for record in checkin_list:
        if record.get("type") == checkin_type:
            record_time = datetime.strptime(
                record.get("createTime"), "%Y-%m-%d %H:%M:%S")
            if record_time.date() == current_time.date():
                log = f"今日[{display_type}]卡已打，无需重复打卡"
                logger.info(log)
                return {
                    "title": "工学云签到任务通知",
                    "content": log,
                    "success": True,
                    "skipped": True,
                    "verification_required": False,
                    "message": log,
                    "type": checkin_type,
                    "display": display_type,
                }

    raw_name = UserInfoManager.get("nikeName") or ""
    user_name = desensitize_name(raw_name) if raw_name else "未知"
    logger.info(f"用户 {user_name} 开始 {display_type} 打卡")

    # 设置打卡信息
    checkin_info = {
        "type": checkin_type,
        # "lastDetailAddress": last_checkin_info.get("address"),
        "lastDetailAddress": checkin_list[0].get("address") if checkin_list else None,
        "attachments": None,
        "description": description,
    }

    success = api_client.submit_clock_in(checkin_info)
    # success = {"result": True, "data": ""}

    # 记录获取结果
    # if success.get("result"):
    #     # logger.info("打卡成功")
    #     # # content = f"签到账号：{ConfigManager.get("user", "phone")}\n签到地点：{ConfigManager.get("clockIn", "location", "address")}"
    #     # content = f"签到账号：{ConfigManager.get('user', 'phone')}\n签到地点：{ConfigManager.get('clockIn', 'location', 'address')}"
    #     # return {"title": "工学云签到成功通知", "content": content}
    #     if success.get("message"):
    #         logger.info(success.get("message"))
    #         return {"title": "工学云签到任务通知", "content": success.get("message")}
    #     logger.info("打卡成功")
    #     # content = f"签到账号：{ConfigManager.get('user', 'phone')}\n签到地点：{ConfigManager.get('clockIn', 'location', 'address')}"
    #     phone = ConfigManager.get('user', 'phone')
    #     phone_masked = desensitize_phone(phone)
    #     content = f"签到账号：{phone_masked}\n签到地点：{ConfigManager.get('clockIn', 'location', 'address')}"
    #     return {"title": "工学云签到成功通知", "content": content}
    # else:
    #     # logger.warning(f"打卡失败：{success.get("message")}")
    #     logger.warning(f"打卡失败：{success.get('message')}")
    #     return {"title": "fail", "content": success.get('message')}

    phone = ConfigManager.get('user', 'phone')
    location = ConfigManager.get('clockIn', 'location', 'address')

    if success.get("result"):
        api_message = success.get("message") or "打卡成功"
        if success.get("message"):
            logger.info(api_message)
            result = {"title": "工学云签到任务通知", "content": api_message}
        else:
            logger.info("打卡成功")
            phone_masked = desensitize_phone(phone)
            content = f"签到账号：{phone_masked}\n签到地点：{location}"
            result = {"title": "工学云签到成功通知", "content": content}
        # 发送邮件通知（说明仅使用接口返回信息，避免与邮件字段重复）
        send_clockin_notification(
            phone=phone,
            location=location,
            checkin_type=display_type,
            success=True,
            message=success.get("message", "")
        )
        result.update({
            "success": True,
            "skipped": False,
            "verification_required": False,
            "message": api_message,
            "type": checkin_type,
            "display": display_type,
        })
    else:
        message = success.get("message") or "打卡失败"
        verification_required = bool(success.get("verification_required"))
        logger.warning(f"打卡失败：{message}")
        result = {
            "title": "fail",
            "content": message,
            "success": False,
            "skipped": False,
            "verification_required": verification_required,
            "verification_type": success.get("verification_type"),
            "message": message,
            "type": checkin_type,
            "display": display_type,
        }
        if result["verification_type"] in {"303", "304"}:
            notification_sent = False
            # 303/304 需要本人在官方 App 内完成；不在日志或邮件中泄露验证资料。
            if result["verification_type"] == "304":
                raw = success.get("data") or {}
                payload = raw.get("data") if isinstance(raw, dict) else None
                if isinstance(payload, dict):
                    logger.info("304 响应 data 字段: %s", list(payload.keys()))
                else:
                    logger.info("304 响应 data 类型: %s", type(payload).__name__)
                result["portal_meta"] = {
                    "attendance_id": payload.get("attendanceId") if isinstance(payload, dict) else None,
                    "certify_id": (
                        payload.get("certifyId") or payload.get("certifyid")
                        if isinstance(payload, dict) else None
                    ),
                    "request_data": success.get("request_data"),
                }
                try:
                    from portal_notify import notify_face_required
                    notification_sent = bool(notify_face_required(
                        phone, checkin_type, display_type, message
                    ))
                except Exception:
                    logger.exception("发送人脸识别通知失败")
            send_verification_alert(
                phone=phone,
                checkin_type=display_type,
                message=message,
                location=location,
                portal_email_sent=notification_sent,
            )
        else:
            # 普通失败：发送打卡失败通知
            send_clockin_notification(
                phone=phone,
                location=location,
                checkin_type=display_type,
                success=False,
                message=message
            )
    return result


# ============================================================
# _handle_verification — 打卡 304 安全验证绕过处理逻辑
# 位置：ApiService._handle_verification()
# 触发：submit_clock_in() 中 elif responses.get("msg") == "304"
# ============================================================
#
# 处理流程：
#   1. self.solve_click_word_captcha()
#      → 获取点选验证码图片 → OCR 识别文字 → 模拟点击 → 校验
#      → 返回 { "captcha": 加密结果, "clientUid": 客户端标识 }
#
#   2. 字段映射到打卡请求体：
#      clientUid → data["appUuid"]
#      captcha   → data["captcha"]
#
#   3. data.update({"appUuid": ..., "captcha": ...})
#      → 将验证结果注入原始打卡请求数据
#
#   4. self._post_request(url, headers, data)
#      → 携带 appUuid + captcha 重新请求打卡接口
#
#   5. self._check_clock_in_response(rsp)
#      → 检查返回结果，判断是否真正打卡成功
#
# 伪代码：
#   def _handle_verification(self, url, headers, data):
#       _r = self.solve_click_word_captcha()
#       _m = {
#           "appUuid": _r["clientUid"],
#           "captcha": _r["captcha"]
#       }
#       data.update(_m)
#       rsp = self._post_request(url, headers, data)
#       return self._check_clock_in_response(rsp)
# ============================================================