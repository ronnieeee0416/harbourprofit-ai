from decimal import Decimal

import pytest

from harbourprofit.money import allocate, D
from harbourprofit.session import Session
from harbourprofit.tools.cost_mapping import map_and_audit_costs, confirm_anomaly
from harbourprofit.tools.profit_bridge import build_profit_bridge
from harbourprofit.tools.margin_sim import simulate_margin_actions
from harbourprofit.tools.esg_grant import generate_esg_and_grant_pack
from harbourprofit.agent.guard import ungrounded_numbers
from harbourprofit.agent.orchestrator import Orchestrator


@pytest.fixture
def s():
    return Session.load()


@pytest.fixture
def ready(s):
    map_and_audit_costs(s)
    confirm_anomaly(s, "RET-SKU-A-HKTVmall", "abnormal", "測試")
    map_and_audit_costs(s)
    return s


# ---------- 金額分攤 ----------
@pytest.mark.parametrize("total,weights", [
    (100, {"a": 1, "b": 1, "c": 1}),
    (22000.01, {"a": 36, "b": 25.2, "c": 18.3, "d": 6.5}),
    (0.05, {"a": 1, "b": 1, "c": 1, "d": 1, "e": 1, "f": 1}),
    (-999.99, {"a": 3, "b": 7}),
])
def test_allocate_sums_exactly(total, weights):
    out = allocate(total, weights)
    assert sum(out.values()) == D(total).quantize(Decimal("0.01"))


def test_allocate_zero_weights_raises():
    with pytest.raises(ValueError):
        allocate(100, {"a": 0})


# ---------- Tool 1 ----------
def test_control_totals_tie_out(s):
    r = map_and_audit_costs(s)
    ct = r["control_totals"]
    assert ct["warehouse_ok"] and ct["fleet_ok"]


def test_accruals_detected(s):
    r = map_and_audit_costs(s)
    assert {a["trip_id"] for a in r["accruals"]} == {"TR-OUT-013", "TR-OUT-014", "TR-REV-006"}


def test_return_anomaly_blocks_bridge(s):
    r = map_and_audit_costs(s)
    assert r["status"] == "needs_confirmation"
    assert build_profit_bridge(s)["status"] == "blocked"


def test_abnormal_decision_moves_loss_bucket(s):
    before = {x["sku"]: x for x in map_and_audit_costs(s)["sku_costs"]}["SKU-A"]
    confirm_anomaly(s, "RET-SKU-A-HKTVmall", "abnormal")
    after = {x["sku"]: x for x in map_and_audit_costs(s)["sku_costs"]}["SKU-A"]
    assert after["abnormal_loss"] > 0
    assert after["net_contribution"] == before["net_contribution"]   # 只是重分類，總數不變


# ---------- Tool 2 ----------
def test_waterfall_sums_to_net(ready):
    for o in build_profit_bridge(ready)["skus"]:
        steps = o["waterfall"]
        assert round(sum(x["amount"] for x in steps[:-1]), 2) == steps[-1]["amount"]


def test_variance_identity(ready):
    for o in build_profit_bridge(ready)["skus"]:
        v = o["variance"]
        assert abs(v["total_variance"] - (v["actual_contribution"] - v["budget_contribution"])) < 0.05


def test_sku_a_hidden_loss(ready):
    a = build_profit_bridge(ready, "SKU-A")["skus"][0]
    assert a["book_gross_margin_pct"] > 25 and a["real_net_margin_pct"] < 0 and a["flag"] == "隱性虧損"


# ---------- Tool 3 ----------
def test_break_even_price_zeroes_margin(ready):
    r = simulate_margin_actions(ready, "break_even_price", "SKU-A", include_abnormal=True)
    row = {x["sku"]: x for x in ready.results["map_and_audit_costs"]["sku_costs"]}["SKU-A"]
    c = row["commission"] / row["revenue"]
    p = r["required_price"]
    profit_per_unit = p * (1 - c) - r["full_cost_per_unit"] - row["abnormal_loss"] / row["net"] * 0
    assert abs(p * (1 - c) - r["full_cost_per_unit"]) < 0.02
    assert profit_per_unit > -1


def test_clearance_best_beats_hold(ready):
    r = simulate_margin_actions(ready, "clearance", "SKU-C")
    assert r["best"]["npv"] >= r["hold_scenario"]["npv"]


# ---------- Tool 4 ----------
def test_bud_ratio_and_caps(ready):
    g = generate_esg_and_grant_pack(ready, project_cost_hkd=150000)["grant"]
    assert g["grant_amount"] == 37500 and g["net_out_of_pocket"] == 112500
    g = generate_esg_and_grant_pack(ready, project_cost_hkd=5_000_000)["grant"]
    assert g["grant_amount"] == 800000                     # 單一項目上限
    g = generate_esg_and_grant_pack(ready, project_cost_hkd=1_000_000, bud_used_hkd=6_900_000)["grant"]
    assert g["grant_amount"] == 100000                     # 累計上限
    g = generate_esg_and_grant_pack(ready, project_cost_hkd=150000, target_market="Other")["grant"]
    assert g["grant_amount"] == 0


def test_scope2_clp(ready):
    e = generate_esg_and_grant_pack(ready)["esg"]
    assert e["scope2_tco2e"] == round((6800 + 1200) * 0.34 / 1000, 3)


# ---------- 審計 / 安全 ----------
def test_audit_chain_tamper_detected(ready):
    assert ready.audit.verify()
    ready.audit.entries[1].detail["status"] = "篡改"
    assert not ready.audit.verify()


def test_guard_flags_invented_numbers():
    assert ungrounded_numbers("淨利率 -4.05%，提價 7.7%", [{"a": -4.05, "b": 7.67}]) == []
    assert ungrounded_numbers("虧損 HK$99,999", [{"a": 1}]) == ["99,999"]


def test_orchestrator_cannot_self_confirm(s):
    o = Orchestrator(s)
    o.user_turn_since_question = True
    o._exec("map_and_audit_costs", {})
    out = o._exec("confirm_anomaly", {"anomaly_id": "RET-SKU-A-HKTVmall", "decision": "abnormal"})
    assert out["status"] == "rejected"


def test_ingest_validation():
    from harbourprofit.ingest import validate_fleet
    ok = {"lines": [{"trip_id": "T1", "fee_hkd": 100}, {"trip_id": "T2", "fee_hkd": 50.5}], "total_hkd": 150.5}
    assert validate_fleet(ok) == []
    bad = {"lines": [{"trip_id": "T1", "fee_hkd": 100}, {"trip_id": "T1", "fee_hkd": 60}], "total_hkd": 150}
    assert len(validate_fleet(bad)) == 2
