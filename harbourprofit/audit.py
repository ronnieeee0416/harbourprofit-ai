"""審計日誌：每條記錄帶 SHA-256 雜湊鏈，任何事後篡改都可被 verify() 偵測。"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta

HKT = timezone(timedelta(hours=8))


@dataclass
class AuditEntry:
    seq: int
    ts: str
    actor: str          # "system" / "user" / "llm"
    tool: str
    action: str
    detail: dict
    prev_hash: str
    hash: str = ""

    def compute_hash(self) -> str:
        payload = {k: v for k, v in asdict(self).items() if k != "hash"}
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


@dataclass
class AuditLog:
    entries: list[AuditEntry] = field(default_factory=list)

    def log(self, tool: str, action: str, detail: dict | None = None, actor: str = "system") -> AuditEntry:
        prev = self.entries[-1].hash if self.entries else "GENESIS"
        e = AuditEntry(
            seq=len(self.entries) + 1,
            ts=datetime.now(HKT).isoformat(timespec="seconds"),
            actor=actor, tool=tool, action=action,
            detail=detail or {}, prev_hash=prev,
        )
        e.hash = e.compute_hash()
        self.entries.append(e)
        return e

    def verify(self) -> bool:
        prev = "GENESIS"
        for e in self.entries:
            if e.prev_hash != prev or e.compute_hash() != e.hash:
                return False
            prev = e.hash
        return True

    def to_records(self) -> list[dict]:
        return [asdict(e) for e in self.entries]
