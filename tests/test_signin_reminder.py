"""单元测试：python -m unittest discover -s tests -v"""

import copy
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from signin_reminder.config import (
    DEFAULT_CONFIG,
    ConfigError,
    load_config,
    validate_config,
    write_default_config,
)
from signin_reminder.notify import build_webhook_payload, notify_all
from signin_reminder.scheduler import compute_stats, day_status, due_events
from signin_reminder.store import Store


def make_config(**overrides):
    config = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in overrides.items():
        config[key] = value
    return validate_config(config)


class ConfigTest(unittest.TestCase):
    def test_default_config_valid(self):
        config = make_config()
        self.assertEqual([r["time"] for r in config["reminders"]], ["13:50", "20:00"])

    def test_bad_time_rejected(self):
        with self.assertRaises(ConfigError):
            make_config(reminders=[{"time": "25:00", "label": "x"}])

    def test_duplicate_time_rejected(self):
        with self.assertRaises(ConfigError):
            make_config(
                reminders=[{"time": "13:50"}, {"time": "13:50"}]
            )

    def test_end_before_start_rejected(self):
        with self.assertRaises(ConfigError):
            make_config(
                internship={"start_date": "2027-05-20", "end_date": "2026-12-18"}
            )

    def test_webhook_enabled_requires_url(self):
        config = copy.deepcopy(DEFAULT_CONFIG)
        config["channels"]["webhook"] = {"enabled": True, "type": "wecom", "url": ""}
        with self.assertRaises(ConfigError):
            validate_config(config)

    def test_write_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            write_default_config(path)
            with self.assertRaises(ConfigError):
                write_default_config(path)  # 已存在不覆盖
            config, loaded_path = load_config(path)
            self.assertEqual(loaded_path, path)
            self.assertEqual(config["grace_minutes"], 30)


class StoreTest(unittest.TestCase):
    def test_checkin_idempotent_and_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "checkins.json"
            store = Store(path)
            when = datetime(2026, 12, 18, 13, 52)
            first = store.add_checkin("13:50", "下午签到", when=when)
            again = store.add_checkin("13:50", "下午签到", when=when + timedelta(minutes=5))
            self.assertEqual(first, again)
            self.assertEqual(len(Store(path).all_checkins()), 1)

    def test_sent_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "checkins.json")
            day = date(2026, 12, 18)
            self.assertFalse(store.was_sent(day, "13:50"))
            store.mark_sent(day, "13:50")
            self.assertTrue(store.was_sent(day, "13:50"))


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "checkins.json")
        self.config = make_config(
            internship={"start_date": "2026-12-18", "end_date": "2027-05-20"}
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_event_before_time(self):
        events = due_events(self.config, self.store, datetime(2026, 12, 18, 13, 49))
        self.assertEqual(events, [])

    def test_reminder_at_time(self):
        events = due_events(self.config, self.store, datetime(2026, 12, 18, 13, 50))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["kind"], "reminder")
        self.assertEqual(events[0]["slot"], "13:50")

    def test_missed_after_grace(self):
        events = due_events(self.config, self.store, datetime(2026, 12, 18, 14, 25))
        self.assertEqual([e["kind"] for e in events], ["missed"])

    def test_no_event_after_checkin(self):
        self.store.add_checkin("13:50", "下午签到", when=datetime(2026, 12, 18, 13, 51))
        events = due_events(self.config, self.store, datetime(2026, 12, 18, 14, 25))
        self.assertEqual(events, [])

    def test_no_event_outside_internship(self):
        # 实习结束次日不再提醒
        events = due_events(self.config, self.store, datetime(2027, 5, 21, 13, 50))
        self.assertEqual(events, [])
        # 实习开始前不提醒
        events = due_events(self.config, self.store, datetime(2026, 12, 17, 13, 50))
        self.assertEqual(events, [])

    def test_sent_event_not_repeated(self):
        now = datetime(2026, 12, 18, 13, 50)
        self.store.mark_sent(now.date(), "13:50")
        self.assertEqual(due_events(self.config, self.store, now), [])

    def test_day_status(self):
        self.store.add_checkin("13:50", "下午签到", when=datetime(2026, 12, 18, 13, 51))
        rows = day_status(
            self.config, self.store, date(2026, 12, 18), now=datetime(2026, 12, 18, 15, 0)
        )
        self.assertEqual([r["status"] for r in rows], ["done", "pending"])


class StatsTest(unittest.TestCase):
    def test_streaks_and_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "checkins.json")
            config = make_config(
                internship={"start_date": "2026-12-14", "end_date": "2027-05-20"}
            )
            # 12-14、15、16 完整打卡，17 只打一次，18（今天）完整
            for day in (14, 15, 16, 18):
                for slot, label in (("13:50", "下午签到"), ("20:00", "晚上签到")):
                    store.add_checkin(
                        slot, label, when=datetime(2026, 12, day, int(slot[:2]), int(slot[3:]))
                    )
            store.add_checkin("13:50", "下午签到", when=datetime(2026, 12, 17, 13, 55))
            stats = compute_stats(config, store, today=date(2026, 12, 18))
            self.assertEqual(stats["complete_days"], 4)
            self.assertEqual(stats["total_days"], 5)
            self.assertEqual(stats["current_streak"], 1)
            self.assertEqual(stats["longest_streak"], 3)
            self.assertAlmostEqual(stats["completion_rate"], 0.8)


class NotifyTest(unittest.TestCase):
    def test_webhook_payloads(self):
        self.assertEqual(
            build_webhook_payload("wecom", "标题", "正文"),
            {"msgtype": "text", "text": {"content": "标题\n正文"}},
        )
        self.assertEqual(
            build_webhook_payload("feishu", "标题", "正文"),
            {"msg_type": "text", "content": {"text": "标题\n正文"}},
        )
        self.assertEqual(
            build_webhook_payload("generic", "标题", "正文"),
            {"title": "标题", "message": "正文"},
        )

    def test_terminal_channel(self):
        config = make_config()
        results = notify_all(config, "测试", "内容")
        self.assertEqual(results, [("terminal", True, "ok")])


if __name__ == "__main__":
    unittest.main()
