"""根据交割单实收佣金反推费率。非投资建议。

关键约束：不同品种/市场的佣金率可能完全不同（股票万3、ETF万1、可转债沪万0.5深万2.5）。
旧版把所有样本混在一起取中位数，会把「万3 + 万1」推成「万15.5」；现在按
「品种 + 市场」分组推算，顶层只取样本最多的一组作为主建议，分组明细放在 detail.groups。
"""

from __future__ import annotations

from collections import defaultdict
from statistics import median

from fee_attribution.engine import classify_product, is_sh, money2
from fee_attribution.models import InferResult, Product, TradeFill
from fee_attribution.schedules import schedule_from_overrides

# 只对这些品种反推：bond_etf 实盘佣金多为 0，混进去会把费率拉成 0
_INFERABLE: tuple[Product, ...] = ("stock", "stock_etf", "gold_etf", "convertible", "bond")
_TIERS = (0.00005, 0.0001, 0.0002, 0.00025, 0.0003, 0.0005, 0.001, 0.0012)
_PRODUCT_CN = {
    "stock": "股票",
    "stock_etf": "股票ETF",
    "gold_etf": "黄金ETF",
    "convertible": "可转债",
    "bond": "债券现券",
}


def _snap(rate: float) -> float:
    """向常见费率档位贴靠（±15%），避免交割单四舍五入带来的毛刺。"""
    for cand in _TIERS:
        if abs(rate - cand) / cand <= 0.15:
            return cand
    return rate


def _tol(n: float, rate: float) -> float:
    """判定「是否符合比例佣金」的容差：至少 2 分，或比例的 5%。"""
    return max(0.02, n * rate * 0.05)


def infer_commission_from_fills(
    fills: list[TradeFill],
    *,
    min_notional_for_rate: float = 30_000.0,
) -> InferResult:
    """用「佣金 / 成交额」在明显未触最低佣金的大单上估费率。

    小单可能被保底扭曲，故默认要求成交额 ≥ 3 万；不足时用全局大单费率作先验，
    再把「实收明显高于比例值」的小单识别为保底样本。
    """
    groups: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    total_used = 0
    for f in fills:
        if f.actual_commission is None:
            continue
        try:
            product = f.product or classify_product(f.code, f.name)
        except ValueError:  # 北交所/B 股等未建模品种，不参与推算
            continue
        if product not in _INFERABLE:
            continue
        n = f.notional()
        c = float(f.actual_commission)
        if n <= 0 or c < 0:
            continue
        market = "沪" if is_sh(f.code) else "深"
        groups[(product, market)].append((n, c))
        total_used += 1

    if not groups:
        return InferResult(
            None,
            None,
            0,
            "none",
            "交割单无可用「佣金」字段，无法推算；请手填 --commission-rate。",
        )

    # 全局大单费率：作为分组样本不足时的先验
    large_all = [
        c / n
        for samples in groups.values()
        for n, c in samples
        if n >= min_notional_for_rate and c / n < 0.01
    ]
    global_rate = _snap(float(median(large_all))) if large_all else None

    results: list[dict] = []
    for (product, market), samples in groups.items():
        total_n = sum(n for n, _ in samples)
        large = [(n, c) for n, c in samples if n >= min_notional_for_rate]
        large_rates = [c / n for n, c in large if c / n < 0.01]

        if large_rates:
            rate = _snap(float(median(large_rates)))
            conf = "high" if len(large_rates) >= 3 else "medium"
            basis = f"{len(large_rates)} 笔大单"
        elif global_rate is not None:
            # 同组没有大单：若其佣金率明显低于全局费率，按该组自己的低费率推
            lower = [c / n for n, c in samples if c / n < global_rate * 0.9]
            rate = _snap(float(median(lower))) if lower else global_rate
            conf = "low"
            basis = "样本不足，借用全局费率先验" if not lower else f"{len(lower)} 笔低费率样本"
        else:
            ranked = sorted(samples, key=lambda x: x[0], reverse=True)[:3]
            rate = _snap(min(c / n for n, c in ranked))
            conf = "low"
            basis = "仅小额样本，取最小佣金率（保底只会抬高比值）"

        floors: list[float] = []
        proportional: list[float] = []
        lower_cnt = 0
        for n, c in samples:
            expected = n * rate
            tol = _tol(n, rate)
            if abs(c - expected) <= tol:
                proportional.append(c / n)
            elif c > expected + tol:
                floors.append(c)  # 实收高于比例值 → 触保底
            else:
                lower_cnt += 1  # 实收低于比例值 → 该笔另有更低费率

        if floors:
            vmin: float | None = min(floors)  # 保底取最小值，不是中位数
            if vmin < 1.0:
                vmin = 0.0  # 低于 1 元的"保底"通常就是没有保底
        elif any(c < 1.0 and abs(c - n * rate) <= _tol(n, rate) for n, c in samples):
            vmin = 0.0  # 小单按比例收且不足 1 元 → 免最低
        else:
            vmin = None

        results.append(
            {
                "product": product,
                "market": market,
                "label": f"{_PRODUCT_CN.get(product, product)}({market})",
                "inferred_commission_rate": rate,
                "suggested_min_commission": vmin,
                "sample_count": len(samples),
                "large_sample_count": len(large_rates),
                "basis": basis,
                "confidence": conf,
                "floors": floors,
                "proportional_rates": proportional,
                "lower_rate_samples": lower_cnt,
                "notional": money2(total_n),
            }
        )

    # 顶层建议取样本最多的一组；并列时取成交额更大的
    top = max(results, key=lambda r: (r["sample_count"], r["notional"]))
    rate = top["inferred_commission_rate"]
    vmin = top["suggested_min_commission"]
    conf = top["confidence"]

    sch = schedule_from_overrides(
        commission_rate=rate,
        min_commission=0.0 if vmin is None else vmin,
        name=f"交割单推算（约万{rate * 10000:.2f}）",
    )

    group_lines = []
    for r in results:
        vmin_text = "—" if r["suggested_min_commission"] is None else f"{r['suggested_min_commission']:.2f}"
        group_lines.append(
            f"{r['label']} 万{r['inferred_commission_rate'] * 10000:.2f}/"
            f"最低{vmin_text}（{r['sample_count']}笔）"
        )
    vmin_msg = (
        "最低佣金样本不足，请手填 --min-commission（常见 0 或 5）"
        if vmin is None
        else f"建议最低佣金 {vmin:.2f} 元"
    )
    multi = len(results) > 1
    extra = (
        "；多品种费率不同，顶层建议取样本最多的组，其余见 detail.groups，请分别手填参数"
        if multi
        else ""
    )
    lower_total = sum(r["lower_rate_samples"] for r in results)
    if lower_total:
        extra += f"；另有 {lower_total} 笔低于主费率的成交，可能是个别议价或品种差异"

    return InferResult(
        inferred_commission_rate=rate,
        suggested_min_commission=vmin,
        sample_count=total_used,
        confidence=conf,
        message=(
            f"主组 {top['label']}：{top['basis']}，佣金约 {rate:.6f}（万{rate * 10000:.2f}）；"
            f"{vmin_msg}。分组：{'；'.join(group_lines)}{extra}。"
        ),
        detail={
            "groups": results,
            "rates": [money2(x * 10000) / 10000 for x in top["proportional_rates"]],
            "floors": top["floors"],
            "schedule": sch.to_dict(),
            "min_commission_inferred": vmin,
        },
    )
