"""用假 LLM 驗證 Orchestrator 主循環：工具呼叫 → HITL 拒絕自我確認 → 數值校驗。"""
import json
from types import SimpleNamespace as NS

from openai.types.chat import ChatCompletionMessageToolCall

from harbourprofit.session import Session
from harbourprofit.agent.orchestrator import Orchestrator


def tc(i, name, args):
    return ChatCompletionMessageToolCall(id=f"c{i}", type="function", function={"name": name, "arguments": json.dumps(args)})


class FakeLLM:
    def __init__(self, script):
        self.script = list(script)
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kw):
        msg = self.script.pop(0)
        return NS(choices=[NS(message=msg)])


def test_loop_and_guards():
    s = Session.load()
    o = Orchestrator(s)
    o.client = FakeLLM([
        NS(content="", tool_calls=[tc(1, "map_and_audit_costs", {})]),
        NS(content="", tool_calls=[tc(2, "confirm_anomaly", {"anomaly_id": "RET-SKU-A-HKTVmall", "decision": "abnormal"})]),
        NS(content="SKU-A 退貨率 9.5%，請確認。", tool_calls=None),
        # 第二輪：用戶回答後
        NS(content="", tool_calls=[tc(3, "confirm_anomaly", {"anomaly_id": "RET-SKU-A-HKTVmall", "decision": "abnormal"})]),
        NS(content="", tool_calls=[tc(4, "build_profit_bridge", {"sku": "SKU-A"})]),
        NS(content="SKU-A 真實淨利率 -4.05%，虧損 HK$88,888。", tool_calls=None),
        NS(content="SKU-A 真實淨利率 -4.05%。", tool_calls=None),   # 被校驗後重寫
    ])
    r1 = o.chat("開始分析")
    assert [c["status"] for c in r1["tool_calls"]] == ["needs_confirmation", "rejected"]
    r2 = o.chat("是，HKTVmall 倉庫碰撞")
    assert r2["tool_calls"][0]["status"] is None or r2["tool_calls"][0]["status"] != "rejected"
    assert "88,888" not in r2["answer"] and "-4.05" in r2["answer"]
    assert s.audit.verify()
