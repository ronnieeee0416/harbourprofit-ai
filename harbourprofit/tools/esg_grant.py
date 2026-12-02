"""Tool 4: generate_esg_and_grant_pack — 輕量 ESG 簡表（Scope 1/2）+ 港府資助匹配 + HKAS 20 會計處理。

重要：資助匹配結果僅為「初步資格篩查 + 財務精算」，最終以 HKPC / 工貿署審批為準。
規則參數全部在 config/params.yaml，政策更新時只需改配置。
"""
from __future__ import annotations

from ..money import D, r2, f
from ..session import Session


def _esg(session: Session) -> dict:
    d, ef = session.data, session.params["emission_factors"]
    rows, s2 = [], D(0)
    for r in d["electricity"].itertuples():
        t = D(r.kwh) * D(ef[r.utility]["value"]) / 1000
        s2 += t
        rows.append({"scope": 2, "source": f"{r.utility} {r.site}", "activity": f"{r.kwh} kWh",
                     "factor": f"{ef[r.utility]['value']} {ef[r.utility]['unit']} ({ef[r.utility]['year']})",
                     "tco2e": float(round(t, 3))})
    s1 = D(0)
    for r in d["fuel"].itertuples():
        k = f"{r.fuel}_vehicle"
        t = D(r.litres) * D(ef[k]["value"]) / 1000
        s1 += t
        rows.append({"scope": 1, "source": r.vehicle, "activity": f"{r.litres} L {r.fuel}",
                     "factor": f"{ef[k]['value']} {ef[k]['unit']}", "tco2e": float(round(t, 3))})
    revenue = D(d["sales"].eval("(units_shipped - units_returned) * unit_price_hkd").sum())
    total = s1 + s2
    return {
        "period": session.params["period"],
        "lines": rows,
        "scope1_tco2e": float(round(s1, 3)), "scope2_tco2e": float(round(s2, 3)), "total_tco2e": float(round(total, 3)),
        "intensity_tco2e_per_hkd_m_revenue": float(round(total / (revenue / 1_000_000), 3)) if revenue else None,
        "kwh_total": int(d["electricity"].kwh.sum()),
        "factor_sources": {k: v["source"] for k, v in ef.items()},
        "boundary_note": "Scope 3（第三方車隊、上游運輸）未納入；第三方車隊排放如需披露，應另按 Scope 3 類別 4/9 估算。",
    }


def _grant(session: Session, programme: str, project_cost_hkd: float, target_market: str, project_nature: str,
           bud_used_hkd: float, is_listed: bool, has_substantive_hk_ops: bool, useful_life_years: int) -> dict:
    g = session.params["grants"][programme]
    cost = D(project_cost_hkd)
    checks = [
        {"item": "非上市香港企業", "pass": not is_listed},
        {"item": "在港有實質業務運作", "pass": has_substantive_hk_ops},
        {"item": f"項目目標市場屬計劃範圍 {g['target_markets']}", "pass": target_market in g["target_markets"]},
        {"item": "累計資助額度尚有餘額", "pass": D(bud_used_hkd) < D(g["cumulative_cap"])},
    ]
    eligible = all(c["pass"] for c in checks)
    raw = cost * D(g["gov_ratio"])
    remaining_cap = D(g["cumulative_cap"]) - D(bud_used_hkd)
    grant = min(raw, D(g["per_project_cap"]), remaining_cap) if eligible else D(0)
    grant = r2(grant)
    net = cost - grant

    if project_nature == "capital":
        annual_dep = cost / useful_life_years
        annual_grant = grant / useful_life_years
        hkas20 = {
            "type": "與資產相關的政府補助（Grant related to assets）",
            "option_A_deferred_income": [
                f"收到資助：Dr 銀行 {grant} / Cr 遞延收益（政府補助）{grant}",
                f"每年攤銷：Dr 遞延收益 {r2(annual_grant)} / Cr 其他收益 {r2(annual_grant)}（按資產 {useful_life_years} 年可使用年期）",
            ],
            "option_B_net_off_asset": [
                f"Dr 物業、廠房及設備 {r2(cost)} / Cr 銀行 {r2(cost)}",
                f"Dr 銀行 {grant} / Cr 物業、廠房及設備 {grant}（資產淨額 {r2(net)}，年折舊 {r2(net / useful_life_years)}）",
            ],
            "annual_pnl_effect": f"兩種方法每年淨費用均為 {r2(annual_dep - annual_grant)}",
        }
    else:
        hkas20 = {
            "type": "與收益相關的政府補助（Grant related to income）",
            "entries": [
                f"Dr 應收政府補助 {grant} / Cr 其他收益（或沖減相關費用）{grant}",
                "確認時點：合理確定會遵守附帶條件且將收到補助時，按相關費用發生期間配比確認。",
            ],
        }
    return {
        "programme": g["name"], "source": g["source"], "eligible_preliminary": eligible, "checks": checks,
        "project_cost": f(cost), "gov_ratio": g["gov_ratio"], "grant_amount": f(grant),
        "net_out_of_pocket": f(net), "binding_constraint": (
            "政府資助比例" if grant == r2(raw) else ("單一項目上限" if grant == r2(D(g["per_project_cap"])) else "累計上限")) if eligible else "不符合資格",
        "hkas20": hkas20,
        "disclaimer": "以上為初步篩查與財務估算，資助項目內容是否屬可資助範圍，以 HKPC/工貿署最新指引及審批為準。",
    }


def generate_esg_and_grant_pack(session: Session, project_cost_hkd: float = 150000, target_market: str = "Mainland",
                                project_nature: str = "capital", programme: str = "BUD_general",
                                bud_used_hkd: float = 0, is_listed: bool = False, has_substantive_hk_ops: bool = True,
                                useful_life_years: int = 3) -> dict:
    esg = _esg(session)
    grant = _grant(session, programme, project_cost_hkd, target_market, project_nature, bud_used_hkd,
                   is_listed, has_substantive_hk_ops, useful_life_years)
    result = {"status": "ok", "esg": esg, "grant": grant}
    session.results["generate_esg_and_grant_pack"] = result
    session.audit.log("generate_esg_and_grant_pack", "run", {"total_tco2e": esg["total_tco2e"],
                                                             "grant": grant["grant_amount"], "programme": programme})
    return result


def esg_markdown(result: dict, company: str = "香港健思貿易有限公司") -> str:
    e = result["esg"]
    lines = [f"# 供應商輕量 ESG 數據簡表 — {company}", "", f"報告期間：{e['period']}", "",
             "| 範疇 | 排放源 | 活動數據 | 排放因子 | tCO2e |", "|---|---|---|---|---|"]
    for l in e["lines"]:
        lines.append(f"| Scope {l['scope']} | {l['source']} | {l['activity']} | {l['factor']} | {l['tco2e']} |")
    lines += ["", f"- Scope 1 合計：{e['scope1_tco2e']} tCO2e", f"- Scope 2 合計：{e['scope2_tco2e']} tCO2e",
              f"- 總排放：{e['total_tco2e']} tCO2e；排放強度：{e['intensity_tco2e_per_hkd_m_revenue']} tCO2e / 百萬港元營收",
              f"- 邊界說明：{e['boundary_note']}", "", "## 排放因子來源"]
    lines += [f"- {k}: {v}" for k, v in e["factor_sources"].items()]
    return "\n".join(lines)
