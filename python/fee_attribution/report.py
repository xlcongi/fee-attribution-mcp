"""汇总与 CSV 导出。非投资建议。"""

from __future__ import annotations

import csv
from pathlib import Path

from fee_attribution.engine import summarize
from fee_attribution.models import ReconcileRow


def rows_to_csv(rows: list[ReconcileRow], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "trade_date",
        "code",
        "name",
        "side",
        "price",
        "qty",
        "amount",
        "product",
        "expected_commission",
        "expected_stamp",
        "expected_transfer",
        "expected_total",
        "actual_commission",
        "actual_stamp",
        "actual_transfer",
        "actual_other",
        "actual_total_fee",
        "delta_commission",
        "delta_stamp",
        "delta_transfer",
        "delta_total",
        "status",
        "message",
    ]
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r.to_dict())
    return p


def format_summary(rows: list[ReconcileRow]) -> str:
    s = summarize(rows)
    lines = ["=== 费用归因汇总 ==="]
    for k, v in s.items():
        lines.append(f"  {k}: {v}")
    return "\n".join(lines)
