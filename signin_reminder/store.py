"""打卡记录存储：一个 JSON 文件，结构清晰、方便备份和查看。

文件结构：
{
  "checkins": [
    {"date": "2026-12-18", "slot": "13:50", "label": "下午签到",
     "checked_at": "2026-12-18T13:52:03", "note": ""}
  ],
  "sent": {"2026-12-18": ["13:50", "13:50#missed"]}
}
sent 记录当天已发出的提醒，避免常驻进程重复推送。
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._data = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return {"checkins": [], "sent": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # 记录文件损坏时不丢历史：改名备份后从空开始。
            backup = self.path.with_suffix(self.path.suffix + ".bak")
            try:
                self.path.replace(backup)
            except OSError:
                pass
            return {"checkins": [], "sent": {}}
        if not isinstance(data, dict):
            return {"checkins": [], "sent": {}}
        data.setdefault("checkins", [])
        data.setdefault("sent", {})
        return data

    def save(self) -> None:
        """原子写入，避免进程被杀时写坏文件。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # ---- 打卡 ----
    def add_checkin(
        self, slot: str, label: str, when: datetime | None = None, note: str = ""
    ) -> dict:
        """记录一次打卡；同一天同一时段重复打卡返回已有记录（幂等）。"""
        when = when or datetime.now()
        day = when.date().isoformat()
        existing = self.get_checkin(day, slot)
        if existing:
            return existing
        record = {
            "date": day,
            "slot": slot,
            "label": label,
            "checked_at": when.isoformat(timespec="seconds"),
            "note": note,
        }
        self._data["checkins"].append(record)
        self.save()
        return record

    def get_checkin(self, day: str, slot: str) -> dict | None:
        for record in self._data["checkins"]:
            if record.get("date") == day and record.get("slot") == slot:
                return record
        return None

    def checkins_on(self, day: date) -> list[dict]:
        key = day.isoformat()
        return [r for r in self._data["checkins"] if r.get("date") == key]

    def all_checkins(self) -> list[dict]:
        return list(self._data["checkins"])

    # ---- 已发送提醒去重 ----
    def was_sent(self, day: date, key: str) -> bool:
        return key in self._data["sent"].get(day.isoformat(), [])

    def mark_sent(self, day: date, key: str) -> None:
        sent = self._data["sent"].setdefault(day.isoformat(), [])
        if key not in sent:
            sent.append(key)
            # 只保留最近 60 天的发送记录，防止文件无限膨胀。
            if len(self._data["sent"]) > 60:
                for old in sorted(self._data["sent"])[:-60]:
                    del self._data["sent"][old]
            self.save()
