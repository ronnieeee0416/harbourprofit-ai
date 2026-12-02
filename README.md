# HarbourProfit AI（港盈智算）

面向香港中小企的供應鏈全鏈路利潤橋與管理會計決策智能體 —「LLM 推理編排 + 確定性 Python 會計引擎」。

## 快速開始

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python data/generate_sample.py                          # 生成示範數據（香港健思貿易 2026-11）
python -m pytest -q                                     # 81 項測試（含 60 組隨機極端數據壓測）
streamlit run app.py                                    # 打開 http://localhost:8501
```

接入 LLM（可選，不接也能以離線規則模式 Demo）：複製 `.env.example` 為 `.env`，填入 Key 後 `export $(cat .env | xargs)` 再啟動。

## 目錄

```
config/params.yaml            所有可調假設：閾值、排放因子、資助規則（政策更新只改這裡）
data/generate_sample.py       仿真數據集生成器
harbourprofit/money.py        Decimal 金額運算 + 最大餘數法分攤（分毫不差）
harbourprofit/audit.py        SHA-256 雜湊鏈審計日誌
harbourprofit/session.py      會話狀態（工具之間傳數據，不經 LLM）
harbourprofit/tools/
  cost_mapping.py             Tool 1  map_and_audit_costs + confirm_anomaly（HITL）
  profit_bridge.py            Tool 2  build_profit_bridge（利潤橋 + 差異分析）
  margin_sim.py               Tool 3  simulate_margin_actions（保本價 / 清倉 NPV / 供應商升級）
  esg_grant.py                Tool 4  generate_esg_and_grant_pack（Scope 1/2 + BUD + HKAS 20）
harbourprofit/ingest.py       單據解析：LLM 抽取 + Python 勾稽校驗
harbourprofit/agent/
  schemas.py                  Function Calling 定義
  prompts.py                  系統提示詞（鐵律：LLM 不做算術）
  guard.py                    數值接地檢查（攔截 LLM 編造的數字）
  orchestrator.py             主控循環 + HITL 防自我確認 + 離線規則路由
app.py                        Streamlit 中控台
tests/                        單元測試、壓力測試、Mock LLM 測試
```

## 三道防幻覺防線

1. 架構：LLM 只選工具與參數；工具間數據經 `Session` 傳遞，LLM 從不搬運數字。
2. 流程：存在未確認異常時 Tool 2 直接拒絕出結果；LLM 不能代用戶確認異常（代碼層攔截）。
3. 輸出：`guard.py` 核對回答中每個數字是否來自工具輸出，不符則要求重寫並加警示。
