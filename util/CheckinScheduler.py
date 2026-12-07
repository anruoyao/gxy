import logging
import random
import time
from datetime import datetime, timedelta

from util.HelperFunctions import CST

logger = logging.getLogger(__name__)

# 分散打卡窗口（中国标准时间）
# 早上：07:00-11:00，晚上：16:00-20:00，休息日：08:00-14:00
# 相邻账号间隔不小于 30 分钟
SPREAD_WINDOWS = {
    "morning": {"start": "07:00", "end": "11:00", "min_gap_minutes": 30},
    "evening": {"start": "16:00", "end": "20:00", "min_gap_minutes": 30},
    "holiday": {"start": "08:00", "end": "14:00", "min_gap_minutes": 30},
}


def _parse_hm(value: str) -> tuple[int, int]:
    hour, minute = value.split(":")
    return int(hour), int(minute)


def build_spread_schedule(
    user_count: int,
    window: dict,
    now: datetime | None = None,
) -> list[tuple[int, datetime]]:
    """
    生成当天的分散打卡计划。

    在窗口内随机分配每个账号的执行时间，并保证相邻两次打卡间隔不小于
    min_gap_minutes；账号的执行顺序也会随机打乱。

    Args:
        user_count: 账号数量。
        window: 包含 start、end、min_gap_minutes 的窗口配置。
        now: 当前时间，默认取中国标准时间。

    Returns:
        list[tuple[int, datetime]]: 按执行时间排序的 (账号索引, 目标时间) 列表。
    """
    if user_count <= 0:
        return []

    now = now or datetime.now(CST)
    start_hour, start_minute = _parse_hm(window["start"])
    end_hour, end_minute = _parse_hm(window["end"])
    min_gap = int(window.get("min_gap_minutes", 30))

    window_start = now.replace(
        hour=start_hour, minute=start_minute, second=0, microsecond=0
    )
    window_end = now.replace(
        hour=end_hour, minute=end_minute, second=0, microsecond=0
    )

    required_minutes = min_gap * (user_count - 1)
    latest_start = window_end - timedelta(minutes=required_minutes)

    if now < window_start:
        logger.info(
            "当前时间早于分散打卡窗口，计划从 %s 开始执行", window["start"]
        )
        start_time = window_start
    else:
        start_time = now

    if start_time > latest_start:
        # 启动过晚时无法再落回窗口内，优先保证最小间隔，依次顺延
        logger.warning(
            "当前时间已超过可分散窗口（需预留 %d 分钟间隔），账号将按最小间隔顺延执行",
            required_minutes,
        )
        slack_minutes = 0
    else:
        slack_minutes = (window_end - start_time).total_seconds() / 60 - required_minutes

    # 将剩余时间随机分配到 n+1 个空隙：首个账号前、账号之间、末位账号后
    cuts = sorted(random.random() for _ in range(user_count))
    parts = []
    previous = 0.0
    for cut in cuts:
        parts.append(cut - previous)
        previous = cut
    parts.append(1.0 - previous)

    times = []
    offset_minutes = parts[0] * slack_minutes
    for index in range(user_count):
        target = start_time + timedelta(
            minutes=offset_minutes + index * min_gap
        )
        times.append(target)
        if index + 1 < len(parts):
            offset_minutes += parts[index + 1] * slack_minutes

    # 打乱账号与时间的对应关系，避免固定某个账号总是最早打卡
    accounts = list(range(user_count))
    random.shuffle(accounts)
    plan = sorted(zip(accounts, times), key=lambda item: item[1])

    logger.info(
        "今日分散打卡计划：%s",
        "，".join(
            f"账号{account + 1} {target.strftime('%H:%M:%S')}"
            for account, target in plan
        ),
    )
    return plan


def wait_until(target: datetime, label: str = "") -> None:
    """等待到目标时间；分段休眠以便系统时间被校准时仍能按时执行"""
    remaining = (target - datetime.now(CST)).total_seconds()
    if remaining <= 0:
        return

    logger.info(
        "%s等待 %.1f 分钟后执行（计划时间 %s）",
        label,
        remaining / 60,
        target.strftime("%H:%M:%S"),
    )
    while remaining > 0:
        time.sleep(min(remaining, 300))
        remaining = (target - datetime.now(CST)).total_seconds()
