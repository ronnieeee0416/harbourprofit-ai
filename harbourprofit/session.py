"""會話狀態：數據、參數、工具輸出與審計日誌集中存放。

設計要點：LLM 永遠不在工具之間「搬運數字」。工具結果存在 Session 裡，
下游工具直接讀取，LLM 只負責決定「下一步呼叫哪個工具、帶什麼參數」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

from .audit import AuditLog

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = [
    "skus", "purchases", "crossborder_bills", "crossborder_lines", "inventory",
    "warehouse_bills", "sales", "returns", "dispatch_log", "fleet_bills",
    "electricity", "fuel", "budget",
]


@dataclass
class Session:
    data_dir: Path
    params: dict
    data: dict = field(default_factory=dict)
    results: dict = field(default_factory=dict)      # tool_name -> 最新輸出
    decisions: dict = field(default_factory=dict)    # anomaly_id -> {"decision":..., "note":...}
    audit: AuditLog = field(default_factory=AuditLog)

    @classmethod
    def load(cls, data_dir: str | Path | None = None, params_path: str | Path | None = None) -> "Session":
        data_dir = Path(data_dir or ROOT / "data" / "sample")
        params_path = Path(params_path or ROOT / "config" / "params.yaml")
        params = yaml.safe_load(params_path.read_text(encoding="utf-8"))
        s = cls(data_dir=data_dir, params=params)
        missing = []
        for name in REQUIRED_FILES:
            p = data_dir / f"{name}.csv"
            if not p.exists():
                missing.append(name)
                continue
            s.data[name] = pd.read_csv(p, dtype={"sku": str})
        if missing:
            raise FileNotFoundError(f"缺少數據檔：{missing}")
        s.audit.log("session", "data_loaded", {"dir": str(data_dir), "files": list(s.data), "rows": {k: len(v) for k, v in s.data.items()}})
        return s

    def invalidate_downstream(self):
        for k in ["build_profit_bridge", "simulate_margin_actions", "generate_esg_and_grant_pack"]:
            self.results.pop(k, None)
