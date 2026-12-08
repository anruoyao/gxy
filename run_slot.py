"""隔天打卡：每两天一次，09:00-12:00 随机分散打一次上班卡。

用法: .venv/bin/python run_slot.py 09

规则:
- 以 2026-12-08 为锚点，每隔一天执行一次（今天打，明天跳过，后天再打）
- 打卡日只在 09:00-12:00 窗口内随机分散执行 START 上班卡
- 相邻账号间隔不少于 30 分钟
- 同一天同类型卡只打一次
"""
import os
import sys
from datetime import date, datetime

import main
from manager.ConfigManager import ConfigManager
from step.clockIn import clock_in as _clock_in
from util.CheckinScheduler import SPREAD_WINDOWS, build_spread_schedule
from util.HelperFunctions import CST

CHECKIN_ANCHOR = date(2026, 12, 8)
CHECKIN_INTERVAL_DAYS = 2
CHECKIN_SLOT = "09"
CHECKIN_TYPE = "START"
CHECKIN_DISPLAY = "上班"


def is_checkin_day(today: date | None = None) -> bool:
    """以 2026-12-08 为第一天，每隔一天为打卡日。"""
    today = today or datetime.now(CST).date()
    return (today - CHECKIN_ANCHOR).days % CHECKIN_INTERVAL_DAYS == 0


def forced_clock_in(force_type=None):
    return _clock_in(force_type=force_type, description=CHECKIN_DISPLAY)


def run(slot: str = CHECKIN_SLOT) -> int:
    if slot != CHECKIN_SLOT:
        main.logging.error(f"不支持的时段: {slot}，现在只有 {CHECKIN_SLOT}")
        return 2

    now = datetime.now(CST)
    if not is_checkin_day(now.date()):
        main.logging.info(f"[{slot}] 今日不是打卡日（隔天一次），跳过")
        return 0

    window = SPREAD_WINDOWS["midday"]
    end_hour, end_minute = window["end"].split(":")
    window_end = now.replace(
        hour=int(end_hour), minute=int(end_minute), second=0, microsecond=0
    )
    if now >= window_end and os.environ.get("DRY_RUN") != "1":
        main.logging.warning(f"[{slot}] 已超过 {window['end']} 打卡窗口，跳过")
        return 0

    main.logging.info(f"[{slot}] 执行{CHECKIN_DISPLAY}卡（type={CHECKIN_TYPE}）")
    main.get_checkin_types = lambda: [{"type": CHECKIN_TYPE, "display": CHECKIN_DISPLAY}]
    main.clock_in = forced_clock_in

    user_count = ConfigManager.get_user_count()
    if user_count == 0:
        main.logging.error("未找到任何用户配置")
        return 1

    schedule = build_spread_schedule(user_count, window)

    if os.environ.get("DRY_RUN") == "1":
        print(f"DRY_RUN slot={slot} type={CHECKIN_TYPE} display={CHECKIN_DISPLAY}")
        return 0

    success_count, user_count = main.execute_all_users(schedule)
    main.logging.info(
        f"===== [{slot}] {CHECKIN_DISPLAY}卡完成: {success_count}/{user_count} 成功 ====="
    )
    return 0 if success_count == user_count else 1


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] != CHECKIN_SLOT:
        print("用法: python run_slot.py 09")
        sys.exit(2)
    sys.exit(run(sys.argv[1]))
