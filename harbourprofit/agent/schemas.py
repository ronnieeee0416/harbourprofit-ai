"""OpenAI 兼容的 Function Calling Schema（DeepSeek / 通義千問 / OpenAI / Azure 等皆可用）。"""

TOOLS = [
    {"type": "function", "function": {
        "name": "map_and_audit_costs",
        "description": "Tool 1：讀取已上傳的採購、跨境物流、倉租、車隊、退貨、電費數據，以作業成本法（ABC）歸集至各 SKU，"
                       "並偵測異常（退貨率、匯率、缺漏成本）與未入帳費用預提。若回傳 status=needs_confirmation，必須先向用戶追問。",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "confirm_anomaly",
        "description": "Human-in-the-loop：只有在用戶明確回答了異常追問之後才可呼叫，記錄用戶判斷。",
        "parameters": {"type": "object", "properties": {
            "anomaly_id": {"type": "string", "description": "例如 RET-SKU-A-HKTVmall"},
            "decision": {"type": "string", "enum": ["abnormal", "normal"],
                         "description": "abnormal=劃入異常損失；normal=視為正常營運損耗"},
            "note": {"type": "string", "description": "用戶原話摘要"}},
            "required": ["anomaly_id", "decision"]}}},
    {"type": "function", "function": {
        "name": "build_profit_bridge",
        "description": "Tool 2：生成帳面毛營收 → 真實貢獻淨利的利潤橋，及售價/銷量/成本差異分析。需 Tool 1 狀態為 ok。",
        "parameters": {"type": "object", "properties": {
            "sku": {"type": "string", "description": "可選；不填則返回全部 SKU"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "simulate_margin_actions",
        "description": "Tool 3：決策模擬。action=break_even_price（保本/目標淨利售價）、clearance（滯銷清倉 NPV）、"
                       "supplier_upgrade（供應商升級回收期）。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["break_even_price", "clearance", "supplier_upgrade"]},
            "sku": {"type": "string"},
            "params": {"type": "object", "description":
                       "break_even_price: {target_margin: 0.05, include_abnormal: false}; "
                       "clearance: {horizon_months: 3, discounts: [0,0.1,0.2,0.3,0.4,0.5], elasticity: 15, salvage_pct_of_cost: 0.2}; "
                       "supplier_upgrade: {unit_cost_change_pct: 0.03, new_return_rate: 0.03, new_damage_share: 0.2, one_off_cost: 30000}"}},
            "required": ["action", "sku"]}}},
    {"type": "function", "function": {
        "name": "generate_esg_and_grant_pack",
        "description": "Tool 4：以電費/燃油數據生成 Scope 1/2 ESG 簡表，並按最新規則精算 BUD 資助額、淨自付成本與 HKAS 20 分錄。",
        "parameters": {"type": "object", "properties": {
            "project_cost_hkd": {"type": "number"},
            "target_market": {"type": "string", "enum": ["Mainland", "ASEAN", "FTA_IPPA", "Other"]},
            "project_nature": {"type": "string", "enum": ["capital", "revenue"]},
            "programme": {"type": "string", "enum": ["BUD_general", "BUD_ecommerce_easy", "BUD_easy"]},
            "bud_used_hkd": {"type": "number", "description": "企業已使用的 BUD 累計資助額"},
            "useful_life_years": {"type": "integer"}},
            "required": ["project_cost_hkd"]}}},
]
