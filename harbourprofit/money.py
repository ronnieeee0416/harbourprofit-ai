"""確定性金額運算：全程使用 Decimal，分攤採「最大餘數法」保證分攤合計 = 帳單總額（分毫不差）。"""
from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN

CENT = Decimal("0.01")


def D(x) -> Decimal:
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


def r2(x) -> Decimal:
    return D(x).quantize(CENT, rounding=ROUND_HALF_UP)


def allocate(total, weights: dict) -> dict:
    """按權重分攤金額，結果精確到仙，且 sum(結果) == round(total)。

    >>> allocate(100, {"a": 1, "b": 1, "c": 1})
    {'a': Decimal('33.34'), 'b': Decimal('33.33'), 'c': Decimal('33.33')}
    """
    total = r2(total)
    sign = Decimal(-1) if total < 0 else Decimal(1)
    total = abs(total)
    w = {k: D(v) for k, v in weights.items() if D(v) > 0}
    wsum = sum(w.values())
    if wsum == 0:
        raise ValueError("分攤權重總和為 0，無法分攤")
    raw = {k: total * v / wsum for k, v in w.items()}
    floored = {k: v.quantize(CENT, rounding=ROUND_DOWN) for k, v in raw.items()}
    remainder = int(((total - sum(floored.values())) / CENT).to_integral_value())
    for k in sorted(raw, key=lambda k: raw[k] - floored[k], reverse=True)[:remainder]:
        floored[k] += CENT
    out = {k: sign * floored.get(k, Decimal("0.00")) for k in weights}
    return out


def f(x) -> float:
    """輸出給 JSON / 圖表用。"""
    return float(r2(x))
