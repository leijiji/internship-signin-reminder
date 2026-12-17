"""提醒调度与统计：纯逻辑，可单测；常驻循环在 cli.run 里。

规则：
- 只在实习日期范围内提醒（含起止当天），范围外静默。
- 到提醒时间且该时段未打卡 -> 发提醒（每天每时段一次）。
- 超过 grace_minutes 仍未打卡 -> 发一次补提醒（漏签检测）。
- 已打卡的时段不再提醒。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from .config import parse_date, parse_time
from .store import Store


def in_internship_range(config: dict, day: date) -> bool:
    internship = config.get("internship", {})
    start = parse_date(internship.get("start_date", ""), "start_date")
    end = parse_date(internship.get("end_date", ""), "end_date")
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


def due_events(config: dict, store: Store, now: datetime) -> list[dict]:
    """返回此刻应发送的提醒事件列表（不发送、不落盘，由调用方执行）。

    事件: {"key": 去重键, "slot": "13:50", "label": ..., "kind": "reminder"|"missed",
           "title": ..., "message": ...}
    """
    today = now.date()
    if not in_internship_range(config, today):
        return []
    grace = timedelta(minutes=int(config.get("grace_minutes", 30)))
    events: list[dict] = []
    for reminder in config["reminders"]:
        slot = reminder["time"]
        label = reminder["label"]
        due_at = datetime.combine(today, parse_time(slot))
        if now < due_at:
            continue
        if store.get_checkin(today.isoformat(), slot):
            continue
        if now >= due_at + grace:
            key = f"{slot}#missed"
            if not store.was_sent(today, key):
                events.append(
                    {
                        "key": key,
                        "slot": slot,
                        "label": label,
                        "kind": "missed",
                        "title": f"⚠️ 漏签提醒：{label}",
                        "message": (
                            f"{slot} 的{label}已经过去 "
                            f"{int((now - due_at).total_seconds() // 60)} 分钟，"
                            "还没记录到打卡。现在打开签到 App 本人确认一下，"
                            "签完运行 `signin-reminder checkin` 记一笔。"
                        ),
                    }
                )
        else:
            key = slot
            if not store.was_sent(today, key):
                events.append(
                    {
                        "key": key,
                        "slot": slot,
                        "label": label,
                        "kind": "reminder",
                        "title": f"🔔 实习签到提醒：{label}",
                        "message": (
                            f"到 {slot} 了，打开学习通/实习系统完成{label}，"
                            "本人确认签到。签完运行 `signin-reminder checkin` 记一笔。"
                        ),
                    }
                )
    return events


def nearest_slot(config: dict, now: datetime) -> dict:
    """为手动打卡挑选时段：优先已到时间且未打卡的最近一个，否则取最近的时段。"""
    today = now.date()
    candidates = []
    for reminder in config["reminders"]:
        due_at = datetime.combine(today, parse_time(reminder["time"]))
        candidates.append((abs((now - due_at).total_seconds()), reminder))
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def day_status(config: dict, store: Store, day: date, now: datetime | None = None) -> list[dict]:
    """某一天每个时段的状态：done / pending（未到时间）/ missed（已过且未打卡）。"""
    now = now or datetime.now()
    rows = []
    for reminder in config["reminders"]:
        slot, label = reminder["time"], reminder["label"]
        record = store.get_checkin(day.isoformat(), slot)
        if record:
            status = "done"
        elif day < now.date() or (
            day == now.date() and now >= datetime.combine(day, parse_time(slot))
        ):
            status = "missed"
        else:
            status = "pending"
        rows.append(
            {"slot": slot, "label": label, "status": status, "record": record}
        )
    return rows


def _is_complete_day(config: dict, store: Store, day: date) -> bool:
    return all(
        store.get_checkin(day.isoformat(), r["time"]) for r in config["reminders"]
    )


def compute_stats(config: dict, store: Store, today: date | None = None) -> dict:
    """连续打卡统计：以「当天全部时段都打卡」为完整一天。"""
    today = today or date.today()
    internship = config.get("internship", {})
    start = parse_date(internship.get("start_date", ""), "start_date")
    end = parse_date(internship.get("end_date", ""), "end_date")

    # 统计范围：实习开始（或最早记录）到今天（或实习结束，取较早者）。
    records = store.all_checkins()
    if start is None and records:
        start = min(date.fromisoformat(r["date"]) for r in records)
    range_start = start or today
    range_end = min(today, end) if end else today

    complete_days: set[date] = set()
    day = range_start
    while day <= range_end:
        if _is_complete_day(config, store, day):
            complete_days.add(day)
        day += timedelta(days=1)

    # 当前连续：从今天往前数；今天还没打满不算断，从昨天起数。
    current_streak = 0
    cursor = today if today in complete_days else today - timedelta(days=1)
    while cursor in complete_days:
        current_streak += 1
        cursor -= timedelta(days=1)

    longest_streak = 0
    run = 0
    day = range_start
    while day <= range_end:
        run = run + 1 if day in complete_days else 0
        longest_streak = max(longest_streak, run)
        day += timedelta(days=1)

    total_days = max((range_end - range_start).days + 1, 0) if range_end >= range_start else 0
    return {
        "total_checkins": len(records),
        "complete_days": len(complete_days),
        "total_days": total_days,
        "completion_rate": (len(complete_days) / total_days) if total_days else 0.0,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "range_start": range_start.isoformat(),
        "range_end": range_end.isoformat(),
    }
