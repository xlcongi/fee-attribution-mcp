"""费率预设：默认万三免五；可选用户实盘模板。非投资建议。"""

from __future__ import annotations

from fee_attribution.models import FeeSchedule

# 大众默认：佣金万三、最低 5 元 + 印花卖出 0.05% + 沪市过户 0.001% 双向另计
DEFAULT_WANSAN_MIAN5 = FeeSchedule(
    name="万三免五（大众默认）",
    commission_rate=0.0003,
    min_commission=5.0,
    stamp_sell=0.0005,
    transfer_sh_one_way=0.00001,
    transfer_sz_extra=False,
    stamp_on_etf=False,
    stamp_on_convertible=False,
    notes="行业常见默认；可改参数或由交割单推算覆盖。",
)

# 来自 docs/USER_BROKER_FEES.md（2026-11-09）——仅作可选预设，非默认
PRESET_USER_BROKER = FeeSchedule(
    name="用户实盘（万一·最低0）",
    commission_rate=0.0001,
    min_commission=0.0,
    stamp_sell=0.0005,
    transfer_sh_one_way=0.00001,
    transfer_sz_extra=False,
    # 实盘交割单（samples/sample_settlement.csv）显示沪市 ETF 也收 0.001% 过户费
    transfer_on_etf_sh=True,
    stamp_on_etf=False,
    stamp_on_convertible=False,
    commission_rate_cb_sh=0.00005,
    commission_rate_cb_sz=0.00025,
    min_commission_cb=1.0,
    zero_commission_bond_etf=True,
    commission_rate_bond=0.00005,
    min_commission_bond=1.0,
    notes="docs/USER_BROKER_FEES.md；面向个人复盘，不作大众默认。",
)

PRESETS: dict[str, FeeSchedule] = {
    "wansan": DEFAULT_WANSAN_MIAN5,
    "default": DEFAULT_WANSAN_MIAN5,
    "user": PRESET_USER_BROKER,
    "user_broker": PRESET_USER_BROKER,
}


def get_schedule(key: str = "default") -> FeeSchedule:
    k = (key or "default").strip().lower()
    if k not in PRESETS:
        raise KeyError(f"未知预设 {key!r}，可选: {', '.join(sorted(set(PRESETS)))}")
    return PRESETS[k]


def schedule_from_overrides(
    base: FeeSchedule | None = None,
    *,
    commission_rate: float | None = None,
    min_commission: float | None = None,
    stamp_sell: float | None = None,
    transfer_sh_one_way: float | None = None,
    transfer_sz_extra: bool | None = None,
    transfer_on_etf_sh: bool | None = None,
    stamp_on_etf: bool | None = None,
    commission_rate_bond: float | None = None,
    min_commission_bond: float | None = None,
    name: str | None = None,
) -> FeeSchedule:
    b = base or DEFAULT_WANSAN_MIAN5
    return FeeSchedule(
        name=name or f"{b.name}（已改参）",
        commission_rate=b.commission_rate if commission_rate is None else float(commission_rate),
        min_commission=b.min_commission if min_commission is None else float(min_commission),
        stamp_sell=b.stamp_sell if stamp_sell is None else float(stamp_sell),
        transfer_sh_one_way=(
            b.transfer_sh_one_way if transfer_sh_one_way is None else float(transfer_sh_one_way)
        ),
        transfer_sz_extra=b.transfer_sz_extra if transfer_sz_extra is None else bool(transfer_sz_extra),
        transfer_on_etf_sh=(
            b.transfer_on_etf_sh if transfer_on_etf_sh is None else bool(transfer_on_etf_sh)
        ),
        stamp_on_etf=b.stamp_on_etf if stamp_on_etf is None else bool(stamp_on_etf),
        stamp_on_convertible=b.stamp_on_convertible,
        commission_rate_cb_sh=b.commission_rate_cb_sh,
        commission_rate_cb_sz=b.commission_rate_cb_sz,
        min_commission_cb=b.min_commission_cb,
        zero_commission_bond_etf=b.zero_commission_bond_etf,
        commission_rate_bond=(
            b.commission_rate_bond if commission_rate_bond is None else float(commission_rate_bond)
        ),
        min_commission_bond=(
            b.min_commission_bond if min_commission_bond is None else float(min_commission_bond)
        ),
        notes=b.notes,
    )
