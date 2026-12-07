"""按时间槽执行打卡（工作日 2 次 / 休息日中午 1 次）。

用法: .venv/bin/python run_slot.py 09|12|17
规则:
- 工作日（含调休补班日）: 09 上班卡, 17 下班卡
- 休息日（周末/法定节假日）: 08:00-14:00 随机分散打休息/节假日卡（备注「休息」），其余时段跳过
- 上班卡在 07:00-11:00、下班卡在 16:00-20:00、休息卡在 08:00-14:00 窗口内随机分散执行，
  相邻账号间隔不少于 30 分钟
- 同一天同类型卡只打一次，重复执行会自动跳过
"""
import os
import sys
from datetime import datetime

from chinese_calendar import is_workday

import main
from manager.ConfigManager import ConfigManager
from step.clockIn import clock_in as _clock_in
from util.CheckinScheduler import SPREAD_WINDOWS, build_spread_schedule

WORK_SLOTS = {
    "09": ("START", "上班"),
    "17": ("END", "下班"),
}

WINDOW_SLOTS = {
    "09": "morning",
    "12": "holiday",
    "17": "evening",
}


def decide(slot: str, today=None):
    today = today or datetime.now().date()
    try:
        workday = is_workday(today)
    except Exception:
        # 节假日历未覆盖的日期退回按周一至周五判断
        workday = today.weekday() < 5
    if workday:
        return WORK_SLOTS.get(slot)
    return ("HOLIDAY", "休息/节假日") if slot == "12" else None


DESCRIPTIONS = {"START": "上班", "END": "下班", "HOLIDAY": "休息"}


def forced_clock_in(force_type=None):
    checkin_type = (force_type or {}).get("type")
    return _clock_in(force_type=force_type, description=DESCRIPTIONS.get(checkin_type, ""))


def run(slot: str) -> int:
    decision = decide(slot)
    if decision is None:
        main.logging.info(f"[{slot}] 今日无该时段打卡任务，跳过")
        return 0

    checkin_type, display = decision
    main.logging.info(f"[{slot}] 执行{display}卡（type={checkin_type}）")

    main.get_checkin_types = lambda: [{"type": checkin_type, "display": display}]
    main.clock_in = forced_clock_in

    user_count = ConfigManager.get_user_count()
    if user_count == 0:
        main.logging.error("未找到任何用户配置")
        return 1

    schedule = None
    window_key = WINDOW_SLOTS.get(slot)
    if window_key:
        schedule = build_spread_schedule(user_count, SPREAD_WINDOWS[window_key])

    if os.environ.get("DRY_RUN") == "1":
        print(f"DRY_RUN slot={slot} type={checkin_type} display={display}")
        return 0

    success_count, user_count = main.execute_all_users(schedule)
    main.logging.info(f"===== [{slot}] {display}卡完成: {success_count}/{user_count} 成功 =====")
    return 0 if success_count == user_count else 1


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("09", "12", "17"):
        print("用法: python run_slot.py 09|12|17")
        sys.exit(2)
    sys.exit(run(sys.argv[1]))
