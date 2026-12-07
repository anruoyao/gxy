import logging
import sys
import os
import traceback
from datetime import datetime, timezone, timedelta

from manager.ConfigManager import ConfigManager
from manager.PlanInfoManager import PlanInfoManager
from step.clockIn import clock_in
from step.fetchPlan import fetch_plan
from step.login import login
from manager.UserInfoManager import UserInfoManager
from util.CheckinScheduler import wait_until
from util.EmailService import send_admin_summary
from util.HelperFunctions import get_checkin_types, desensitize_phone, desensitize_name

# ======================
# 中国标准时间 (UTC+8)
# ======================
CST = timezone(timedelta(hours=8))


class CSTFormatter(logging.Formatter):
    """自定义日志格式化器，使用中国标准时间 (UTC+8)"""
    def formatTime(self, record, datefmt=None):
        ct = datetime.fromtimestamp(record.created, tz=CST)
        if datefmt:
            return ct.strftime(datefmt)
        return ct.strftime('%Y-%m-%d %H:%M:%S') + f',{int(ct.microsecond / 1000):03d}'


# ======================
# 日志配置
# ======================
log_file = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "main.log")
# logging.basicConfig(
#     level=logging.INFO,
#     format='%(asctime)s - %(levelname)s - %(message)s',
#     handlers=[
#         logging.FileHandler(log_file, encoding='utf-8'),  # 写入日志文件
#         logging.StreamHandler(sys.stdout)  # 控制台输出
#     ]
# )
# 使用 CST 时区的日志配置
formatter = CSTFormatter('%(asctime)s - %(levelname)s - %(message)s')
file_handler = logging.FileHandler(log_file, encoding='utf-8')
file_handler.setFormatter(formatter)
stream_handler = logging.StreamHandler(sys.stdout)
stream_handler.setFormatter(formatter)
logging.basicConfig(
    level=logging.INFO,
    handlers=[file_handler, stream_handler]
)


def wait_for_exit():
    """仅在交互式终端等待回车；cron/CI 等非交互环境直接退出"""
    if sys.stdin and sys.stdin.isatty():
        input("按回车键退出...")


def execute_tasks_for_user(user_index: int, results: list | None = None) -> bool:
    """为单个用户执行打卡任务；results 用于收集汇总信息"""
    phone = ""
    phone_masked = "未知"
    name_masked = "—"
    school = "—"
    checkin_results = []

    def record(success: bool, reason: str, checkins: list | None = None):
        """记录单个账号的执行结果，供管理员汇总邮件使用"""
        if results is None:
            return
        results.append({
            "index": user_index,
            "phone": phone_masked,
            "name": name_masked,
            "school": school,
            "success": success,
            "reason": reason,
            "checkins": checkins or [],
        })

    try:
        # 设置当前用户索引（配置、登录信息、打卡计划均按账号隔离）
        ConfigManager.set_current_user(user_index)
        UserInfoManager.set_current_user(user_index)
        PlanInfoManager.set_current_user(user_index)
        
        phone = ConfigManager.get("user", "phone", default="未知")
        phone_masked = desensitize_phone(phone)
        # logging.info(f"========== 开始处理用户 {user_index + 1}: {phone} ==========")
        logging.info(f"========== 开始处理用户 {user_index + 1}: {phone_masked} ==========")
        
        # 登录
        isLogin = login()
        if not isLogin:
            # logging.warning(f"用户 {phone} 登录失败")
            logging.warning(f"用户 {phone_masked} 登录失败")
            record(False, "登录失败")
            return False

        # 登录成功后补充姓名和学校信息
        name = UserInfoManager.get("nikeName") or ""
        if name:
            name_masked = desensitize_name(name)
        org = UserInfoManager.get("orgJson", default={}) or {}
        school = org.get("schoolName") or "—"

        logging.info(f"用户类型：{UserInfoManager.get('roleKey')}")
        if UserInfoManager.get("userType") != "student":
            # logging.error(f"用户 {phone} 不是学生，跳过打卡")
            logging.error(f"用户 {phone_masked} 不是学生，跳过打卡")
            record(False, f"非学生账号（roleKey={UserInfoManager.get('roleKey') or '未知'}）")
            return False

        # 获取打卡信息
        hasPlan = fetch_plan()
        if not hasPlan:
            # logging.warning(f"用户 {phone} 未获取到打卡信息")
            logging.warning(f"用户 {phone_masked} 未获取到打卡信息")
            record(False, "未获取到实习计划")
            return False

        # 根据模式执行打卡（支持 twice_daily 一天两次打卡）
        checkin_types = get_checkin_types()
        logging.info(f"打卡模式：{ConfigManager.get('clockIn', 'mode', default='single')}，共 {len(checkin_types)} 次打卡")

        for checkin in checkin_types:
            business_day = datetime.now(CST).date().isoformat()
            result = clock_in(force_type=checkin)
            portal_meta = result.pop("portal_meta", None)
            try:
                from portal_sync import observe
                observe(
                    phone,
                    PlanInfoManager.get_plan_id(),
                    checkin,
                    result,
                    business_day,
                    portal_meta=portal_meta,
                    user_index=user_index,
                )
            except Exception:
                logging.exception("同步个人打卡页面状态失败")
            logging.info(result)
            checkin_results.append({
                "type": checkin.get("type"),
                "display": checkin.get("display"),
                "success": bool(result.get("success")),
                "skipped": bool(result.get("skipped")),
                "verification_required": bool(result.get("verification_required")),
                "message": result.get("message") or result.get("content") or "",
            })

        if not checkin_results:
            logging.warning(f"用户 {phone_masked} 没有可执行的打卡任务")
            record(False, "没有可执行的打卡任务")
            return False

        failed = [item for item in checkin_results if not item["success"]]
        if failed:
            reasons = "；".join(
                f"{item.get('display') or item.get('type')}："
                f"{item.get('message') or ('需要验证' if item.get('verification_required') else '失败')}"
                for item in failed
            )
            logging.warning(f"用户 {phone_masked} 打卡失败：{reasons}")
            record(False, reasons, checkin_results)
            return False

        # logging.info(f"用户 {phone} 打卡任务完成")
        logging.info(f"用户 {phone_masked} 打卡任务完成")
        record(True, "全部打卡成功", checkin_results)
        return True

    except Exception as e:
        phone = ConfigManager.get("user", "phone", default="未知")
        phone_masked = desensitize_phone(phone)
        # logging.error(f"用户 {phone} 执行打卡任务时发生异常")
        logging.error(f"用户 {phone_masked} 执行打卡任务时发生异常")
        logging.error(traceback.format_exc())
        record(False, f"执行异常：{e}", checkin_results)
        return False


def _send_admin_summary_safely(results: list, total: int, success_count: int):
    """发送管理员汇总邮件，失败时只记录日志，不影响主流程"""
    try:
        send_admin_summary(results, total=total, success_count=success_count)
    except Exception as e:
        logging.error(f"发送管理员汇总邮件失败: {e}")


def execute_all_users(
    schedule: list[tuple[int, datetime | None]] | None = None,
) -> tuple[int, int]:
    """
    执行所有账号的打卡任务。

    Args:
        schedule: 分散打卡计划 [(账号索引, 目标时间)]；为空时按账号顺序立即执行。

    Returns:
        tuple[int, int]: (成功账号数, 账号总数)
    """
    results = []
    user_count = ConfigManager.get_user_count()
    if user_count == 0:
        logging.error("未找到任何用户配置")
        return 0, 0

    logging.info(f"共检测到 {user_count} 个用户配置")

    if schedule is None:
        schedule = [(i, None) for i in range(user_count)]

    success_count = 0
    try:
        for user_index, target in schedule:
            if target is not None:
                wait_until(target, label=f"账号 {user_index + 1} ")
            if execute_tasks_for_user(user_index, results=results):
                success_count += 1
    finally:
        logging.info(f"========== 所有用户处理完成: {success_count}/{user_count} 个用户成功 ==========")
        # 全部账号处理完成后，给管理员发送成功/失败汇总邮件
        _send_admin_summary_safely(results, user_count, success_count)

    return success_count, user_count


def execute_tasks():
    try:
        logging.info("开始执行打卡任务")
        execute_all_users()
    except Exception:
        logging.error("执行打卡任务时发生异常")
        logging.error(traceback.format_exc())
    wait_for_exit()


if __name__ == '__main__':
    execute_tasks()