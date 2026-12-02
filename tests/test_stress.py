"""壓力測試：隨機生成 60 組極端數據，檢查不變量（分攤勾稽、利潤橋閉合、差異恆等式、無例外崩潰）。"""
import random

import pytest

from harbourprofit.session import Session
from harbourprofit.tools.cost_mapping import map_and_audit_costs, confirm_anomaly
from harbourprofit.tools.profit_bridge import build_profit_bridge
from harbourprofit.tools.margin_sim import simulate_margin_actions


def mutate(s: Session, seed: int):
    rnd = random.Random(seed)
    d = s.data
    d["purchases"]["unit_cost"] *= [rnd.uniform(0.3, 3) for _ in range(len(d["purchases"]))]
    d["purchases"]["fx_settled"] = d["purchases"]["fx_booked"] * [rnd.uniform(0.9, 1.1) for _ in range(len(d["purchases"]))]
    d["sales"]["unit_price_hkd"] *= [rnd.uniform(0.5, 2) for _ in range(len(d["sales"]))]
    d["sales"]["units_shipped"] = [max(1, int(x * rnd.uniform(0.05, 5))) for x in d["sales"]["units_shipped"]]
    d["sales"]["units_returned"] = [rnd.randint(0, max(0, x // 3)) for x in d["sales"]["units_shipped"]]
    d["warehouse_bills"]["rent_hkd"] *= rnd.uniform(0.1, 10)
    d["fleet_bills"]["fee_hkd"] = [round(rnd.uniform(1, 5000), 2) for _ in range(len(d["fleet_bills"]))]
    # 退貨明細與銷售一致
    r = d["returns"].merge(d["sales"][["sku", "channel", "units_returned"]], on=["sku", "channel"], suffixes=("_old", ""))
    r["units_damaged"] = [rnd.randint(0, x) for x in r["units_returned"]]
    d["returns"] = r[["sku", "channel", "units_returned", "units_damaged", "note"]]


@pytest.mark.parametrize("seed", range(60))
def test_invariants(seed):
    s = Session.load()
    mutate(s, seed)
    out = map_and_audit_costs(s)
    assert out["control_totals"]["warehouse_ok"] and out["control_totals"]["fleet_ok"]
    for q in out["pending_questions"]:
        confirm_anomaly(s, q["id"], random.Random(seed).choice(["abnormal", "normal"]))
    out = map_and_audit_costs(s)
    assert out["status"] == "ok"
    b = build_profit_bridge(s)
    for o in b["skus"]:
        w = o["waterfall"]
        assert abs(sum(x["amount"] for x in w[:-1]) - w[-1]["amount"]) < 0.011
        v = o["variance"]
        assert abs(v["total_variance"] - (v["actual_contribution"] - v["budget_contribution"])) < 0.05
    for sku in ["SKU-A", "SKU-C"]:
        simulate_margin_actions(s, "break_even_price", sku)
        simulate_margin_actions(s, "clearance", sku)
    assert s.audit.verify()
