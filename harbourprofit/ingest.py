"""非結構化單據解析：LLM 只做「抽取」，Python 做「校驗」。

流程：PDF/圖片 → 文字（pdfplumber / OCR）→ LLM 按 JSON Schema 抽取 → validate_*() 勾稽 → 寫入標準 CSV
校驗失敗的單據不會進入計算，而是生成追問（Human-in-the-loop）。
"""
from __future__ import annotations

import json
import os

FLEET_SCHEMA = {
    "type": "object",
    "properties": {
        "vendor": {"type": "string"}, "invoice_no": {"type": "string"}, "period": {"type": "string"},
        "lines": {"type": "array", "items": {"type": "object", "properties": {
            "trip_id": {"type": "string"}, "date": {"type": "string"},
            "trip_type": {"type": "string", "enum": ["outbound", "reverse"]}, "fee_hkd": {"type": "number"}},
            "required": ["trip_id", "fee_hkd"]}},
        "total_hkd": {"type": "number"},
    },
    "required": ["lines", "total_hkd"],
}

EXTRACT_PROMPT = """你是香港會計文員。請從以下單據文字中抽取欄位，嚴格輸出符合 JSON Schema 的 JSON，不要任何解釋。
找不到的欄位填 null，絕不猜測數字。
JSON Schema：{schema}
單據文字：
{text}"""


def pdf_to_text(path: str) -> str:
    import pdfplumber  # pip install pdfplumber
    with pdfplumber.open(path) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


def llm_extract(text: str, schema: dict, model: str | None = None) -> dict:
    from openai import OpenAI
    client = OpenAI(base_url=os.getenv("OPENAI_BASE_URL") or None)
    resp = client.chat.completions.create(
        model=model or os.getenv("HP_MODEL", "gpt-4o-mini"), temperature=0,
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": EXTRACT_PROMPT.format(schema=json.dumps(schema, ensure_ascii=False), text=text[:15000])}])
    return json.loads(resp.choices[0].message.content)


def validate_fleet(doc: dict, tolerance: float = 0.01) -> list[str]:
    """勾稽：明細合計 = 帳單總額；費用非負；車次不重複。返回問題清單（空 = 通過）。"""
    issues = []
    lines = doc.get("lines") or []
    s = round(sum(float(l.get("fee_hkd") or 0) for l in lines), 2)
    if doc.get("total_hkd") is None:
        issues.append("帳單總額缺失")
    elif abs(s - float(doc["total_hkd"])) > tolerance:
        issues.append(f"明細合計 {s} ≠ 帳單總額 {doc['total_hkd']}，請人工核對")
    ids = [l.get("trip_id") for l in lines]
    if len(ids) != len(set(ids)):
        issues.append("存在重複車次編號，可能重複收費")
    if any((l.get("fee_hkd") or 0) < 0 for l in lines):
        issues.append("存在負數費用（可能是退款/折讓），請確認")
    return issues
