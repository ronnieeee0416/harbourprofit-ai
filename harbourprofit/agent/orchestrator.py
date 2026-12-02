"""HarbourProfit Orchestrator：LLM 只負責意圖識別與工具路由；所有數字來自確定性工具。

支援任何 OpenAI 兼容 API（環境變數）：
  OPENAI_API_KEY   必填（無則自動進入離線規則路由模式，Demo 仍可跑）
  OPENAI_BASE_URL  例：https://api.deepseek.com  或  https://dashscope.aliyuncs.com/compatible-mode/v1
  HP_MODEL         例：deepseek-chat / qwen-plus / gpt-4o-mini
"""
from __future__ import annotations

import json
import os
import re

from ..session import Session
from ..tools.cost_mapping import map_and_audit_costs, confirm_anomaly
from ..tools.profit_bridge import build_profit_bridge
from ..tools.margin_sim import simulate_margin_actions
from ..tools.esg_grant import generate_esg_and_grant_pack
from .guard import ungrounded_numbers
from .prompts import SYSTEM_PROMPT
from .schemas import TOOLS

MAX_STEPS = 8


def compact(result):
    """送回 LLM 前精簡結果（去掉長追溯表），節省 token；完整結果保存在 Session 供 UI/審計使用。"""
    if not isinstance(result, dict):
        return result
    drop = {"trace", "schedule", "best_schedule", "curve", "components", "lines"}

    def walk(o):
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items() if k not in drop}
        if isinstance(o, list):
            return [walk(v) for v in o[:20]]
        return o
    return walk(result)


class Orchestrator:
    def __init__(self, session: Session, model: str | None = None):
        self.session = session
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.awaiting_confirmation: set[str] = set()
        self.user_turn_since_question = False
        self.tool_outputs_this_turn: list = []
        self.model = model or os.getenv("HP_MODEL", "gpt-4o-mini")
        self.client = None
        if os.getenv("OPENAI_API_KEY"):
            from openai import OpenAI
            self.client = OpenAI(base_url=os.getenv("OPENAI_BASE_URL") or None)

    # ---------------- 工具執行 ----------------
    def _exec(self, name: str, args: dict, actor: str = "llm") -> dict:
        s = self.session
        self.session.audit.log("orchestrator", "tool_call", {"tool": name, "args": args}, actor=actor)
        try:
            if name == "map_and_audit_costs":
                out = map_and_audit_costs(s)
                self.awaiting_confirmation = {q["id"] for q in out["pending_questions"]}
                self.user_turn_since_question = False
            elif name == "confirm_anomaly":
                aid = args.get("anomaly_id")
                if aid in self.awaiting_confirmation and not self.user_turn_since_question:
                    out = {"status": "rejected", "reason": "用戶尚未回答此異常追問，禁止代為確認。請先向用戶提問。"}
                else:
                    out = confirm_anomaly(s, aid, args.get("decision"), args.get("note", ""), actor="user_via_llm")
                    self.awaiting_confirmation.discard(aid)
                    map_and_audit_costs(s)   # 立即按新判斷重算
                    out["recomputed_status"] = s.results["map_and_audit_costs"]["status"]
            elif name == "build_profit_bridge":
                if "map_and_audit_costs" not in s.results:
                    map_and_audit_costs(s)
                out = build_profit_bridge(s, args.get("sku"))
            elif name == "simulate_margin_actions":
                out = simulate_margin_actions(s, args["action"], args["sku"], **(args.get("params") or {}))
            elif name == "generate_esg_and_grant_pack":
                out = generate_esg_and_grant_pack(s, **args)
            else:
                out = {"status": "error", "reason": f"未知工具 {name}"}
        except Exception as e:  # 工具錯誤要回給 LLM，讓它向用戶解釋
            out = {"status": "error", "reason": f"{type(e).__name__}: {e}"}
        c = compact(out)
        self.tool_outputs_this_turn.append(c)
        return c

    # ---------------- 主循環 ----------------
    def chat(self, user_text: str) -> dict:
        self.messages.append({"role": "user", "content": user_text})
        self.user_turn_since_question = True
        self.tool_outputs_this_turn = []
        if self.client is None:
            return self._offline(user_text)

        calls = []
        for _ in range(MAX_STEPS):
            resp = self.client.chat.completions.create(model=self.model, messages=self.messages,
                                                       tools=TOOLS, tool_choice="auto", temperature=0)
            msg = resp.choices[0].message
            if not msg.tool_calls:
                answer = msg.content or ""
                bad = ungrounded_numbers(answer, self.tool_outputs_this_turn) if self.tool_outputs_this_turn else []
                if bad:
                    self.messages.append({"role": "assistant", "content": answer})
                    self.messages.append({"role": "user", "content":
                                          f"[系統校驗] 以下數字未出現在工具結果中：{bad}。請只使用工具回傳的數字重寫回答。"})
                    resp = self.client.chat.completions.create(model=self.model, messages=self.messages, temperature=0)
                    answer = resp.choices[0].message.content or ""
                    self.messages = self.messages[:-2]
                    bad = ungrounded_numbers(answer, self.tool_outputs_this_turn)
                    if bad:
                        answer += f"\n\n> ⚠ 數值校驗：{bad} 未能在計算引擎輸出中找到，請以儀表板數字為準。"
                self.messages.append({"role": "assistant", "content": answer})
                self.session.audit.log("orchestrator", "answer", {"ungrounded": bad}, actor="llm")
                return {"answer": answer, "tool_calls": calls}
            self.messages.append({"role": "assistant", "content": msg.content or "",
                                  "tool_calls": [tc.model_dump() for tc in msg.tool_calls]})
            for tc in msg.tool_calls:
                args = json.loads(tc.function.arguments or "{}")
                out = self._exec(tc.function.name, args)
                calls.append({"tool": tc.function.name, "args": args, "status": out.get("status") if isinstance(out, dict) else None})
                self.messages.append({"role": "tool", "tool_call_id": tc.id,
                                      "content": json.dumps(out, ensure_ascii=False, default=str)})
        return {"answer": "（已達最大推理步數，請把問題拆細一點再試）", "tool_calls": calls}

    # ---------------- 離線規則路由（無 API Key 時 Demo 仍可運行）----------------
    def _offline(self, text: str) -> dict:
        s, calls = self.session, []
        t = text.lower()
        sku = (re.search(r"sku[-\s]?([a-d])", t) or [None, None])[1]
        sku = f"SKU-{sku.upper()}" if sku else None

        def run(name, args):
            calls.append({"tool": name, "args": args})
            return self._exec(name, args, actor="rule_router")

        if self.awaiting_confirmation and any(k in text for k in ["是", "確認", "碰撞", "異常", "yes"]):
            aid = sorted(self.awaiting_confirmation)[0]
            run("confirm_anomaly", {"anomaly_id": aid, "decision": "abnormal", "note": text})
            ans = f"已記錄：{aid} 劃入異常損失，並已重算。可以輸入「利潤橋」查看結果。"
        elif self.awaiting_confirmation and any(k in text for k in ["否", "正常", "no"]):
            aid = sorted(self.awaiting_confirmation)[0]
            run("confirm_anomaly", {"anomaly_id": aid, "decision": "normal", "note": text})
            ans = f"已記錄：{aid} 視為正常營運損耗，並已重算。"
        elif any(k in text for k in ["上傳", "導入", "歸集", "分攤", "開始"]):
            out = run("map_and_audit_costs", {})
            ans = "成本歸集完成。" + ("\n" + "\n".join(q["question"] for q in out["pending_questions"]) if out["pending_questions"] else "")
        elif any(k in text for k in ["利潤", "盈虧", "虧", "瀑布", "差異"]):
            out = run("build_profit_bridge", {"sku": sku})
            if out.get("status") != "ok":
                ans = out.get("reason", "") + "\n" + "\n".join(q["question"] for q in out.get("pending_questions", []))
            else:
                ans = "\n".join(f"{o['sku']} {o['name']}：帳面毛利率 {o['book_gross_margin_pct']}%，真實淨利率 {o['real_net_margin_pct']}%（{o['flag']}）" for o in out["skus"])
        elif any(k in text for k in ["保本", "定價", "提價"]):
            out = run("simulate_margin_actions", {"action": "break_even_price", "sku": sku or "SKU-A", "params": {}})
            ans = f"{out['sku']} 現行均價 HK${out['current_avg_price']}，保本售價 HK${out['required_price']}（需調整 {out['required_change_pct']}%）。"
        elif any(k in text for k in ["清倉", "滯銷", "庫存"]):
            out = run("simulate_margin_actions", {"action": "clearance", "sku": sku or "SKU-C", "params": {}})
            ans = (f"{out['sku']} 繼續持有 {out['assumptions']['horizon_months']} 個月的持有成本 HK${out['hold_scenario']['holding_cost_total']}；"
                   f"最佳折扣 {int(out['best']['discount'] * 100)}%，NPV 較持有提升 HK${out['npv_uplift_vs_hold']}，首月回籠現金 HK${out['best']['cash_month1']}。")
        elif any(k in text for k in ["esg", "碳", "資助", "bud"]):
            out = run("generate_esg_and_grant_pack", {"project_cost_hkd": 150000})
            ans = (f"Scope 2：{out['esg']['scope2_tco2e']} tCO2e；Scope 1：{out['esg']['scope1_tco2e']} tCO2e。\n"
                   f"{out['grant']['programme']}：預計資助 HK${out['grant']['grant_amount']}，淨自付 HK${out['grant']['net_out_of_pocket']}。\n{out['grant']['disclaimer']}")
        else:
            ans = "離線模式可用指令：開始歸集 / 利潤橋 / SKU-A 保本價 / SKU-C 清倉 / ESG 資助。設定 OPENAI_API_KEY 後可自然語言對話。"
        self.messages.append({"role": "assistant", "content": ans})
        return {"answer": ans, "tool_calls": calls}
