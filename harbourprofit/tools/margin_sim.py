"""Tool 3: simulate_margin_actions — CVP 本量利、相關成本決策、HKAS 2 可變現淨值。

三個 action：
  break_even_price : 動態保本價 / 目標淨利率反推售價 + 保本銷量
  clearance        : 繼續持有 vs 折價清倉 的 NPV 對比（逐月現金流折現）
  supplier_upgrade : 切換高良率/低碳供應商的淨利改善與投資回收期
所有輸入均來自 Tool 1 的歸集結果 + 用戶顯式給出的假設；每個假設都回傳以便審計。
"""
from __future__ import annotations

from ..money import D, f
from ..session import Session

VARIABLE_KEYS = ["cogs_booked", "fx_loss", "crossborder", "last_mile", "damage_loss", "reverse_logistics", "reshelving"]
FIXED_KEYS = ["warehouse", "carbon_compliance"]


def _row(session: Session, sku: str) -> dict:
    t1 = session.results.get("map_and_audit_costs")
    if t1 is None:
        raise ValueError("請先執行 map_and_audit_costs")
    for r in t1["sku_costs"]:
        if r["sku"] == sku:
            return r
    raise ValueError(f"找不到 {sku}")


def break_even_price(session: Session, sku: str, target_margin: float = 0.0, include_abnormal: bool = False) -> dict:
    r = _row(session, sku)
    n = D(r["net"])
    rev = D(r["revenue"])
    c = D(r["commission"]) / rev                        # 加權平台抽成率
    var_keys = VARIABLE_KEYS + (["abnormal_loss"] if include_abnormal else [])
    v = sum(D(r[k]) for k in var_keys) / n              # 每件變動成本（不含抽成）
    fixed = sum(D(r[k]) for k in FIXED_KEYS)            # 本月已分攤固定成本
    full_unit = v + fixed / n                           # 每件全成本（不含抽成）
    p_now = rev / n
    m = D(target_margin)
    if 1 - c - m <= 0:
        return {"status": "error", "reason": "目標淨利率 + 抽成率 ≥ 100%，無可行售價"}
    p_be = full_unit / (1 - c - m)
    ucm = p_now * (1 - c) - v                           # 單位邊際貢獻
    be_units = fixed / ucm if ucm > 0 else None
    return {
        "status": "ok", "action": "break_even_price", "sku": sku,
        "assumptions": {"target_margin": float(m), "include_abnormal_loss": include_abnormal,
                        "commission_rate_weighted": float(round(c, 4)), "volume_basis_units": int(n)},
        "current_avg_price": f(p_now),
        "variable_cost_per_unit": f(v), "fixed_cost_allocated": f(fixed), "full_cost_per_unit": f(full_unit),
        "required_price": f(p_be),
        "required_change_pct": float(round((p_be / p_now - 1) * 100, 2)),
        "unit_contribution_margin": f(ucm),
        "break_even_units": int(be_units) + 1 if be_units is not None else None,
        "formula": "所需售價 = 每件全成本 ÷ (1 − 抽成率 − 目標淨利率)；保本銷量 = 固定成本 ÷ 單位邊際貢獻",
    }


def clearance(session: Session, sku: str, horizon_months: int = 3, discounts: list[float] | None = None,
              elasticity: float = 15.0, base_monthly_demand: float | None = None,
              salvage_pct_of_cost: float = 0.2, annual_cost_of_capital: float | None = None) -> dict:
    """需求模型：月需求 = 基礎月銷量 × (1 + 彈性 × 折扣率)。期末未售出存貨按成本 × 殘值率處置。"""
    r = _row(session, sku)
    d = session.data
    p = session.params
    skus = d["skus"].set_index("sku")
    inv = d["inventory"].set_index("sku")
    elec = d["electricity"]
    total_cbm = sum(D(inv.loc[s, "avg_on_hand_units"]) * D(skus.loc[s, "cbm_per_unit"]) for s in inv.index)
    rent_per_cbm = (D(d["warehouse_bills"].rent_hkd.sum()) + D(elec[elec.allocate_to_sku == 1].amount_hkd.sum())) / total_cbm
    unit_cost = D(r["landed_unit_settled"]) + D(r["crossborder_per_unit"])     # 存貨帳面單位成本（HKAS 2）
    rate = D(annual_cost_of_capital if annual_cost_of_capital is not None else p["cost_of_capital_annual"]) / 12
    hold_unit_month = D(skus.loc[sku, "cbm_per_unit"]) * rent_per_cbm + unit_cost * rate
    price = D(r["revenue"]) / D(r["net"])
    c = D(r["commission"]) / D(r["revenue"])
    stock0 = int(inv.loc[sku, "closing_units"])
    base = D(base_monthly_demand if base_monthly_demand is not None else r["net"])
    discounts = discounts or [0, 0.1, 0.2, 0.3, 0.4, 0.5]

    def sim(disc):
        stock, npv, cash_m1, holding = stock0, D(0), D(0), D(0)
        dem = base * (1 + D(elasticity) * D(disc))
        sched = []
        for m in range(1, horizon_months + 1):
            hc = D(stock) * hold_unit_month
            sold = min(stock, int(dem))
            inflow = D(sold) * price * (1 - D(disc)) * (1 - c)
            stock -= sold
            cf = inflow - hc
            npv += cf / (1 + rate) ** m
            holding += hc
            if m == 1:
                cash_m1 = inflow
            sched.append({"month": m, "sold": sold, "inflow": f(inflow), "holding_cost": f(hc), "ending_stock": stock})
        salvage = D(stock) * unit_cost * D(salvage_pct_of_cost)
        npv += salvage / (1 + rate) ** horizon_months
        return {"discount": disc, "npv": f(npv), "cash_month1": f(cash_m1), "holding_cost_total": f(holding),
                "units_left": stock, "salvage_value": f(salvage), "schedule": sched}

    grid = [sim(x) for x in discounts]
    hold = next(g for g in grid if g["discount"] == 0) if 0 in discounts else sim(0)
    best = max(grid, key=lambda g: g["npv"])
    nrv_unit = price * (1 - D(best["discount"])) * (1 - c)
    writedown = max(D(0), (unit_cost - nrv_unit)) * D(stock0)
    return {
        "status": "ok", "action": "clearance", "sku": sku,
        "assumptions": {"horizon_months": horizon_months, "elasticity": elasticity, "base_monthly_demand": float(base),
                        "salvage_pct_of_cost": salvage_pct_of_cost, "monthly_cost_of_capital": float(round(rate, 5)),
                        "opening_stock": stock0, "age_days": int(inv.loc[sku, "age_days"]),
                        "demand_model": "月需求 = 基礎月銷量 × (1 + 彈性 × 折扣率)"},
        "unit_carrying_cost": f(unit_cost), "holding_cost_per_unit_month": f(hold_unit_month),
        "hold_scenario": {k: hold[k] for k in ["npv", "holding_cost_total", "units_left", "salvage_value"]},
        "best": {k: best[k] for k in ["discount", "npv", "cash_month1", "holding_cost_total", "units_left"]},
        "npv_uplift_vs_hold": f(D(best["npv"]) - D(hold["npv"])),
        "grid": [{k: g[k] for k in ["discount", "npv", "cash_month1", "holding_cost_total", "units_left"]} for g in grid],
        "best_schedule": best["schedule"],
        "hkas2_nrv": {"nrv_per_unit_at_best_price": f(nrv_unit), "carrying_cost_per_unit": f(unit_cost),
                      "writedown_required": f(writedown),
                      "note": "HKAS 2：存貨按成本與可變現淨值孰低計量；NRV 低於成本須計提減值。"},
    }


def supplier_upgrade(session: Session, sku: str, unit_cost_change_pct: float = 0.03, new_return_rate: float = 0.03,
                     new_damage_share: float = 0.2, one_off_cost: float = 30000, months: int = 12) -> dict:
    """新供應商：採購單價 +x%，但退貨率/損毀比例下降。比較每月貢獻並計算回收期。"""
    r = _row(session, sku)
    shipped = D(r["shipped"])
    price = D(r["revenue"]) / D(r["net"])
    c = D(r["commission"]) / D(r["revenue"])
    unit_cost = D(r["landed_unit_settled"]) + D(r["crossborder_per_unit"])
    damaged_now = (D(r["damage_loss"]) + D(r["abnormal_loss"])) / unit_cost if unit_cost else D(0)
    ret_now = D(r["returned"])
    rev_per_ret = (D(r["reverse_logistics"]) / ret_now) if ret_now else D(0)
    resh = D(session.params["reshelving_cost_per_unit"])
    fixed = D(r["warehouse"]) + D(r["carbon_compliance"]) + D(r["last_mile"])

    def month_profit(ret, dmg, uc):
        net = shipped - ret
        return (net * price * (1 - c) - net * uc - dmg * uc - ret * rev_per_ret - (ret - dmg) * resh - fixed)

    old = month_profit(ret_now, damaged_now, unit_cost)
    new_ret = shipped * D(new_return_rate)
    new_uc = unit_cost * (1 + D(unit_cost_change_pct))
    new = month_profit(new_ret, new_ret * D(new_damage_share), new_uc)
    gain = new - old
    payback = float(round(D(one_off_cost) / gain, 1)) if gain > 0 else None
    curve = [{"month": m, "cumulative_gain": f(gain * m - D(one_off_cost))} for m in range(0, months + 1)]
    rev_new = (shipped - new_ret) * price
    return {
        "status": "ok", "action": "supplier_upgrade", "sku": sku,
        "assumptions": {"unit_cost_change_pct": unit_cost_change_pct, "new_return_rate": new_return_rate,
                        "new_damage_share_of_returns": new_damage_share, "one_off_cost": one_off_cost},
        "monthly_profit_before": f(old), "monthly_profit_after": f(new), "monthly_gain": f(gain),
        "net_margin_before_pct": float(round(old / D(r["revenue"]) * 100, 2)),
        "net_margin_after_pct": float(round(new / rev_new * 100, 2)),
        "payback_months": payback, "curve": curve,
    }


ACTIONS = {"break_even_price": break_even_price, "clearance": clearance, "supplier_upgrade": supplier_upgrade}


def simulate_margin_actions(session: Session, action: str, sku: str, **params) -> dict:
    if action not in ACTIONS:
        return {"status": "error", "reason": f"未知 action：{action}，可選 {list(ACTIONS)}"}
    res = ACTIONS[action](session, sku, **params)
    session.results.setdefault("simulate_margin_actions", {})[f"{action}:{sku}"] = res
    session.audit.log("simulate_margin_actions", action, {"sku": sku, "params": params,
                                                           "headline": {k: v for k, v in res.items() if isinstance(v, (int, float, str))}})
    return res
