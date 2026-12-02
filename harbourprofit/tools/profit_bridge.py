"""Tool 2: build_profit_bridge — 全鏈路利潤橋（Waterfall）+ 差異分析（Variance Analysis）。

差異分析（以預算單位成本為「全成本」口徑）：
  售價差異  Price Variance  = (AP − BP) × AQ
  銷量差異  Volume Variance = (AQ − BQ) × (BP − BC)
  成本差異  Cost Variance   = (BC − AC) × AQ
  三者之和 ≡ 實際貢獻 − 預算貢獻（恆等式，單元測試覆蓋）
"""
from __future__ import annotations

from ..money import D, r2, f
from ..session import Session

STEPS = [
    ("帳面毛營收", ["revenue"], +1),
    ("採購與匯率損益", ["cogs_booked", "fx_loss"], -1),
    ("跨境物流與報關", ["crossborder"], -1),
    ("香港倉租與尾程配送", ["warehouse", "last_mile"], -1),
    ("平台抽成與退貨損耗", ["commission", "damage_loss", "reverse_logistics", "reshelving"], -1),
    ("異常損失（已確認）", ["abnormal_loss"], -1),
    ("輕量碳/合規成本", ["carbon_compliance"], -1),
]


class PendingConfirmation(Exception):
    pass


def _bridge(row: dict) -> list[dict]:
    steps = []
    for label, keys, sign in STEPS:
        amt = sum(D(row[k]) for k in keys)
        if label.startswith("異常") and amt == 0:
            continue
        steps.append({"label": label, "amount": f(sign * amt), "measure": "relative",
                      "components": {k: row[k] for k in keys}})
    net = sum(D(s["amount"]) for s in steps)
    steps.append({"label": "真實貢獻淨利", "amount": f(net), "measure": "total"})
    return steps


def build_profit_bridge(session: Session, sku: str | None = None) -> dict:
    t1 = session.results.get("map_and_audit_costs")
    if t1 is None:
        raise PendingConfirmation("請先執行 map_and_audit_costs")
    if t1["status"] != "ok":
        return {"status": "blocked", "reason": "仍有待用戶確認的異常，為避免錯誤結論暫不生成利潤橋。",
                "pending_questions": t1["pending_questions"]}

    budget = session.data["budget"].set_index("sku")
    rows = t1["sku_costs"] if sku is None else [r for r in t1["sku_costs"] if r["sku"] == sku]
    if not rows:
        return {"status": "error", "reason": f"找不到 {sku}"}

    out = []
    for r in rows:
        rev = D(r["revenue"])
        bridge = _bridge(r)
        net = D(bridge[-1]["amount"])
        book_gp = rev - D(r["cogs_booked"])
        aq = D(r["net"])
        ap = rev / aq
        ac = D(r["total_cost"]) / aq
        var = None
        if r["sku"] in budget.index:
            b = budget.loc[r["sku"]]
            bq, bp, bc = D(b.budget_units), D(b.budget_price_hkd), D(b.budget_unit_cost_hkd)
            pv, vv, cv = (ap - bp) * aq, (aq - bq) * (bp - bc), (bc - ac) * aq
            var = {"price_variance": f(pv), "volume_variance": f(vv), "cost_variance": f(cv),
                   "total_variance": f(pv + vv + cv),
                   "actual_contribution": f(net), "budget_contribution": f(bq * (bp - bc)),
                   "inputs": {"AQ": int(aq), "AP": f(ap), "AC": f(ac), "BQ": int(bq), "BP": f(bp), "BC": f(bc)}}
        underlying = net + D(r["abnormal_loss"])
        out.append({
            "sku": r["sku"], "name": r["name"],
            "book_gross_margin_pct": float(round(book_gp / rev * 100, 2)),
            "real_net_margin_pct": float(round(net / rev * 100, 2)),
            "underlying_net_margin_pct": float(round(underlying / rev * 100, 2)),
            "real_net_contribution": f(net),
            "waterfall": bridge,
            "variance": var,
            "flag": "隱性虧損" if book_gp > 0 and net < 0 else ("虧損" if net < 0 else "盈利"),
        })

    total_rev = sum(D(r["revenue"]) for r in rows)
    total_net = sum(D(o["real_net_contribution"]) for o in out)
    result = {
        "status": "ok",
        "period": t1["period"],
        "skus": out,
        "portfolio": {"revenue": f(total_rev), "real_net_contribution": f(total_net),
                      "real_net_margin_pct": float(round(total_net / total_rev * 100, 2)),
                      "hidden_loss_skus": [o["sku"] for o in out if o["flag"] in ("隱性虧損", "虧損")]},
    }
    session.results["build_profit_bridge"] = result
    session.audit.log("build_profit_bridge", "run", {"sku": sku, "portfolio": result["portfolio"]})
    return result
