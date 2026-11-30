"""费用引擎与对账冒烟。"""

from __future__ import annotations

from pathlib import Path

import pytest

from fee_attribution.engine import (
    UnsupportedProductError,
    calc_fee,
    is_sh,
    money2,
    reconcile_all,
    reconcile_fill,
    summarize,
)
from argparse import Namespace

from fee_attribution.cli import _build_schedule
from fee_attribution.infer import infer_commission_from_fills
from fee_attribution.models import TradeFill
from fee_attribution.parse_settlement import load_settlement_csv
from fee_attribution.report import rows_to_csv
from fee_attribution.schedules import DEFAULT_WANSAN_MIAN5, PRESET_USER_BROKER, get_schedule

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "sample_settlement.csv"


def test_default_is_wansan_mian5():
    sch = get_schedule("default")
    assert sch.commission_rate == 0.0003
    assert sch.min_commission == 5.0
    assert sch.name.startswith("万三")


def test_large_sh_sell_breakdown():
    fill = TradeFill(code="600519", side="sell", price=1450, qty=100, amount=145000)
    b = calc_fee(fill, DEFAULT_WANSAN_MIAN5)
    assert b.commission == 43.5
    assert b.stamp == 72.5
    assert b.transfer == 1.45
    assert b.total == money2(43.5 + 72.5 + 1.45)


def test_small_trade_hits_floor():
    fill = TradeFill(code="510300", side="buy", price=4.0, qty=1000, name="沪深300ETF")
    b = calc_fee(fill, DEFAULT_WANSAN_MIAN5)
    assert b.commission == 5.0
    assert b.stamp == 0.0
    assert b.product == "stock_etf"


def test_sz_no_extra_transfer_by_default():
    fill = TradeFill(code="000001", side="sell", price=10, qty=500, amount=5000)
    b = calc_fee(fill, DEFAULT_WANSAN_MIAN5)
    assert b.transfer == 0.0
    assert b.stamp == 2.5
    assert b.commission == 5.0


def test_user_preset_wan1_no_floor():
    fill = TradeFill(code="600900", side="sell", price=28, qty=200, amount=5600)
    b = calc_fee(fill, PRESET_USER_BROKER)
    assert b.commission == 0.56
    assert b.stamp == 2.8
    assert b.transfer == 0.06


def test_sample_csv_audit():
    fills = load_settlement_csv(SAMPLE).fills
    assert len(fills) == 4
    rows = reconcile_all(fills, DEFAULT_WANSAN_MIAN5)
    statuses = [r.status for r in rows]
    assert statuses.count("match") >= 3
    assert "mismatch" in statuses  # 长江电力那笔是万一实收
    s = summarize(rows)
    assert s["笔数"] == 4
    assert s["期望费用合计"] > 0


def test_infer_from_large_fill():
    fills = load_settlement_csv(SAMPLE).fills
    r = infer_commission_from_fills(fills, min_notional_for_rate=100_000)
    assert r.inferred_commission_rate == 0.0003
    assert r.confidence in {"high", "medium"}
    # 小单触保底，vmin 有样本；若仅大单则可为 None
    assert r.suggested_min_commission is None or r.suggested_min_commission >= 0


def test_gbk_settlement_loads(tmp_path: Path):
    """券商 GBK/GB18030 导出不得在 utf-8 上直接崩。"""
    # 含中文表头的简表
    line = "成交日期,证券代码,证券名称,买卖标志,成交价格,成交数量,成交金额,佣金,印花税,过户费\n"
    line += "2026-11-28,600519,贵州茅台,卖出,1450,100,145000,43.5,72.5,1.45\n"
    p = tmp_path / "gbk.csv"
    p.write_bytes(line.encode("gbk"))
    loaded = load_settlement_csv(p)
    assert len(loaded.fills) == 1
    assert loaded.fills[0].code == "600519"
    assert loaded.fills[0].name == "贵州茅台"


def test_sh_convertible_uses_sh_rate():
    """沪转债 113*** 必须以沪万 0.5 计，不能因首位 1 被当成深市。"""
    assert is_sh("113050") is True
    fill = TradeFill(code="113050", side="sell", price=100, qty=1000, amount=100_000, name="某转债")
    b = calc_fee(fill, PRESET_USER_BROKER)
    assert b.product == "convertible"
    assert b.commission == 5.0  # max(100000*0.00005, 1) = 5
    # 对照：若误用深万 2.5 → 25
    assert b.commission != 25.0


def test_bj_and_bshare_rejected():
    with pytest.raises(UnsupportedProductError):
        calc_fee(TradeFill(code="830799", side="sell", price=10, qty=10000, amount=100_000))
    with pytest.raises(UnsupportedProductError):
        calc_fee(TradeFill(code="900901", side="sell", price=1, qty=1000, amount=1000))
    rows = reconcile_all(
        [TradeFill(code="830799", side="sell", price=10, qty=10000, amount=100_000)],
        DEFAULT_WANSAN_MIAN5,
    )
    assert rows[0].status == "unsupported"
    # 显式传 product 也不得绕过品种检查
    with pytest.raises(UnsupportedProductError):
        calc_fee(
            TradeFill(
                code="830799",
                side="sell",
                price=10,
                qty=10000,
                amount=100_000,
                product="stock",
            )
        )


def test_summary_counts_unsupported():
    """未支持品种要单独计数，并在合计口径里写明，不能被静默吞掉。"""
    fills = [
        TradeFill(code="600519", side="sell", price=100, qty=1000, amount=100_000, actual_commission=10.0),
        TradeFill(code="830799", side="sell", price=10, qty=10000, amount=100_000, actual_commission=120.0),
    ]
    rows = reconcile_all(fills, PRESET_USER_BROKER)
    s = summarize(rows)
    assert s["未支持笔数"] == 1
    assert "不含未支持 1 笔" in str(s["费用合计口径"])
    # 支持的只有第一笔：佣金 10 + 印花 50 + 过户 1
    assert s["期望费用合计"] == money2(10 + 50 + 1)
    assert s["实收覆盖"] == "2/2 笔有实收"


# ---- 以下为费用口径回归：防止错误假设再次被"测试通过"掩盖 ----


def test_etf_has_no_transfer_and_no_stamp():
    """中国结算：二级市场买卖 ETF 不收印花税、不收过户费。"""
    b = calc_fee(
        TradeFill(
            code="510300",
            side="sell",
            price=4.0,
            qty=100_000,
            amount=400_000,
            name="沪深300ETF",
        ),
        DEFAULT_WANSAN_MIAN5,
    )
    assert b.product == "stock_etf"
    assert b.stamp == 0.0
    assert b.transfer == 0.0
    assert b.commission == money2(400_000 * 0.0003)


def test_bond_etf_is_zero_cost_under_user_preset():
    """511380 债券ETF：佣金 0、无印花、无过户，卖出成本≈0。"""
    b = calc_fee(
        TradeFill(code="511380", side="sell", price=100, qty=1000, amount=100_000, name="可转债ETF"),
        PRESET_USER_BROKER,
    )
    assert b.product == "bond_etf"
    assert (b.commission, b.stamp, b.transfer, b.total) == (0.0, 0.0, 0.0, 0.0)


def test_government_bond_is_not_stock():
    """国债现券不是股票：免印花税、无过户费，佣金按债券档。"""
    b = calc_fee(
        TradeFill(code="019547", side="sell", price=100, qty=1000, amount=100_000, name="国债"),
        PRESET_USER_BROKER,
    )
    assert b.product == "bond"
    assert b.stamp == 0.0
    assert b.transfer == 0.0
    assert b.commission == 5.0  # 10 万 × 万0.5


def test_only_other_fee_is_not_no_actual():
    """只有「其他费」也算有实收数据，不能同时报 no_actual 却又给出差额。"""
    r = reconcile_fill(
        TradeFill(
            code="600519",
            side="sell",
            price=100,
            qty=1000,
            amount=100_000,
            actual_other=3.0,
        )
    )
    assert r.status != "no_actual"
    assert r.delta_total is not None


def test_transfer_sz_extra_flag_takes_effect_alone():
    """布尔开关单独传入时不能被 _build_schedule 的 any() 漏掉。"""
    args = Namespace(
        preset="default",
        commission_rate=None,
        min_commission=None,
        stamp_sell=None,
        transfer_sh=None,
        commission_rate_bond=None,
        min_commission_bond=None,
        schedule_name=None,
        transfer_sz_extra=True,
        stamp_on_etf=False,
    )
    sch = _build_schedule(args)
    assert sch.transfer_sz_extra is True
    b = calc_fee(TradeFill(code="000001", side="buy", price=10, qty=10_000), sch)
    assert b.transfer == 1.0


def test_export_keeps_other_fee(tmp_path: Path):
    import csv

    r = reconcile_fill(
        TradeFill(
            code="600519",
            side="sell",
            price=100,
            qty=1000,
            amount=100_000,
            actual_other=3.0,
        )
    )
    out = rows_to_csv([r], tmp_path / "out.csv")
    with out.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert "actual_other" in rows[0]
    assert float(rows[0]["actual_other"]) == 3.0


def test_infer_groups_by_product_instead_of_mixing():
    """股票万3 + ETF万1 不能被混算成一个中间费率。"""
    fills = [
        TradeFill(code="600519", side="buy", price=100, qty=2000),
        TradeFill(code="510300", side="buy", price=4, qty=50_000),
    ]
    fills[0].actual_commission = 60.0  # 20 万 × 万3
    fills[1].actual_commission = 20.0  # 20 万 × 万1
    r = infer_commission_from_fills(fills)
    rates = {g["label"]: g["inferred_commission_rate"] for g in r.detail["groups"]}
    assert rates["股票(沪)"] == 0.0003
    assert rates["股票ETF(沪)"] == 0.0001


def test_infer_floor_uses_min_not_median():
    """保底佣金是「小单佣金的最小值」，不是小单佣金中位数。"""
    fills = [
        TradeFill(code="600519", side="buy", price=100, qty=5000),
        TradeFill(code="000001", side="buy", price=10, qty=500),
        TradeFill(code="510300", side="buy", price=4, qty=5000),
    ]
    fills[0].actual_commission = 150.0  # 50 万 × 万3
    fills[1].actual_commission = 5.0  # 触 5 元保底
    fills[2].actual_commission = 2.0  # ETF 万1，独立一组
    r = infer_commission_from_fills(fills)
    groups = {g["label"]: g for g in r.detail["groups"]}
    assert groups["股票(深)"]["suggested_min_commission"] == 5.0
    assert groups["股票ETF(沪)"]["inferred_commission_rate"] == 0.0001



def test_sh_etf_transfer_follows_schedule():
    """沪市 ETF 过户费：实盘预设收、大众预设不收（行业口径）。"""
    fill = TradeFill(code="510300", side="buy", price=4.0, qty=1000, amount=4000)

    user = calc_fee(fill, PRESET_USER_BROKER)
    assert user.product == "stock_etf"
    assert user.transfer == 0.04, "实盘交割单显示沪市 ETF 收 0.001% 过户费"
    assert user.total == pytest.approx(0.44, abs=0.01)
    assert user.stamp == 0.0, "ETF 免印花税"

    default = calc_fee(fill, DEFAULT_WANSAN_MIAN5)
    assert default.transfer == 0.0, "大众口径按行业规则免征"


def test_sz_etf_has_no_transfer_under_user_preset():
    fill = TradeFill(code="159915", side="buy", price=2.0, qty=1000, amount=2000)
    b = calc_fee(fill, PRESET_USER_BROKER)
    assert b.transfer == 0.0
