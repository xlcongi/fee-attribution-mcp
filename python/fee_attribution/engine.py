"""逐笔费用拆解与对账。非投资建议。"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from fee_attribution.models import (
    FeeBreakdown,
    FeeSchedule,
    Product,
    ReconcileRow,
    Side,
    TradeFill,
)
from fee_attribution.schedules import DEFAULT_WANSAN_MIAN5


class UnsupportedProductError(ValueError):
    """北交所 / B 股等未建模品种，禁止静默按 A 股计费。"""


def money2(x: float | Decimal) -> float:
    """金额按分四舍五入。"""
    d = Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(d)


def normalize_code(code: str) -> str:
    s = str(code or "").strip().upper()
    for sep in (".", "/", " "):
        if sep in s:
            s = s.split(sep)[0]
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 6:
        return digits[-6:]
    return digits.zfill(6) if digits else "000000"


def is_sh(code: str) -> bool:
    """沪/深判定。沪转债 110/111/113/118 以 1 开头，不能按「5/6/9」粗分。"""
    c = normalize_code(code)
    if c.startswith(("110", "111", "113", "118")):
        return True
    if c.startswith(("123", "127", "128")):
        return False
    # 沪市 A/ETF：6****、5****；不含 900 B 股、不含北交所 8****
    return c.startswith(("5", "6"))


def ensure_supported(code: str) -> None:
    """未建模的品种直接拒绝，绝不静默按 A 股费率算。

    调用点有两处：分类时（classify_product）与计费时（_commission_params），
    后者挡住「上层显式传了 product、绕过分类」的路径。
    """
    c = normalize_code(code)
    # 北交所 / 新三板常见：43/82/83/87/88/92
    if c.startswith(("43", "82", "83", "87", "88", "92")):
        raise UnsupportedProductError(
            f"代码 {c} 疑似北交所/股转，本工具未建模费率（常见千 1.2、最低 5），拒绝静默按 A 股计算"
        )
    # B 股：沪 900***、深 200***
    if c.startswith(("900", "200")):
        raise UnsupportedProductError(
            f"代码 {c} 为 B 股，本工具未建模费率，拒绝静默按 A 股计算"
        )


def classify_product(code: str, name: str = "") -> Product:
    c = normalize_code(code)
    n = str(name or "")
    nu = n.upper()
    ensure_supported(c)
    if c.startswith(("110", "111", "113", "118", "123", "127", "128")):
        return "convertible"
    # 债券/货币 ETF：必须是 ETF/LOF 形态，纯国债现券不能落到这里
    if (
        c.startswith("511")
        or ("债" in n and ("ETF" in nu or "LOF" in nu))
        or "货币" in n
        or "短融" in n
    ):
        return "bond_etf"
    if c.startswith("518") or "黄金" in n:
        return "gold_etf"
    # 债券现券（沪 010/019；深 10/11/12/13/14）：免印花税、无过户费
    # 放在 ETF/LOF 段之前，避免「国债」这类名称被误判成股票
    if c.startswith(("010", "019", "10", "11", "12", "13", "14")):
        return "bond"
    if c.startswith(("51", "56", "58", "15", "16")) or "ETF" in nu or "LOF" in nu:
        return "stock_etf"
    return "stock"


def _commission_params(schedule: FeeSchedule, product: Product, code: str) -> tuple[float, float]:
    # 显式传入 product 也可能绕过品种检查，这里再兜一次
    ensure_supported(code)
    if product == "convertible":
        rate = (
            schedule.commission_rate_cb_sh
            if is_sh(code)
            else schedule.commission_rate_cb_sz
        )
        if rate is None:
            rate = schedule.commission_rate
        vmin = (
            schedule.min_commission_cb
            if schedule.min_commission_cb is not None
            else schedule.min_commission
        )
        return float(rate), float(vmin)
    if product == "bond":
        rate = (
            schedule.commission_rate_bond
            if schedule.commission_rate_bond is not None
            else schedule.commission_rate
        )
        vmin = (
            schedule.min_commission_bond
            if schedule.min_commission_bond is not None
            else schedule.min_commission
        )
        return float(rate), float(vmin)
    if product == "bond_etf" and schedule.zero_commission_bond_etf:
        return 0.0, 0.0
    return float(schedule.commission_rate), float(schedule.min_commission)


def calc_fee(
    fill: TradeFill,
    schedule: FeeSchedule | None = None,
) -> FeeBreakdown:
    sch = schedule or DEFAULT_WANSAN_MIAN5
    code = normalize_code(fill.code)
    product = fill.product or classify_product(code, fill.name)
    notional = fill.notional()
    if notional <= 0:
        return FeeBreakdown(0.0, 0.0, 0.0, 0.0, product, sch.name, "成交金额为 0")

    rate, vmin = _commission_params(sch, product, code)
    raw = notional * rate
    commission = money2(max(raw, vmin) if vmin > 0 else raw)

    stamp = 0.0
    if fill.side == "sell":
        if product == "stock" or (product.endswith("etf") and sch.stamp_on_etf):
            stamp = money2(notional * sch.stamp_sell)
        elif product == "convertible" and sch.stamp_on_convertible:
            stamp = money2(notional * sch.stamp_sell)

    # 过户费：股票双向收；沪市 ETF 是否收由 schedule.transfer_on_etf_sh 决定
    # （行业口径免征，但国泰海通等券商对沪市 ETF 按 0.001% 实收，对账时须一致）。
    transfer = 0.0
    charge_transfer = product == "stock" or (
        product == "stock_etf" and sch.transfer_on_etf_sh
    )
    if charge_transfer and (is_sh(code) or sch.transfer_sz_extra):
        transfer = money2(notional * sch.transfer_sh_one_way)

    return FeeBreakdown(
        commission=commission,
        stamp=stamp,
        transfer=transfer,
        other=0.0,
        product=product,
        schedule_name=sch.name,
    )


def _delta(actual: float | None, expected: float) -> float | None:
    """实收 - 期望；容差由 reconcile_fill 统一判定，这里只算差额。"""
    if actual is None:
        return None
    return money2(float(actual) - expected)


def reconcile_fill(
    fill: TradeFill,
    schedule: FeeSchedule | None = None,
    *,
    tol: float = 0.02,
) -> ReconcileRow:
    """期望费用 vs 交割单实收；tol 默认 2 分。"""
    sch = schedule or DEFAULT_WANSAN_MIAN5
    try:
        expected = calc_fee(fill, sch)
    except UnsupportedProductError as e:
        empty = FeeBreakdown(
            0.0, 0.0, 0.0, 0.0, "other", sch.name, str(e)
        )
        return ReconcileRow(
            fill, empty, None, None, None, None, "unsupported", str(e)
        )
    dc = _delta(fill.actual_commission, expected.commission)
    ds = _delta(fill.actual_stamp, expected.stamp)
    dt = _delta(fill.actual_transfer, expected.transfer)

    actual_total = None
    if fill.actual_total_fee is not None:
        actual_total = float(fill.actual_total_fee)
    else:
        parts = [fill.actual_commission, fill.actual_stamp, fill.actual_transfer, fill.actual_other]
        if any(p is not None for p in parts):
            actual_total = sum(float(p or 0) for p in parts)

    d_total = None if actual_total is None else money2(actual_total - expected.total)

    has_any = any(
        x is not None
        for x in (
            fill.actual_commission,
            fill.actual_stamp,
            fill.actual_transfer,
            fill.actual_other,
            fill.actual_total_fee,
        )
    )
    if not has_any:
        return ReconcileRow(
            fill, expected, dc, ds, dt, d_total, "no_actual", "交割单无费用字段，仅给出期望拆解"
        )

    checks: list[tuple[float | None, float]] = []
    if fill.actual_commission is not None:
        checks.append((dc, tol))
    if fill.actual_stamp is not None:
        checks.append((ds, tol))
    if fill.actual_transfer is not None:
        checks.append((dt, tol))
    if fill.actual_total_fee is not None and fill.actual_commission is None:
        checks.append((d_total, tol))

    if not checks and d_total is not None:
        checks.append((d_total, tol))

    mismatches = [d for d, t in checks if d is not None and abs(d) > t]
    if not mismatches and checks:
        return ReconcileRow(fill, expected, dc, ds, dt, d_total, "match", "与当前费率表一致")
    if mismatches:
        return ReconcileRow(
            fill,
            expected,
            dc,
            ds,
            dt,
            d_total,
            "mismatch",
            f"差额超 {tol:.2f} 元，可考虑改参或由交割单推算费率",
        )
    return ReconcileRow(fill, expected, dc, ds, dt, d_total, "partial", "仅有部分实收字段")


def reconcile_all(
    fills: list[TradeFill],
    schedule: FeeSchedule | None = None,
    *,
    tol: float = 0.02,
) -> list[ReconcileRow]:
    return [reconcile_fill(f, schedule, tol=tol) for f in fills]


def summarize(rows: list[ReconcileRow]) -> dict[str, float | int | str]:
    exp_fee = sum(r.expected.total for r in rows)
    exp_comm = sum(r.expected.commission for r in rows)
    exp_stamp = sum(r.expected.stamp for r in rows)
    exp_xfer = sum(r.expected.transfer for r in rows)
    notional = sum(r.fill.notional() for r in rows)
    actual_fees = []
    for r in rows:
        t = r.actual_total()
        if t is not None:
            actual_fees.append(t)
    match_n = sum(1 for r in rows if r.status == "match")
    mismatch_n = sum(1 for r in rows if r.status == "mismatch")
    unsupported_n = sum(1 for r in rows if r.status == "unsupported")
    no_actual_n = sum(1 for r in rows if r.status == "no_actual")
    scope = f"不含未支持 {unsupported_n} 笔" if unsupported_n else "含全部笔"
    # 费用率的分母只用「已建模」的成交额，否则未支持笔会把比例稀释掉
    notional_supported = sum(r.fill.notional() for r in rows if r.status != "unsupported")
    return {
        "笔数": len(rows),
        "成交额合计": money2(notional),
        "期望佣金": money2(exp_comm),
        "期望印花税": money2(exp_stamp),
        "期望过户费": money2(exp_xfer),
        "期望费用合计": money2(exp_fee),
        "费用合计口径": scope,
        "费用占成交额%": money2(100.0 * exp_fee / notional_supported) if notional_supported else 0.0,
        "费用率分母": "已建模品种成交额" if unsupported_n else "全部成交额",
        "实收费用合计": money2(sum(actual_fees)) if actual_fees else None,
        "实收覆盖": f"{len(actual_fees)}/{len(rows)} 笔有实收",
        "对账一致笔数": match_n,
        "对账差额笔数": mismatch_n,
        "未支持笔数": unsupported_n,
        "无实收字段笔数": no_actual_n,
        "费率表": rows[0].expected.schedule_name if rows else "",
        "免责": "非投资建议；费用以券商交割单为准。",
    }
