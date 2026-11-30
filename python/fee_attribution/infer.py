"""根据交割单实收佣金反推费率。非投资建议。"""

from __future__ import annotations

from statistics import median

from fee_attribution.engine import classify_product, money2
from fee_attribution.models import InferResult, TradeFill
from fee_attribution.schedules import schedule_from_overrides


def infer_commission_from_fills(
    fills: list[TradeFill],
    *,
    min_notional_for_rate: float = 30_000.0,
) -> InferResult:
    """用「佣金 / 成交额」在明显未触最低佣金的大单上估费率。

    小单可能被 5 元保底扭曲，故默认要求成交额 ≥ 3 万。
    """
    rates: list[float] = []
    floors: list[float] = []
    used = 0
    for f in fills:
        if f.actual_commission is None:
            continue
        product = f.product or classify_product(f.code, f.name)
        if product not in ("stock", "stock_etf", "gold_etf"):
            continue
        n = f.notional()
        c = float(f.actual_commission)
        if n <= 0 or c < 0:
            continue
        used += 1
        if n >= min_notional_for_rate and c / n < 0.01:
            rates.append(c / n)
        else:
            floors.append(c)

    if rates:
        r = float(median(rates))
        # 常见档位贴靠
        for cand in (0.0001, 0.0002, 0.00025, 0.0003, 0.0005):
            if abs(r - cand) / cand <= 0.15:
                r = cand
                break
        # 无小单样本时不默认塞 5 元（有人最低 0）；有小单再估保底
        vmin: float | None
        if floors:
            vmin = float(median(floors))
            if vmin < 1.0:
                vmin = 0.0
        else:
            vmin = None
        conf = "high" if len(rates) >= 3 else ("medium" if len(rates) >= 1 else "low")
        sch = schedule_from_overrides(
            commission_rate=r,
            min_commission=0.0 if vmin is None else vmin,
            name=f"交割单推算（约万{r * 10000:.2f}）",
        )
        vmin_msg = (
            "最低佣金样本不足，请手填 --min-commission（常见 0 或 5）"
            if vmin is None
            else f"建议最低佣金 {vmin:.2f} 元"
        )
        return InferResult(
            inferred_commission_rate=r,
            suggested_min_commission=vmin,
            sample_count=used,
            confidence=conf,
            message=(
                f"根据 {len(rates)} 笔大单推算佣金约 {r:.6f}（万{r * 10000:.2f}）；{vmin_msg}。"
                f"可用 --commission-rate / --min-commission 覆盖。"
            ),
            detail={
                "rates": [money2(x * 10000) / 10000 for x in rates],
                "schedule": sch.to_dict(),
                "min_commission_inferred": vmin,
            },
        )

    if used == 0:
        return InferResult(
            None,
            None,
            0,
            "none",
            "交割单无可用「佣金」字段，无法推算；请手填 --commission-rate。",
        )
    return InferResult(
        None,
        float(median(floors)) if floors else None,
        used,
        "low",
        "笔数或成交额不足（大单过少），无法稳健推算费率；请手填参数。",
        detail={"floors": floors},
    )
