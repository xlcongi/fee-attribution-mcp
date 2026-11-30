"""把 fee_attribution 暴露成 MCP 工具（stdio），供 DSH 等客户端调用。

启动：python -m fee_attribution.mcp_server
工具：fee_calc（单笔试算）、fee_audit（交割单对账）

非投资建议；费用以券商交割单为准。
"""

from __future__ import annotations

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from fee_attribution.engine import (
    UnsupportedProductError,
    calc_fee,
    reconcile_all,
    summarize,
)
from fee_attribution.models import TradeFill
from fee_attribution.parse_settlement import load_settlement_csv
from fee_attribution.schedules import get_schedule, schedule_from_overrides

mcp = FastMCP("fee-attribution")

MAX_DETAIL_ROWS = 20


def _schedule(preset: str, commission_rate: float | None, min_commission: float | None):
    base = get_schedule(preset)
    if commission_rate is None and min_commission is None:
        return base
    return schedule_from_overrides(
        base, commission_rate=commission_rate, min_commission=min_commission
    )


@mcp.tool()
def fee_calc(
    code: str,
    side: str,
    price: float,
    qty: float,
    preset: str = "user",
    name: str = "",
    commission_rate: float | None = None,
    min_commission: float | None = None,
) -> str:
    """单笔成交的费用拆解：佣金、印花税、过户费与合计（元）。

    Args:
        code: 证券代码，如 600519、510300、113050。
        side: buy 或 sell。
        price: 成交价。
        qty: 成交数量。
        preset: 费率预设，user=万一最低0（个人实盘），default=万三免五（大众口径）。
        name: 证券名称，用于辅助识别 ETF/转债。
        commission_rate: 覆盖佣金率（0.0001=万1）。
        min_commission: 覆盖最低佣金（0 表示无保底）。
    """
    if side not in ("buy", "sell"):
        return json.dumps({"error": "side 只能是 buy 或 sell"}, ensure_ascii=False)
    sch = _schedule(preset, commission_rate, min_commission)
    fill = TradeFill(code=code, side=side, price=price, qty=qty, name=name)
    try:
        b = calc_fee(fill, sch)
    except UnsupportedProductError as e:
        return json.dumps(
            {"supported": False, "reason": str(e), "schedule": sch.name}, ensure_ascii=False
        )
    return json.dumps(
        {
            "code": fill.code,
            "side": side,
            "notional": round(fill.notional(), 2),
            "product": b.product,
            "commission": b.commission,
            "stamp": b.stamp,
            "transfer": b.transfer,
            "total": b.total,
            "schedule": sch.name,
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def fee_audit(
    csv_path: str,
    preset: str = "user",
    tol: float = 0.02,
    commission_rate: float | None = None,
    min_commission: float | None = None,
    export_path: str | None = None,
) -> str:
    """导入券商成交/交割 CSV，逐笔拆解费用并与实收对账。

    支持中英文列名；自动识别 UTF-8 / GBK。返回汇总、口径说明与差异明细（最多 20 笔）。

    Args:
        csv_path: CSV 绝对路径。
        preset: user=万一最低0（个人实盘），default=万三免五（大众口径）。
        tol: 对账容差（元），默认 0.02。
        commission_rate: 覆盖佣金率。
        min_commission: 覆盖最低佣金。
        export_path: 可选，把逐笔对账导出为 CSV 的路径。
    """
    p = Path(csv_path).expanduser()
    if not p.is_file():
        return json.dumps({"error": f"找不到文件: {p}"}, ensure_ascii=False)

    loaded = load_settlement_csv(p)
    sch = _schedule(preset, commission_rate, min_commission)
    rows = reconcile_all(loaded.fills, sch, tol=tol)
    summary = summarize(rows)

    diffs = []
    for r in rows:
        if r.status in ("mismatch", "unsupported"):
            d = r.to_dict()
            diffs.append(
                {
                    "date": d["trade_date"],
                    "code": d["code"],
                    "name": d["name"],
                    "side": d["side"],
                    "expected_total": d["expected_total"],
                    "actual_total": d["actual_total_fee"],
                    "delta_total": d["delta_total"],
                    "status": d["status"],
                    "message": d["message"],
                }
            )

    out = {
        "file": str(p),
        "schedule": sch.name,
        "summary": summary,
        "warnings": loaded.warnings[:10],
        "diffs": diffs[:MAX_DETAIL_ROWS],
        "diffs_total": len(diffs),
        "diffs_truncated": len(diffs) > MAX_DETAIL_ROWS,
        "disclaimer": "非投资建议；费用以券商交割单为准。",
    }

    if export_path:
        from fee_attribution.report import rows_to_csv

        out["exported"] = str(rows_to_csv(rows, export_path))

    return json.dumps(out, ensure_ascii=False, indent=2, default=str)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
