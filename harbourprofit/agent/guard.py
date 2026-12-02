"""數值接地檢查（Numeric Grounding Guard）：
抽取 LLM 最終回答中的所有數字，逐一核對是否出現在本輪工具輸出中。
任何「憑空出現」的數字都會被標記，Orchestrator 會要求 LLM 改正一次，仍不通過則在回答末尾加警示。
"""
from __future__ import annotations

import json
import re

NUM_RE = re.compile(r"(?<![A-Za-z\-])[-−]?\d[\d,]*(?:\.\d+)?")
IGNORE = {str(i) for i in range(0, 13)} | {"2025", "2026", "2027", "100"}


def _norm(x: float) -> set[str]:
    out = set()
    for v in (x, x * 100, x / 100):
        for nd in (0, 1, 2):
            out.add(f"{round(v, nd):.{nd}f}")
    return out


def collect_numbers(obj) -> set[str]:
    nums: set[str] = set()

    def walk(o):
        if isinstance(o, bool):
            return
        if isinstance(o, (int, float)):
            nums.update(_norm(float(o)))
        elif isinstance(o, str):
            for m in NUM_RE.findall(o):
                try:
                    nums.update(_norm(float(m.replace(",", "").replace("−", "-"))))
                except ValueError:
                    pass
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)

    walk(obj)
    return nums


def ungrounded_numbers(answer: str, tool_outputs: list) -> list[str]:
    allowed = collect_numbers(tool_outputs)
    # 同時允許 SKU 編號、日期等
    bad = []
    for m in NUM_RE.findall(answer):
        raw = m.replace(",", "").replace("−", "-")
        if raw.lstrip("-") in IGNORE:
            continue
        try:
            v = float(raw)
        except ValueError:
            continue
        cands = {f"{round(v, nd):.{nd}f}" for nd in (0, 1, 2)} | {f"{round(abs(v), nd):.{nd}f}" for nd in (0, 1, 2)}
        if not (cands & allowed):
            bad.append(m)
    return bad


if __name__ == "__main__":
    print(ungrounded_numbers("淨利率為 -4.05%，需提價 7.7%", [{"a": -4.05, "b": 7.67}]))
    print(json.dumps(ungrounded_numbers("虧損 HK$99,999", [{"a": 1}])))
