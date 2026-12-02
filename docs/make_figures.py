"""生成提案书用的三张图（架构图 / Demo 时间轴 / 开发路线图）。纯 PIL，无外部依赖。"""
from PIL import Image, ImageDraw, ImageFont
import os

FONT = "/System/Library/Fonts/STHeiti Medium.ttc"
OUT = os.path.dirname(os.path.abspath(__file__))

INK = "#1B2A38"
SUB = "#4A5C6E"
LINE = "#B9CAD9"
NAVY = "#17395C"
TEAL = "#0E6E6E"


def f(size, index=0):
    return ImageFont.truetype(FONT, size, index=index)


def center(d, box, text, font, fill):
    x0, y0, x1, y1 = box
    w = d.textlength(text, font=font)
    h = font.size
    d.text((x0 + (x1 - x0 - w) / 2, y0 + (y1 - y0 - h) / 2 - h * 0.12), text, font=font, fill=fill)


def arrow(d, x0, y0, x1, y1, color=LINE, width=3):
    d.line([(x0, y0), (x1, y1)], fill=color, width=width)
    import math
    ang = math.atan2(y1 - y0, x1 - x0)
    L, W = 14, 8
    p1 = (x1 - L * math.cos(ang) + W * math.sin(ang), y1 - L * math.sin(ang) - W * math.cos(ang))
    p2 = (x1 - L * math.cos(ang) - W * math.sin(ang), y1 - L * math.sin(ang) + W * math.cos(ang))
    d.polygon([(x1, y1), p1, p2], fill=color)


def card(d, box, fill, outline, radius=18, width=3):
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def architecture():
    W, H = 2400, 1330
    img = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(img)

    # 1. UI 层
    card(d, (110, 70, 2290, 215), "#EDF3F9", "#A9C3DB")
    center(d, (110, 78, 2290, 138), "Streamlit 前端（六頁：總覽 · 成本審計 · 利潤橋 · 決策沙盤 · ESG 與資助 · 審計日誌）", f(44), NAVY)
    center(d, (110, 138, 2290, 200), "用戶上傳採購單 / 倉租月結單 / 車隊運費 / 電費單；或以自然語言提問", f(36), SUB)

    arrow(d, 1200, 215, 1200, 272)

    # 2. Orchestrator + Guard
    card(d, (110, 272, 2290, 470), "#E9F2F8", "#7FA8C9")
    center(d, (110, 288, 2290, 352), "Orchestrator（LLM：僅負責意圖識別、參數抽取、對話與敘述）", f(44), NAVY)
    d.line([(160, 366), (2240, 366)], fill="#C2D6E5", width=2)
    center(d, (110, 378, 2290, 450), "Guard 層：JSON Schema 校驗 · 數值越界攔截 · 未確認異常即拒絕出數 · LLM 不得自行算術", f(34), TEAL)

    # 分叉线
    xs = [360, 980, 1600, 2220]
    d.line([(1200, 470), (1200, 512)], fill=LINE, width=3)
    d.line([(xs[0], 512), (xs[-1], 512)], fill=LINE, width=3)
    for x in xs:
        arrow(d, x, 512, x, 556)

    # 3. 四个 Tool
    tools = [
        ("Tool 1", "map_and_audit_costs", "ABC 作業成本歸集", ["CBM / KG / 貨值 / 批次", "權責預提 + 勾稽平衡", "異常追問（HITL）"]),
        ("Tool 2", "build_profit_bridge", "全鏈路利潤橋", ["Waterfall 七段拆解", "價差 / 量差 / 成本差", "帳面 vs 真實淨利"]),
        ("Tool 3", "simulate_margin_actions", "CVP 決策沙盤", ["保本定價反推", "清倉 vs 持倉 NPV", "供應商升級回收期"]),
        ("Tool 4", "generate_esg_and_grant_pack", "ESG 與資助匹配", ["Scope 1 / 2 核算", "BUD 資格與資助額", "HKAS 20 分錄"]),
    ]
    bw, gap = 500, 60
    x0 = 110
    for i, (tag, fn, cn, bullets) in enumerate(tools):
        left = x0 + i * (bw + gap)
        box = (left, 556, left + bw, 900)
        card(d, box, "#FFFFFF", "#BFD3E3")
        d.rounded_rectangle((left, 556, left + bw, 606), radius=18, fill="#17395C")
        d.rectangle((left, 590, left + bw, 606), fill="#17395C")
        center(d, (left, 556, left + bw, 606), tag, f(34), "#FFFFFF")
        center(d, (left, 620, left + bw, 668), cn, f(38), NAVY)
        center(d, (left, 668, left + bw, 712), fn, f(27), TEAL)
        for j, b in enumerate(bullets):
            yy = 726 + j * 52
            d.ellipse((left + 40, yy + 12, left + 50, yy + 22), fill="#7FA8C9")
            d.text((left + 64, yy), b, font=f(28), fill=SUB)

    # 汇合
    for x in xs:
        d.line([(x, 900), (x, 944)], fill=LINE, width=3)
    d.line([(xs[0], 944), (xs[-1], 944)], fill=LINE, width=3)
    arrow(d, 1200, 944, 1200, 986)

    # 4. 状态与审计
    card(d, (110, 986, 2290, 1136), "#EFF5F0", "#A8C2B2")
    center(d, (110, 996, 2290, 1060), "Session 狀態機 + Audit Log（每個數字可回溯到單據行、參數與決策紀錄）", f(42), "#1E4A33")
    center(d, (110, 1060, 2290, 1122), "輸出：成本分攤表 · 利潤橋 · 決策方案 · ESG 簡表 · 資助申請包（含 HKAS 20 分錄）", f(34), "#3F6350")

    d.text((110, 1178), "架構原則：所有金額運算（分攤、匯兌、NPV、保本點）均在 Python 工具內以確定性代碼完成，", font=f(32), fill=SUB)
    d.text((110, 1226), "LLM 只調用工具並解釋結果，因此不存在「算術幻覺」；同一輸入必然得到同一輸出。", font=f(32), fill=SUB)

    img.save(os.path.join(OUT, "fig_architecture.png"))


def demo_timeline():
    W, H = 2400, 700
    img = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(img)

    steps = [
        ("0:00 – 0:45", "數據導入與智能解析", ["拖拽上傳 4 份零散單據", "LLM 抽取欄位 → Tool 1", "ABC 分攤 + 匯率換算"]),
        ("0:45 – 1:30", "利潤拆解與異常追問", ["SKU-A 帳面毛利 28.14%", "真實淨利 -4.05%", "退貨率 9.5% → 追問確認"]),
        ("1:30 – 2:30", "CVP 決策沙盤", ["保本價 143.01（+1.22%）", "SKU-C 六折清倉", "NPV 提升 HK$67,378"]),
        ("2:30 – 3:30", "ESG 簡表與資助匹配", ["Scope 1+2 = 3.19 tCO2e", "BUD 初篩 25%（HK$37,500）", "按 HKAS 20 出分錄"]),
    ]
    bw, gap = 540, 50
    x0 = 110
    for i, (t, title, bullets) in enumerate(steps):
        left = x0 + i * (bw + gap)
        card(d, (left, 90, left + bw, 540), "#FFFFFF", "#BFD3E3")
        d.rounded_rectangle((left, 90, left + bw, 168), radius=18, fill="#EDF3F9")
        d.rectangle((left, 150, left + bw, 168), fill="#EDF3F9")
        center(d, (left, 90, left + bw, 168), t, f(36), NAVY)
        center(d, (left, 186, left + bw, 246), title, f(36), INK)
        for j, b in enumerate(bullets):
            yy = 272 + j * 76
            d.ellipse((left + 34, yy + 12, left + 46, yy + 24), fill="#7FA8C9")
            d.text((left + 62, yy), b, font=f(30), fill=SUB)
        if i < 3:
            arrow(d, left + bw + 8, 315, left + bw + gap - 12, 315, color="#9DB8CE", width=4)

    # 底部进度条
    y = 606
    d.line([(110, y), (2290, y)], fill="#DCE6EF", width=10)
    d.line([(110, y), (1310, y)], fill="#17395C", width=10)
    for i in range(4):
        x = 110 + i * (bw + gap) + bw / 2
        d.ellipse((x - 11, y - 11, x + 11, y + 11), fill="#17395C")
    d.text((110, y + 34), "3.5 分鐘內完成一次完整決策閉環：從非結構化單據 → 可審計的利潤真相 → 可執行的行動方案",
           font=f(32), fill=SUB)

    img.save(os.path.join(OUT, "fig_demo_timeline.png"))


def roadmap():
    W, H = 2400, 620
    img = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(img)

    phases = [
        ("階段一", "已完成", "#EFF5F0", "#A8C2B2", "#1E4A33",
         ["仿真數據集（採購 / 倉租 / 車隊 / 電費）", "ABC、HKAS 2、HKAS 20 模型定義", "多幣種與參數集中管理"]),
        ("階段二", "已完成", "#EFF5F0", "#A8C2B2", "#1E4A33",
         ["4 個確定性 Python 工具", "Audit Log + Guard 層", "81 項單元與壓力測試全綠"]),
        ("階段三", "已完成", "#EFF5F0", "#A8C2B2", "#1E4A33",
         ["Orchestrator 路由 + 離線模式", "Streamlit 六頁儀表板", "Plotly 瀑布圖與決策沙盤"]),
        ("階段四", "進行中", "#FDF2E6", "#D9B48A", "#7A4A18",
         ["50+ 組極端數據壓測", "3.5 分鐘 Demo 影片", "提案書與路演簡報定稿"]),
    ]
    bw, gap = 540, 50
    x0 = 110
    for i, (tag, status, fill, line, ink, items) in enumerate(phases):
        left = x0 + i * (bw + gap)
        card(d, (left, 70, left + bw, 500), fill, line)
        d.text((left + 36, 104), tag, font=f(42), fill=ink)
        # 状态徽标
        w = d.textlength(status, font=f(28))
        d.rounded_rectangle((left + bw - 36 - w - 36, 106, left + bw - 36, 156), radius=25, fill=ink)
        d.text((left + bw - 36 - w - 18, 118), status, font=f(28), fill="#FFFFFF")
        for j, it in enumerate(items):
            yy = 196 + j * 92
            d.ellipse((left + 34, yy + 12, left + 46, yy + 24), fill=line)
            # 自动折行
            words, linebuf = list(it), ""
            lines = []
            for ch in words:
                if d.textlength(linebuf + ch, font=f(30)) > bw - 110:
                    lines.append(linebuf)
                    linebuf = ch
                else:
                    linebuf += ch
            lines.append(linebuf)
            for k, ln in enumerate(lines):
                d.text((left + 62, yy + k * 40), ln, font=f(30), fill=ink)

    d.text((110, 540), "截至 2026-12-02：階段一至三已交付並可現場演示；餘下時間用於壓測、錄製 Demo 與提交。",
           font=f(32), fill=SUB)
    img.save(os.path.join(OUT, "fig_roadmap.png"))


if __name__ == "__main__":
    architecture()
    demo_timeline()
    roadmap()
    for n in ("fig_architecture.png", "fig_demo_timeline.png", "fig_roadmap.png"):
        p = os.path.join(OUT, n)
        print(n, Image.open(p).size, round(os.path.getsize(p) / 1024, 1), "KB")
