"""费用归因 CLI。

示例：
  py -3 -m fee_attribution audit samples/sample_settlement.csv
  py -3 -m fee_attribution audit path.csv --preset user --export out.csv
  py -3 -m fee_attribution audit path.csv --commission-rate 0.0001 --min-commission 0
  py -3 -m fee_attribution infer samples/sample_settlement.csv

非投资建议。
"""

from __future__ import annotations

import argparse
import json
import sys

from fee_attribution.engine import reconcile_all
from fee_attribution.infer import infer_commission_from_fills
from fee_attribution.parse_settlement import load_settlement_csv
from fee_attribution.report import format_summary, rows_to_csv
from fee_attribution.schedules import get_schedule, schedule_from_overrides


def _build_schedule(args: argparse.Namespace):
    base = get_schedule(args.preset)
    scalar_overrides = (
        args.commission_rate,
        args.min_commission,
        args.stamp_sell,
        args.transfer_sh,
        args.commission_rate_bond,
        args.min_commission_bond,
        args.schedule_name,
    )
    # 布尔开关单独传也必须生效，不能只靠 any(x is not None)
    if (
        any(x is not None for x in scalar_overrides)
        or args.transfer_sz_extra
        or args.stamp_on_etf
    ):
        return schedule_from_overrides(
            base,
            commission_rate=args.commission_rate,
            min_commission=args.min_commission,
            stamp_sell=args.stamp_sell,
            transfer_sh_one_way=args.transfer_sh,
            transfer_sz_extra=args.transfer_sz_extra,
            stamp_on_etf=args.stamp_on_etf,
            commission_rate_bond=args.commission_rate_bond,
            min_commission_bond=args.min_commission_bond,
            name=args.schedule_name,
        )
    return base


def cmd_audit(args: argparse.Namespace) -> int:
    loaded = load_settlement_csv(args.csv)
    fills = loaded.fills
    for w in loaded.warnings:
        print(f"[映射提示] {w}")
    if args.preset in ("default", "wansan") and args.commission_rate is None:
        print(
            "[口径提示] 当前默认「万三免五」（面向大众）。"
            "对账你自己的交割单请加 --preset user，或 --commission-rate / --min-commission。"
        )
    if args.infer_first:
        inferred = infer_commission_from_fills(fills)
        print(inferred.message)
        if inferred.inferred_commission_rate is not None:
            args.commission_rate = inferred.inferred_commission_rate
            if inferred.suggested_min_commission is not None:
                args.min_commission = inferred.suggested_min_commission
    sch = _build_schedule(args)
    print(f"费率表: {sch.name}  佣金={sch.commission_rate}  最低={sch.min_commission}")
    rows = reconcile_all(fills, sch, tol=args.tol)
    print(format_summary(rows))
    print("\n--- 逐笔 ---")
    for r in rows:
        d = r.to_dict()
        print(
            f"{d['trade_date']} {d['code']} {d['name']} {d['side']} "
            f"期望合计={d['expected_total']:.2f} "
            f"实收={d['actual_total_fee']} "
            f"Δ={d['delta_total']} [{d['status']}]"
        )
    if args.export:
        out = rows_to_csv(rows, args.export)
        print(f"\n已导出: {out}")
    if args.json:
        print(json.dumps([r.to_dict() for r in rows], ensure_ascii=False, indent=2))
    return 0


def cmd_infer(args: argparse.Namespace) -> int:
    loaded = load_settlement_csv(args.csv)
    fills = loaded.fills
    for w in loaded.warnings:
        print(f"[映射提示] {w}")
    result = infer_commission_from_fills(fills)
    print(result.message)
    print(
        json.dumps(
            {
                "inferred_commission_rate": result.inferred_commission_rate,
                "suggested_min_commission": result.suggested_min_commission,
                "sample_count": result.sample_count,
                "confidence": result.confidence,
                "detail": result.detail,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result.confidence != "none" else 1


def cmd_calc(args: argparse.Namespace) -> int:
    from fee_attribution.engine import UnsupportedProductError, calc_fee
    from fee_attribution.models import TradeFill

    sch = _build_schedule(args)
    fill = TradeFill(
        code=args.code,
        side=args.side,
        price=args.price,
        qty=args.qty,
        name=args.name or "",
    )
    try:
        b = calc_fee(fill, sch)
    except UnsupportedProductError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 2
    print(f"费率表: {sch.name}")
    print(json.dumps(b.to_dict(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="A股费用归因：默认万三免五，可改参或交割单推算")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_fee_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument(
            "--preset",
            default="default",
            help="费率预设: default/wansan=万三免五；user=实盘万一最低0",
        )
        sp.add_argument("--commission-rate", type=float, default=None)
        sp.add_argument("--min-commission", type=float, default=None)
        sp.add_argument("--stamp-sell", type=float, default=None)
        sp.add_argument("--transfer-sh", type=float, default=None, help="沪市过户单向比例")
        sp.add_argument(
            "--transfer-sz-extra",
            action="store_true",
            help="深市股票过户另计（默认否，视作佣金内；ETF 始终不收）",
        )
        sp.add_argument(
            "--stamp-on-etf",
            action="store_true",
            help="ETF 卖出也收印花税（默认否，仅 A 股股票收）",
        )
        sp.add_argument("--commission-rate-bond", type=float, default=None, help="债券现券佣金率")
        sp.add_argument("--min-commission-bond", type=float, default=None, help="债券现券最低佣金")
        sp.add_argument("--schedule-name", default=None)

    audit = sub.add_parser("audit", help="导入交割 CSV，逐笔拆解并对账")
    audit.add_argument("csv", help="交割/成交 CSV 路径")
    add_fee_args(audit)
    audit.add_argument("--tol", type=float, default=0.02, help="对账容差（元）")
    audit.add_argument("--export", default=None, help="导出对账 CSV")
    audit.add_argument("--infer-first", action="store_true", help="先根据交割单推算再审计")
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=cmd_audit)

    inf = sub.add_parser("infer", help="仅根据交割单推算佣金率")
    inf.add_argument("csv")
    inf.set_defaults(func=cmd_infer)

    calc = sub.add_parser("calc", help="单笔费用试算")
    calc.add_argument("--code", required=True)
    calc.add_argument("--side", choices=["buy", "sell"], required=True)
    calc.add_argument("--price", type=float, required=True)
    calc.add_argument("--qty", type=float, required=True)
    calc.add_argument("--name", default="")
    add_fee_args(calc)
    calc.set_defaults(func=cmd_calc)

    args = p.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
