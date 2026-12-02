"""Tool 1: map_and_audit_costs — 作業成本法（ABC）歸集 + 權責發生制預提 + 審計級異常追問。

成本動因（Cost Drivers）：
  跨境運費        → 重量 KG（同一運單內）
  報關/清關費      → 申報貨值 HKD（同一運單內）
  倉租 + 倉庫電費   → 倉位佔用 CBM（平均在庫量 × 每件 CBM）
  倉內操作費       → 處理件數（出貨件數 + 退貨件數）
  尾程車隊（出貨）   → 每車次內按 KG
  逆向物流（退貨）   → 每車次內按 KG
  ESG 合規費       → 營收
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from ..money import D, r2, allocate, f
from ..session import Session

ZERO = Decimal("0")


def _anomaly_status(session: Session, aid: str):
    return session.decisions.get(aid)


def confirm_anomaly(session: Session, anomaly_id: str, decision: str, note: str = "", actor: str = "user") -> dict:
    """Human-in-the-loop：記錄用戶對異常的判斷，並使下游結果失效以便重算。"""
    if decision not in {"abnormal", "normal"}:
        raise ValueError("decision 必須為 'abnormal'（劃入異常損失）或 'normal'（視為正常營運損耗）")
    session.decisions[anomaly_id] = {"decision": decision, "note": note}
    session.audit.log("map_and_audit_costs", "anomaly_confirmed",
                      {"anomaly_id": anomaly_id, "decision": decision, "note": note}, actor=actor)
    session.invalidate_downstream()
    return {"ok": True, "anomaly_id": anomaly_id, "decision": decision}


def map_and_audit_costs(session: Session) -> dict:
    p = session.params
    d = session.data
    skus = d["skus"].set_index("sku")
    sku_list = list(skus.index)
    acc = {s: defaultdict(lambda: ZERO) for s in sku_list}   # 每 SKU 成本池
    trace = []          # 公式追溯
    anomalies = []
    accruals = []

    # ---------- 1. 銷售與淨銷量 ----------
    sales = d["sales"]
    units = {s: defaultdict(int) for s in sku_list}
    for r in sales.itertuples():
        net = int(r.units_shipped) - int(r.units_returned)
        units[r.sku]["shipped"] += int(r.units_shipped)
        units[r.sku]["returned"] += int(r.units_returned)
        units[r.sku]["net"] += net
        acc[r.sku]["revenue"] += r2(D(net) * D(r.unit_price_hkd))
        acc[r.sku]["commission"] += r2(D(net) * D(r.unit_price_hkd) * D(r.commission_rate))
        # 退貨率異常偵測
        rr = int(r.units_returned) / int(r.units_shipped) if r.units_shipped else 0
        if rr > p["return_rate_alert"]:
            aid = f"RET-{r.sku}-{r.channel}"
            anomalies.append({
                "id": aid, "type": "return_rate", "blocking": True,
                "sku": r.sku, "channel": r.channel, "value": round(rr, 4),
                "baseline": p["return_rate_baseline"],
                "question": (f"偵測到 {r.sku}（{skus.loc[r.sku, 'name']}）本月在 {r.channel} 的退貨率為 "
                             f"{rr:.1%}，遠超正常基線 {p['return_rate_baseline']:.0%}。"
                             f"是否包含物流碰撞損毀等一次性事件？請確認是否將其損毀成本劃入「異常損失」。"),
                "options": {"abnormal": "是，劃入異常損失", "normal": "否，視為正常營運損耗"},
                "decision": _anomaly_status(session, aid),
            })

    # ---------- 2. 採購成本與匯率損益 ----------
    landed_b, landed_s = {}, {}
    pur = d["purchases"]
    for s in sku_list:
        rows = pur[pur.sku == s]
        if rows.empty:
            anomalies.append({"id": f"NOPO-{s}", "type": "missing_cost", "blocking": True, "sku": s,
                              "question": f"{s} 有銷售但找不到採購單，無法計算成本，請補充採購明細。", "decision": None})
            continue
        qty = D(rows.qty.sum())
        landed_b[s] = sum(D(r.qty) * D(r.unit_cost) * D(r.fx_booked) for r in rows.itertuples()) / qty
        landed_s[s] = sum(D(r.qty) * D(r.unit_cost) * D(r.fx_settled) for r in rows.itertuples()) / qty
        for r in rows.itertuples():
            dev = float(D(r.fx_settled) / D(r.fx_booked) - 1)
            if abs(dev) > p["fx_alert_pct"]:
                anomalies.append({"id": f"FX-{r.po_id}", "type": "fx", "blocking": False, "sku": s,
                                  "value": round(dev, 4),
                                  "question": f"{r.po_id}（{r.currency}）結算匯率 {r.fx_settled} 較入帳匯率 {r.fx_booked} 偏離 {dev:+.2%}，已計入匯兌損益。",
                                  "decision": None})
        n = D(units[s]["net"])
        acc[s]["cogs_booked"] = r2(n * landed_b[s])
        acc[s]["fx_loss"] = r2(n * (landed_s[s] - landed_b[s]))
        trace.append({"sku": s, "item": "採購成本", "formula": f"淨銷量 {n} × 入帳到岸單價 {r2(landed_b[s])}", "amount": f(acc[s]['cogs_booked'])})
        trace.append({"sku": s, "item": "匯兌損益", "formula": f"淨銷量 {n} × (結算單價 {r2(landed_s[s])} − 入帳單價 {r2(landed_b[s])})", "amount": f(acc[s]['fx_loss'])})

    # ---------- 3. 跨境物流與報關（HKAS 2：計入存貨成本，隨銷售轉出）----------
    cb_lines = d["crossborder_lines"]
    cb_alloc_unit = {}
    for b in d["crossborder_bills"].itertuples():
        ln = cb_lines[cb_lines.shipment_id == b.shipment_id]
        fr = allocate(b.freight_hkd, {r.sku: r.kg for r in ln.itertuples()})
        cu = allocate(b.customs_hkd, {r.sku: r.declared_value_hkd for r in ln.itertuples()})
        for r in ln.itertuples():
            cb_alloc_unit[r.sku] = (fr[r.sku] + cu[r.sku]) / D(r.qty)
            trace.append({"sku": r.sku, "item": "跨境運費+報關（運單）",
                          "formula": f"{b.shipment_id}: 運費 {fr[r.sku]}（按KG）+ 報關 {cu[r.sku]}（按貨值）÷ {r.qty} 件",
                          "amount": f(fr[r.sku] + cu[r.sku])})
    for s in sku_list:
        acc[s]["crossborder"] = r2(D(units[s]["net"]) * cb_alloc_unit.get(s, ZERO))

    # ---------- 4. 香港倉租、倉庫電費、倉內操作 ----------
    inv = d["inventory"].set_index("sku")
    cbm = {s: D(inv.loc[s, "avg_on_hand_units"]) * D(skus.loc[s, "cbm_per_unit"]) for s in sku_list}
    elec = d["electricity"]
    wh_elec = D(elec[elec.allocate_to_sku == 1].amount_hkd.sum())
    for w in d["warehouse_bills"].itertuples():
        rent = allocate(D(w.rent_hkd) + wh_elec, cbm)
        handled = {s: units[s]["shipped"] + units[s]["returned"] for s in sku_list}
        hand = allocate(w.handling_hkd, handled)
        for s in sku_list:
            acc[s]["warehouse"] += rent[s] + hand[s]
            trace.append({"sku": s, "item": "倉租+倉庫電費", "formula": f"({w.rent_hkd}+{wh_elec}) × {r2(cbm[s])} CBM ÷ {r2(sum(cbm.values()))} CBM", "amount": f(rent[s])})
            trace.append({"sku": s, "item": "倉內操作費", "formula": f"{w.handling_hkd} × {handled[s]} 件 ÷ {sum(handled.values())} 件", "amount": f(hand[s])})

    # ---------- 5. 本地車隊（含權責發生制預提）----------
    disp = d["dispatch_log"]
    bills = d["fleet_bills"].set_index("trip_id")
    avg_fee = {t: D(g.fee_hkd.mean()) for t, g in d["fleet_bills"].groupby("trip_type")}
    for tid, g in disp.groupby("trip_id"):
        ttype = g.trip_type.iloc[0]
        if tid in bills.index:
            fee = D(bills.loc[tid, "fee_hkd"])
        else:
            fee = r2(avg_fee[ttype])
            accruals.append({"trip_id": tid, "trip_type": ttype, "date": g.date.iloc[0], "accrued_hkd": f(fee),
                             "basis": f"同類車次平均收費 {r2(avg_fee[ttype])}",
                             "journal": f"Dr 配送費用 {fee} / Cr 應計費用 {fee}"})
        alloc = allocate(fee, {r.sku: r.kg for r in g.itertuples()})
        key = "last_mile" if ttype == "outbound" else "reverse_logistics"
        for s, v in alloc.items():
            acc[s][key] += v

    # ---------- 6. 退貨損耗（含異常判斷）----------
    ret = d["returns"]
    for r in ret.itertuples():
        unit_cost = landed_s.get(r.sku, ZERO) + cb_alloc_unit.get(r.sku, ZERO)
        loss = r2(D(r.units_damaged) * unit_cost)
        aid = f"RET-{r.sku}-{r.channel}"
        dec = session.decisions.get(aid, {}).get("decision")
        bucket = "abnormal_loss" if dec == "abnormal" else "damage_loss"
        acc[r.sku][bucket] += loss
        acc[r.sku]["reshelving"] += r2(D(r.units_returned - r.units_damaged) * D(p["reshelving_cost_per_unit"]))
        trace.append({"sku": r.sku, "item": "退貨損毀" + ("（異常）" if bucket == "abnormal_loss" else ""),
                      "formula": f"{r.channel}: 損毀 {r.units_damaged} 件 × 單位成本 {r2(unit_cost)}", "amount": f(loss)})

    # ---------- 7. 輕量碳 / 合規成本 ----------
    ef = p["emission_factors"]
    wh_kwh = elec[elec.allocate_to_sku == 1]
    t_co2 = sum(D(r.kwh) * D(ef[r.utility]["value"]) for r in wh_kwh.itertuples()) / D(1000)
    carbon_cost = r2(t_co2 * D(p["shadow_carbon_price_hkd_per_t"]))
    c_alloc = allocate(carbon_cost, cbm) if carbon_cost > 0 else {s: ZERO for s in sku_list}
    rev = {s: acc[s]["revenue"] for s in sku_list}
    esg_alloc = allocate(p["esg_compliance_fee_hkd"], rev)
    for s in sku_list:
        acc[s]["carbon_compliance"] = c_alloc[s] + esg_alloc[s]

    # ---------- 匯總 ----------
    cost_keys = ["cogs_booked", "fx_loss", "crossborder", "warehouse", "last_mile", "commission",
                 "damage_loss", "abnormal_loss", "reverse_logistics", "reshelving", "carbon_compliance"]
    table = []
    for s in sku_list:
        a = acc[s]
        total_cost = sum(a[k] for k in cost_keys)
        row = {"sku": s, "name": skus.loc[s, "name"], **{k: v for k, v in units[s].items()},
               "revenue": f(a["revenue"]), **{k: f(a[k]) for k in cost_keys},
               "total_cost": f(total_cost), "net_contribution": f(a["revenue"] - total_cost),
               "landed_unit_booked": f(landed_b.get(s, 0)), "landed_unit_settled": f(landed_s.get(s, 0)),
               "crossborder_per_unit": f(cb_alloc_unit.get(s, 0)), "cbm_occupied": float(round(cbm[s], 3)),
               "return_rate": round(units[s]["returned"] / units[s]["shipped"], 4) if units[s]["shipped"] else 0}
        table.append(row)

    pending = [a for a in anomalies if a["blocking"] and not a["decision"]]
    status = "needs_confirmation" if pending else "ok"
    result = {
        "status": status,
        "period": p["period"],
        "pending_questions": [{"id": a["id"], "question": a["question"], "options": a.get("options")} for a in pending],
        "anomalies": anomalies,
        "accruals": accruals,
        "sku_costs": table,
        "trace": trace,
        "control_totals": _control_totals(d, acc, sku_list, accruals),
    }
    session.results["map_and_audit_costs"] = result
    session.audit.log("map_and_audit_costs", "run", {"status": status, "pending": [a["id"] for a in pending],
                                                      "accruals": len(accruals), "control_totals": result["control_totals"]})
    return result


def _control_totals(d, acc, sku_list, accruals) -> dict:
    """勾稽檢查：分攤合計必須等於帳單合計（+ 預提）。"""
    elec = d["electricity"]
    expect_wh = D(d["warehouse_bills"].rent_hkd.sum()) + D(d["warehouse_bills"].handling_hkd.sum()) + D(elec[elec.allocate_to_sku == 1].amount_hkd.sum())
    got_wh = sum(acc[s]["warehouse"] for s in sku_list)
    expect_fleet = D(d["fleet_bills"].fee_hkd.sum()) + sum(D(str(a["accrued_hkd"])) for a in accruals)
    got_fleet = sum(acc[s]["last_mile"] + acc[s]["reverse_logistics"] for s in sku_list)
    return {
        "warehouse_billed": f(expect_wh), "warehouse_allocated": f(got_wh), "warehouse_ok": r2(expect_wh) == r2(got_wh),
        "fleet_billed_plus_accrued": f(expect_fleet), "fleet_allocated": f(got_fleet), "fleet_ok": r2(expect_fleet) == r2(got_fleet),
    }
