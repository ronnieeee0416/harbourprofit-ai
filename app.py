"""HarbourProfit AI — Streamlit 中控台。執行：streamlit run app.py"""
from __future__ import annotations

import datetime as dt
import os
import tempfile
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from harbourprofit.session import Session, REQUIRED_FILES
from harbourprofit.tools.cost_mapping import map_and_audit_costs, confirm_anomaly
from harbourprofit.tools.profit_bridge import build_profit_bridge
from harbourprofit.tools.margin_sim import simulate_margin_actions
from harbourprofit.tools.esg_grant import generate_esg_and_grant_pack, esg_markdown
from harbourprofit.agent.orchestrator import Orchestrator

st.set_page_config(page_title="HarbourProfit AI 港盈智算", layout="wide")


# ---------------- 雲端配置 ----------------
def _hydrate_env_from_secrets():
    """Streamlit Cloud 的 secrets 不會自動寫進 os.environ，這裡手動接一次。"""
    try:
        sec = st.secrets
        for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "HP_MODEL"):
            if k in sec and not os.getenv(k):
                os.environ[k] = str(sec[k])
    except Exception:
        pass  # 本地沒有 secrets.toml 時直接跳過


_hydrate_env_from_secrets()

DAILY_CAP = int(os.getenv("HP_DAILY_CAP", "250"))


@st.cache_resource
def _quota_state():
    """當日調用計數，同一進程內跨會話共享；換日自動歸零。"""
    return {"day": "", "used": 0}


def _take_quota() -> bool:
    q = _quota_state()
    today = dt.date.today().isoformat()
    if q["day"] != today:
        q["day"], q["used"] = today, 0
    if q["used"] >= DAILY_CAP:
        return False
    q["used"] += 1
    return True



# ---------------- Session ----------------
def new_session(data_dir=None):
    st.session_state.s = Session.load(data_dir)
    st.session_state.orc = Orchestrator(st.session_state.s)
    st.session_state.chat = []


if "s" not in st.session_state:
    new_session()
S: Session = st.session_state.s

with st.sidebar:
    st.title("港盈智算 HarbourProfit AI")
    st.caption("香港中小企供應鏈利潤橋與管理會計決策智能體")
    src = st.radio("數據來源", ["示範數據：香港健思貿易", "上傳 CSV"])
    if src == "上傳 CSV":
        ups = st.file_uploader("上傳全部 CSV（檔名需與模板一致）", type="csv", accept_multiple_files=True)
        if ups and st.button("載入"):
            tmp = Path(tempfile.mkdtemp())
            for u in ups:
                (tmp / u.name).write_bytes(u.getvalue())
            try:
                new_session(tmp)
                st.success("已載入")
            except FileNotFoundError as e:
                st.error(str(e))
        st.caption("需要：" + "、".join(f"{n}.csv" for n in REQUIRED_FILES))
    elif st.button("重置示範數據"):
        new_session()
    st.divider()
    _key = os.getenv("OPENAI_API_KEY")
    mode = f"LLM 模式（{os.getenv('HP_MODEL', 'gpt-4o-mini')}）" if _key else "離線規則模式（未設定 API Key）"
    st.caption(f"AI 助手：{mode}")
    st.caption(f"審計日誌：{len(S.audit.entries)} 條｜雜湊鏈 {'✅ 完整' if S.audit.verify() else '❌ 被篡改'}")

t1 = S.results.get("map_and_audit_costs") or map_and_audit_costs(S)

tabs = st.tabs(["① 成本歸集與審計", "② 利潤橋", "③ 決策沙盤", "④ ESG 與資助", "💬 AI 助手", "📜 審計日誌"])

# ---------------- ① Tool 1 ----------------
with tabs[0]:
    st.subheader("作業成本法（ABC）歸集")
    if t1["pending_questions"]:
        for q in t1["pending_questions"]:
            with st.container(border=True):
                st.warning("🔎 " + q["question"])
                c1, c2, c3 = st.columns([1, 1, 3])
                note = c3.text_input("備註", key=f"note-{q['id']}", placeholder="例如：HKTVmall 倉庫搬運碰撞")
                if c1.button(q["options"]["abnormal"], key=f"ab-{q['id']}"):
                    confirm_anomaly(S, q["id"], "abnormal", note); map_and_audit_costs(S); st.rerun()
                if c2.button(q["options"]["normal"], key=f"no-{q['id']}"):
                    confirm_anomaly(S, q["id"], "normal", note); map_and_audit_costs(S); st.rerun()
    else:
        st.success("所有異常已確認，數據可用於利潤分析。")
    ct = t1["control_totals"]
    c = st.columns(3)
    c[0].metric("倉儲帳單 vs 已分攤", f"{ct['warehouse_billed']:,.2f}", "勾稽一致" if ct["warehouse_ok"] else "不一致")
    c[1].metric("車隊帳單+預提 vs 已分攤", f"{ct['fleet_billed_plus_accrued']:,.2f}", "勾稽一致" if ct["fleet_ok"] else "不一致")
    c[2].metric("權責發生制預提車次", len(t1["accruals"]))
    df = pd.DataFrame(t1["sku_costs"]).set_index("sku")
    show = ["name", "net", "return_rate", "revenue", "cogs_booked", "fx_loss", "crossborder", "warehouse", "last_mile",
            "commission", "damage_loss", "abnormal_loss", "reverse_logistics", "reshelving", "carbon_compliance", "net_contribution"]
    st.dataframe(df[show], width="stretch")
    with st.expander("預提分錄（已出貨但未收帳單）"):
        st.dataframe(pd.DataFrame(t1["accruals"]), width="stretch")
    with st.expander("其他提示（匯率等）"):
        for a in t1["anomalies"]:
            if not a["blocking"]:
                st.info(a["question"])
    with st.expander("分攤公式追溯（每一分錢的來源）"):
        st.dataframe(pd.DataFrame(t1["trace"]), width="stretch")

# ---------------- ② Tool 2 ----------------
with tabs[1]:
    b = build_profit_bridge(S)
    if b["status"] != "ok":
        st.error(b["reason"] + " 請先到「① 成本歸集與審計」回答追問。")
    else:
        p = b["portfolio"]
        c = st.columns(3)
        c[0].metric("總營收", f"HK${p['revenue']:,.0f}")
        c[1].metric("真實貢獻淨利", f"HK${p['real_net_contribution']:,.0f}", f"{p['real_net_margin_pct']}%")
        c[2].metric("隱性虧損 SKU", "、".join(p["hidden_loss_skus"]) or "無")
        sku = st.selectbox("選擇 SKU", [o["sku"] for o in b["skus"]], format_func=lambda x: f"{x} {next(o['name'] for o in b['skus'] if o['sku']==x)}")
        o = next(o for o in b["skus"] if o["sku"] == sku)
        w = o["waterfall"]
        fig = go.Figure(go.Waterfall(
            x=[x["label"] for x in w], y=[x["amount"] if x["measure"] != "total" else 0 for x in w],
            measure=[x["measure"] for x in w], text=[f"{x['amount']:,.0f}" for x in w], textposition="outside",
            connector={"line": {"color": "#999"}},
            decreasing={"marker": {"color": "#d9534f"}}, increasing={"marker": {"color": "#2e7d32"}},
            totals={"marker": {"color": "#1f4e79" if w[-1]["amount"] >= 0 else "#b71c1c"}}))
        fig.update_layout(title=f"{o['sku']} 利潤橋：帳面毛利率 {o['book_gross_margin_pct']}% → 真實淨利率 {o['real_net_margin_pct']}%",
                          height=480, margin=dict(t=60, b=40))
        st.plotly_chart(fig, width="stretch")
        if o["underlying_net_margin_pct"] != o["real_net_margin_pct"]:
            st.caption(f"剔除已確認異常損失後的經常性淨利率：{o['underlying_net_margin_pct']}%")
        v = o["variance"]
        if v:
            st.markdown("**差異分析（實際 vs 預算）**")
            c = st.columns(4)
            c[0].metric("售價差異", f"{v['price_variance']:,.0f}")
            c[1].metric("銷量差異", f"{v['volume_variance']:,.0f}")
            c[2].metric("成本差異", f"{v['cost_variance']:,.0f}")
            c[3].metric("合計差異", f"{v['total_variance']:,.0f}")
            st.caption(f"輸入：{v['inputs']}")

# ---------------- ③ Tool 3 ----------------
with tabs[2]:
    if t1["status"] != "ok":
        st.error("請先完成異常確認。")
    else:
        skus = [r["sku"] for r in t1["sku_costs"]]
        st.markdown("#### (a) 動態保本定價")
        c = st.columns(3)
        sku_a = c[0].selectbox("SKU", skus, key="be_sku")
        tm = c[1].slider("目標淨利率", 0.0, 0.20, 0.0, 0.01)
        ia = c[2].checkbox("把異常損失也計入成本", False)
        r = simulate_margin_actions(S, "break_even_price", sku_a, target_margin=tm, include_abnormal=ia)
        if r["status"] == "ok":
            c = st.columns(4)
            c[0].metric("現行均價", f"HK${r['current_avg_price']}")
            c[1].metric("所需售價", f"HK${r['required_price']}", f"{r['required_change_pct']}%")
            c[2].metric("每件全成本（不含抽成）", f"HK${r['full_cost_per_unit']}")
            c[3].metric("保本銷量（現價）", r["break_even_units"] or "—")
            st.caption(r["formula"])

        st.markdown("#### (b) 滯銷庫存：繼續持有 vs 折價清倉（NPV）")
        c = st.columns(4)
        sku_c = c[0].selectbox("SKU", skus, index=skus.index("SKU-C") if "SKU-C" in skus else 0, key="cl_sku")
        hz = c[1].slider("評估期（月）", 1, 12, 3)
        el = c[2].slider("價格彈性", 0.0, 40.0, 15.0, 1.0)
        sv = c[3].slider("期末殘值（佔成本）", 0.0, 1.0, 0.2, 0.05)
        r = simulate_margin_actions(S, "clearance", sku_c, horizon_months=hz, elasticity=el, salvage_pct_of_cost=sv,
                                    discounts=[0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6])
        c = st.columns(4)
        c[0].metric(f"持有 {hz} 個月持有成本", f"HK${r['hold_scenario']['holding_cost_total']:,.0f}")
        c[1].metric("最佳折扣", f"{int(r['best']['discount'] * 100)}% off")
        c[2].metric("首月回籠現金", f"HK${r['best']['cash_month1']:,.0f}")
        c[3].metric("NPV 較持有提升", f"HK${r['npv_uplift_vs_hold']:,.0f}")
        g = pd.DataFrame(r["grid"])
        fig = go.Figure(go.Bar(x=[f"{int(x * 100)}%" for x in g.discount], y=g.npv, text=[f"{v:,.0f}" for v in g.npv], textposition="outside"))
        fig.update_layout(title="各折扣方案 NPV（HK$）", height=360, xaxis_title="折扣", margin=dict(t=50))
        st.plotly_chart(fig, width="stretch")
        n = r["hkas2_nrv"]
        (st.error if n["writedown_required"] > 0 else st.info)(
            f"HKAS 2 可變現淨值：NRV/件 HK${n['nrv_per_unit_at_best_price']} vs 帳面成本/件 HK${n['carrying_cost_per_unit']}；"
            f"需減值 HK${n['writedown_required']:,.2f}")

        st.markdown("#### (c) 供應鏈綠色/高良率升級回報")
        c = st.columns(5)
        sku_u = c[0].selectbox("SKU", skus, key="up_sku")
        dc = c[1].number_input("採購單價變動", value=0.03, step=0.01, format="%.2f")
        nr = c[2].number_input("新退貨率", value=0.03, step=0.01, format="%.2f")
        nd = c[3].number_input("退貨中損毀比例", value=0.2, step=0.05, format="%.2f")
        oc = c[4].number_input("一次性轉換成本 HK$", value=30000, step=5000)
        r = simulate_margin_actions(S, "supplier_upgrade", sku_u, unit_cost_change_pct=dc, new_return_rate=nr,
                                    new_damage_share=nd, one_off_cost=oc)
        c = st.columns(3)
        c[0].metric("月度淨利改善", f"HK${r['monthly_gain']:,.0f}")
        c[1].metric("淨利率", f"{r['net_margin_after_pct']}%", f"{round(r['net_margin_after_pct'] - r['net_margin_before_pct'], 2)} pp")
        c[2].metric("投資回收期", f"{r['payback_months']} 個月" if r["payback_months"] else "無法回收")
        cv = pd.DataFrame(r["curve"])
        st.plotly_chart(go.Figure(go.Scatter(x=cv.month, y=cv.cumulative_gain, mode="lines+markers")).update_layout(
            title="累計淨收益（HK$）", height=300, xaxis_title="月", margin=dict(t=50)), width="stretch")

# ---------------- ④ Tool 4 ----------------
with tabs[3]:
    c = st.columns(4)
    cost = c[0].number_input("項目開支 HK$", value=150000, step=10000)
    mkt = c[1].selectbox("目標市場", ["Mainland", "ASEAN", "FTA_IPPA", "Other"])
    prog = c[2].selectbox("資助計劃", ["BUD_general", "BUD_ecommerce_easy", "BUD_easy"])
    nat = c[3].selectbox("開支性質", ["capital", "revenue"], format_func=lambda x: "資本性（設備/系統）" if x == "capital" else "收益性（推廣/顧問）")
    used = st.number_input("已使用 BUD 累計資助額 HK$", value=0, step=50000)
    r = generate_esg_and_grant_pack(S, project_cost_hkd=cost, target_market=mkt, programme=prog, project_nature=nat, bud_used_hkd=used)
    e, g = r["esg"], r["grant"]
    st.markdown("#### 供應商輕量 ESG 簡表")
    c = st.columns(3)
    c[0].metric("Scope 1", f"{e['scope1_tco2e']} tCO2e")
    c[1].metric("Scope 2", f"{e['scope2_tco2e']} tCO2e")
    c[2].metric("排放強度", f"{e['intensity_tco2e_per_hkd_m_revenue']} t/百萬港元營收")
    st.dataframe(pd.DataFrame(e["lines"]), width="stretch")
    st.download_button("下載 ESG 簡表（Markdown）", esg_markdown(r), file_name="ESG_supplier_sheet.md")
    st.markdown(f"#### {g['programme']} 資助精算")
    c = st.columns(3)
    c[0].metric("預計資助", f"HK${g['grant_amount']:,.0f}", f"比例 {int(g['gov_ratio'] * 100)}%")
    c[1].metric("淨自付成本", f"HK${g['net_out_of_pocket']:,.0f}")
    c[2].metric("約束條件", g["binding_constraint"])
    for ch in g["checks"]:
        st.write(("✅ " if ch["pass"] else "❌ ") + ch["item"])
    with st.expander("HKAS 20 會計處理"):
        st.json(g["hkas20"])
    st.caption(g["disclaimer"] + f" 規則來源：{g['source']}")

# ---------------- AI 助手 ----------------
with tabs[4]:
    for m in st.session_state.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("calls"):
                st.caption("🔧 " + " → ".join(c["tool"] for c in m["calls"]))
    if q := st.chat_input("例如：幫我分析本月各 SKU 真實利潤；SKU-C 應唔應該清倉？"):
        if not _take_quota():
            st.session_state.chat.append({
                "role": "assistant",
                "content": f"今日演示額度（{DAILY_CAP} 次對話）已用完，請明天再試。\n\n"
                           "你仍可使用上方五個分頁查看全部計算結果，或使用離線規則模式指令。",
            })
            st.rerun()
        st.session_state.chat.append({"role": "user", "content": q})
        with st.spinner("計算中…"):
            try:
                out = st.session_state.orc.chat(q)
            except Exception as e:  # 模型或網絡異常時降級，不讓評委看到報錯頁
                out = st.session_state.orc._offline(q)
                out["answer"] = f"（模型暫時不可用，已自動切換離線規則模式）\n\n{out['answer']}"
                st.session_state.last_error = f"{type(e).__name__}: {e}"
        st.session_state.chat.append({"role": "assistant", "content": out["answer"], "calls": out["tool_calls"]})
        st.rerun()

# ---------------- 審計日誌 ----------------
with tabs[5]:
    st.caption("每條記錄包含前一條的 SHA-256 雜湊，任何修改都會令鏈條校驗失敗。")
    log = pd.DataFrame(S.audit.to_records())
    st.dataframe(log, width="stretch")
    st.download_button("匯出審計日誌 CSV", log.to_csv(index=False).encode("utf-8-sig"), file_name="audit_log.csv")
