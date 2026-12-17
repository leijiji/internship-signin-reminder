"""命令行入口：init / run / checkin / status / test。"""

from __future__ import annotations

import argparse
import sys
import time as time_module
from datetime import date, datetime

from . import __version__
from .config import (
    ConfigError,
    load_config,
    parse_time,
    resolve_data_file,
    write_default_config,
)
from .notify import notify_all
from .scheduler import compute_stats, day_status, due_events, in_internship_range, nearest_slot
from .store import Store


def _load(args) -> tuple[dict, Store]:
    config, config_path = load_config(args.config)
    return config, Store(resolve_data_file(config, config_path))


def _report_results(results: list[tuple[str, bool, str]]) -> bool:
    ok = True
    for name, success, detail in results:
        print(f"  [{'✓' if success else '✗'}] {name}: {detail}")
        ok = ok and success
    return ok


def cmd_init(args) -> int:
    path = write_default_config(args.config, force=args.force)
    print(f"已生成配置文件：{path}")
    print("改好实习起止日期、提醒时间和通知渠道后，运行 `signin-reminder test` 验证，")
    print("再运行 `signin-reminder run` 开始常驻提醒。")
    return 0


def cmd_test(args) -> int:
    config, _store = _load(args)
    print("向已启用渠道发送测试通知：")
    results = notify_all(
        config,
        "✅ 实习签到提醒助手：测试通知",
        "渠道配置成功。之后到点会这样提醒你本人签到（只提醒，不代签）。",
    )
    return 0 if _report_results(results) else 1


def _tick(config: dict, store: Store, now: datetime) -> int:
    """检查并发送到期提醒，返回发送条数。"""
    sent = 0
    for event in due_events(config, store, now):
        print(f"[{now:%H:%M:%S}] {event['title']}")
        results = notify_all(config, event["title"], event["message"])
        _report_results(results)
        # 无论渠道成败都记为已发送，避免每分钟刷屏；失败原因已打印。
        store.mark_sent(now.date(), event["key"])
        sent += 1
    return sent


def cmd_run(args) -> int:
    config, store = _load(args)
    today = date.today()
    if not in_internship_range(config, today):
        print("今天不在实习日期范围内，不发送提醒。")
        if args.once:
            return 0
    if args.once:
        count = _tick(config, store, datetime.now())
        print(f"本次检查完成，发送 {count} 条提醒。")
        return 0
    times = "、".join(r["time"] for r in config["reminders"])
    print(f"常驻提醒已启动（每天 {times}，Ctrl+C 退出）。只提醒，不代签。")
    try:
        while True:
            _tick(config, store, datetime.now())
            time_module.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n已停止提醒。")
    return 0


def cmd_checkin(args) -> int:
    config, store = _load(args)
    now = datetime.now()
    if args.slot:
        slot = parse_time(args.slot).strftime("%H:%M")
        match = [r for r in config["reminders"] if r["time"] == slot]
        label = match[0]["label"] if match else f"{slot} 签到"
    else:
        reminder = nearest_slot(config, now)
        slot, label = reminder["time"], reminder["label"]
    already = store.get_checkin(now.date().isoformat(), slot)
    record = store.add_checkin(slot, label, when=now, note=args.note or "")
    if already:
        print(f"今天 {slot}（{label}）已经打过卡了：{already['checked_at']}")
    else:
        stats = compute_stats(config, store)
        print(f"✅ 已记录打卡：{record['date']} {slot} {label}")
        print(f"   当前连续完整打卡 {stats['current_streak']} 天，累计 {stats['total_checkins']} 次。")
    return 0


def cmd_status(args) -> int:
    config, store = _load(args)
    today = date.today()
    print(f"📅 今天 {today.isoformat()}（{'实习期内' if in_internship_range(config, today) else '不在实习期内'}）")
    icons = {"done": "✅ 已打卡", "pending": "⏳ 未到时间", "missed": "⚠️ 已过未打卡"}
    for row in day_status(config, store, today):
        extra = f"（{row['record']['checked_at'][11:16]}）" if row["record"] else ""
        print(f"  {row['slot']} {row['label']}：{icons[row['status']]}{extra}")
    stats = compute_stats(config, store)
    print(
        f"📊 {stats['range_start']} ~ {stats['range_end']}："
        f"完整打卡 {stats['complete_days']}/{stats['total_days']} 天"
        f"（{stats['completion_rate']:.0%}），累计 {stats['total_checkins']} 次"
    )
    print(f"🔥 当前连续 {stats['current_streak']} 天，最长连续 {stats['longest_streak']} 天")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="signin-reminder",
        description="实习签到提醒助手：到点提醒你本人签到，记录打卡，只提醒不代签。",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-c", "--config", help="配置文件路径（默认 ~/.signin-reminder/config.json）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="生成默认配置文件")
    p_init.add_argument("--force", action="store_true", help="覆盖已有配置")
    p_init.set_defaults(func=cmd_init)

    p_run = sub.add_parser("run", help="常驻运行，到点发送提醒")
    p_run.add_argument("--once", action="store_true", help="只检查一次（适合配合 cron/计划任务）")
    p_run.add_argument("--interval", type=int, default=20, help="检查间隔秒数（默认 20）")
    p_run.set_defaults(func=cmd_run)

    p_checkin = sub.add_parser("checkin", help="记录一次手动打卡")
    p_checkin.add_argument("--slot", help="时段 HH:MM（默认取离现在最近的提醒时段）")
    p_checkin.add_argument("--note", help="备注")
    p_checkin.set_defaults(func=cmd_checkin)

    sub.add_parser("status", help="查看今日状态与连续打卡统计").set_defaults(func=cmd_status)
    sub.add_parser("test", help="向已启用渠道发送测试通知").set_defaults(func=cmd_test)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
