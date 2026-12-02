"""生成「香港健思貿易有限公司」2026-11 仿真數據集（可重現）。

執行：python data/generate_sample.py
輸出：data/sample/*.csv
"""
from pathlib import Path
import csv

OUT = Path(__file__).parent / "sample"
OUT.mkdir(parents=True, exist_ok=True)


def write(name, header, rows):
    with open(OUT / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


# ---------- SKU 主檔 ----------
SKUS = [
    # sku, name, cbm_per_unit(含卡板係數), kg_per_unit
    ("SKU-A", "有機蛋白粉 1kg", 0.0120, 1.15),
    ("SKU-B", "膠原蛋白飲 10支裝", 0.0060, 0.70),
    ("SKU-C", "舊版維他命C 60粒", 0.0030, 0.15),
    ("SKU-D", "益生菌 30包", 0.0025, 0.12),
]
write("skus.csv", ["sku", "name", "cbm_per_unit", "kg_per_unit"], SKUS)
KG = {s[0]: s[3] for s in SKUS}

# ---------- 採購明細（深圳/海外，多幣種）----------
PURCHASES = [
    # po_id, sku, qty, unit_cost, currency, fx_booked, fx_settled, supplier
    ("PO-2611-01", "SKU-A", 2400, 94.00, "RMB", 1.0800, 1.1050, "深圳康源食品"),
    ("PO-2611-02", "SKU-B", 3600, 38.00, "RMB", 1.0800, 1.1050, "深圳康源食品"),
    ("PO-2611-03", "SKU-D", 2200, 5.20, "USD", 7.8000, 7.7900, "NutriLab Inc."),
    ("PO-2607-09", "SKU-C", 9000, 26.00, "RMB", 1.0750, 1.0750, "東莞維康"),
]
write("purchases.csv", ["po_id", "sku", "qty", "unit_cost", "currency", "fx_booked", "fx_settled", "supplier"], PURCHASES)

# ---------- 跨境物流與報關 ----------
write("crossborder_bills.csv", ["shipment_id", "route", "freight_hkd", "customs_hkd"], [
    ("SH-2611-01", "深圳→葵涌 陸運", 16500.00, 3800.00),
    ("SH-2611-02", "洛杉磯→葵涌 海運", 7800.00, 1600.00),
    ("SH-2607-05", "東莞→葵涌 陸運", 6800.00, 2200.00),
])
lines = []
for po, sku, qty, uc, cur, fxb, _, _ in PURCHASES:
    sh = {"PO-2611-01": "SH-2611-01", "PO-2611-02": "SH-2611-01",
          "PO-2611-03": "SH-2611-02", "PO-2607-09": "SH-2607-05"}[po]
    lines.append((sh, sku, qty, round(qty * KG[sku], 2), round(qty * uc * fxb, 2)))
write("crossborder_lines.csv", ["shipment_id", "sku", "qty", "kg", "declared_value_hkd"], lines)

# ---------- 庫存（倉位佔用 = 成本動因）----------
write("inventory.csv", ["sku", "avg_on_hand_units", "closing_units", "age_days"], [
    ("SKU-A", 3000, 2600, 35),
    ("SKU-B", 4200, 3500, 28),
    ("SKU-C", 6100, 6000, 135),
    ("SKU-D", 2600, 2100, 42),
])

# ---------- 葵涌倉月結單 ----------
write("warehouse_bills.csv", ["bill_id", "location", "period", "rent_hkd", "handling_hkd"], [
    ("WH-KC-2611", "葵涌", "2026-11", 22000.00, 9600.00),
])

# ---------- 銷售（按 SKU × 渠道）----------
SALES = [
    # sku, channel, units_shipped, units_returned, unit_price_hkd, commission_rate
    ("SKU-A", "HKTVmall", 1400, 133, 145.00, 0.22),
    ("SKU-A", "萬寧", 900, 9, 136.00, 0.08),
    ("SKU-B", "HKTVmall", 1500, 30, 78.00, 0.20),
    ("SKU-B", "萬寧", 1200, 12, 72.00, 0.08),
    ("SKU-B", "跨境出口", 800, 0, 66.00, 0.03),
    ("SKU-C", "HKTVmall", 120, 2, 59.00, 0.20),
    ("SKU-C", "萬寧", 60, 0, 55.00, 0.08),
    ("SKU-D", "HKTVmall", 900, 18, 118.00, 0.20),
    ("SKU-D", "跨境出口", 1000, 0, 98.00, 0.03),
]
write("sales.csv", ["sku", "channel", "units_shipped", "units_returned", "unit_price_hkd", "commission_rate"], SALES)

# ---------- 退貨明細 ----------
write("returns.csv", ["sku", "channel", "units_returned", "units_damaged", "note"], [
    ("SKU-A", "HKTVmall", 133, 85, "外箱凹陷/罐身變形"),
    ("SKU-A", "萬寧", 9, 2, "包裝破損"),
    ("SKU-B", "HKTVmall", 30, 6, "漏液"),
    ("SKU-B", "萬寧", 12, 2, "包裝破損"),
    ("SKU-C", "HKTVmall", 2, 0, "客戶改變主意"),
    ("SKU-D", "HKTVmall", 18, 3, "包裝破損"),
])

# ---------- 本地車隊：派車記錄 + 車隊帳單 ----------
dispatch = []
trips = []
trip_no = 0
# 出貨：每個 SKU×渠道 拆成若干車次
for sku, ch, shipped, _, _, _ in SALES:
    n_trips = max(1, shipped // 500)
    per = shipped / n_trips
    for i in range(n_trips):
        trip_no += 1
        tid = f"TR-OUT-{trip_no:03d}"
        day = None
        dispatch.append([tid, None, "outbound", sku, ch, round(per * KG[sku], 2)])
        trips.append(tid)
for i, row in enumerate(dispatch):
    row[1] = f"2026-11-{min(30, 2 + round(i * 28 / max(1, len(dispatch) - 1))):02d}"
dispatch = [tuple(r) for r in dispatch]
# 逆向物流：退貨收回
ret_trip = 0
for sku, ch, ret, dmg, _ in [("SKU-A", "HKTVmall", 133, 0, ""), ("SKU-A", "萬寧", 9, 0, ""),
                             ("SKU-B", "HKTVmall", 30, 0, ""), ("SKU-B", "萬寧", 12, 0, ""),
                             ("SKU-C", "HKTVmall", 2, 0, ""), ("SKU-D", "HKTVmall", 18, 0, "")]:
    ret_trip += 1
    dispatch.append((f"TR-REV-{ret_trip:03d}", f"2026-11-{10 + ret_trip * 3:02d}", "reverse", sku, ch, round(ret * KG[sku], 2)))
write("dispatch_log.csv", ["trip_id", "date", "trip_type", "sku", "channel", "kg"], dispatch)

# 車隊帳單：最後 2 個出貨車次與最後 1 個逆向車次「已出貨但未收到帳單」→ 須預提
billed = [t for t in trips[:-2]]
fleet = [(t, "outbound", 1350.00) for t in billed]
fleet += [(f"TR-REV-{i:03d}", "reverse", 1200.00) for i in range(1, ret_trip)]
write("fleet_bills.csv", ["trip_id", "trip_type", "fee_hkd"], fleet)

# ---------- 電費單 / 燃油 ----------
write("electricity.csv", ["account", "utility", "site", "period", "kwh", "amount_hkd", "allocate_to_sku"], [
    ("CLP-0012345", "CLP", "葵涌倉（含恆溫庫）", "2026-11", 6800, 9250.00, 1),
    ("CLP-0067890", "CLP", "觀塘辦公室", "2026-11", 1200, 1650.00, 0),
])
write("fuel.csv", ["vehicle", "fuel", "period", "litres", "amount_hkd"], [
    ("公司客貨車 AB1234", "diesel", "2026-11", 180, 4680.00),
])

# ---------- 預算（差異分析用）----------
write("budget.csv", ["sku", "budget_units", "budget_price_hkd", "budget_unit_cost_hkd"], [
    ("SKU-A", 2100, 142.00, 128.00),
    ("SKU-B", 3300, 74.00, 63.00),
    ("SKU-C", 400, 59.00, 52.00),
    ("SKU-D", 1800, 108.00, 84.00),
])

print(f"Sample data written to {OUT}")
