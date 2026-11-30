"""交割/成交 CSV 导入（通用列名映射）。非投资建议。"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fee_attribution.engine import money2, normalize_code
from fee_attribution.models import Side, TradeFill

# 中英文列别名 → 标准字段
# 注意：不把「发生金额」当成交额（多为扣费后净现金流）；
# 不把「手续费」直接当佣金（部分券商=费用合计）。
_ALIASES: dict[str, tuple[str, ...]] = {
    "trade_date": ("成交日期", "交易日期", "日期", "date", "trade_date"),
    "code": ("证券代码", "代码", "股票代码", "code", "symbol", "ts_code"),
    "name": ("证券名称", "名称", "股票名称", "name"),
    "side": ("买卖标志", "方向", "买卖", "side", "bs", "entrust_bs"),
    "price": ("成交价格", "成交价", "价格", "price"),
    "qty": ("成交数量", "数量", "成交量", "qty", "volume", "shares"),
    "amount": ("成交金额", "amount", "notional"),
    "actual_commission": ("佣金", "commission", "fee_commission"),
    "actual_stamp": ("印花税", "stamp", "stamp_tax"),
    "actual_transfer": ("过户费", "transfer", "transfer_fee"),
    "actual_other": ("其他费", "其他费用", "杂费", "other_fee"),
    "actual_total_fee": ("总费用", "费用合计", "合计费用", "total_fee", "fees"),
}

_SERVICE_FEE_ALIASES = ("手续费", "service_fee", "handling_fee")
_NET_CASH_ALIASES = ("发生金额", "净发生额", "清算金额")


@dataclass
class LoadResult:
    fills: list[TradeFill]
    warnings: list[str] = field(default_factory=list)


def _norm_header(h: str) -> str:
    return re.sub(r"\s+", "", str(h or "").strip().lower())


def _build_header_map(fieldnames: list[str]) -> dict[str, str]:
    """标准字段 → 实际列名。"""
    norm_to_real = {_norm_header(c): c for c in fieldnames if c}
    out: dict[str, str] = {}
    for std, aliases in _ALIASES.items():
        for a in aliases:
            key = _norm_header(a)
            if key in norm_to_real:
                out[std] = norm_to_real[key]
                break
    return out


def _find_col(fieldnames: list[str], aliases: tuple[str, ...]) -> str | None:
    norm_to_real = {_norm_header(c): c for c in fieldnames if c}
    for a in aliases:
        if _norm_header(a) in norm_to_real:
            return norm_to_real[_norm_header(a)]
    return None


def _cell(row: dict[str, Any], header_map: dict[str, str], std: str) -> str:
    col = header_map.get(std)
    if not col:
        return ""
    v = row.get(col, "")
    return "" if v is None else str(v).strip()


def _parse_float(s: str) -> float | None:
    t = str(s or "").strip().replace(",", "").replace("，", "")
    if not t or t in {"-", "--", "None", "null"}:
        return None
    try:
        return float(t)
    except ValueError:
        return None


def parse_side(raw: str) -> Side:
    s = str(raw or "").strip().lower()
    if s in {"b", "buy", "买入", "证券买入", "竞价买入", "买"}:
        return "buy"
    if s in {"s", "sell", "卖出", "证券卖出", "竞价卖出", "卖"}:
        return "sell"
    if "买" in s:
        return "buy"
    if "卖" in s:
        return "sell"
    raise ValueError(f"无法识别买卖方向: {raw!r}")


def row_to_fill(
    row: dict[str, Any],
    header_map: dict[str, str],
    *,
    service_fee_col: str | None = None,
    warnings: list[str] | None = None,
    row_no: int = 0,
) -> TradeFill:
    code = normalize_code(_cell(row, header_map, "code"))
    side = parse_side(_cell(row, header_map, "side"))
    price = _parse_float(_cell(row, header_map, "price"))
    qty = _parse_float(_cell(row, header_map, "qty"))
    if price is None or qty is None:
        raise ValueError(f"缺少成交价或数量: {row}")
    amount = _parse_float(_cell(row, header_map, "amount"))
    if amount is None and price is not None and qty is not None:
        amount = abs(float(price) * float(qty))

    commission = _parse_float(_cell(row, header_map, "actual_commission"))
    stamp = _parse_float(_cell(row, header_map, "actual_stamp"))
    transfer = _parse_float(_cell(row, header_map, "actual_transfer"))
    other = _parse_float(_cell(row, header_map, "actual_other"))
    total_fee = _parse_float(_cell(row, header_map, "actual_total_fee"))

    # 「手续费」：有分项则校验是否≈合计；无佣金列时降级为总费用
    if service_fee_col:
        svc_raw = row.get(service_fee_col, "")
        svc = _parse_float("" if svc_raw is None else str(svc_raw))
        if svc is not None:
            parts = [commission, stamp, transfer, other]
            if any(p is not None for p in parts):
                summed = money2(sum(float(p or 0) for p in parts))
                if abs(summed - svc) > 0.05 and warnings is not None:
                    warnings.append(
                        f"第 {row_no} 行：手续费 {svc:.2f} ≠ 佣金+印花+过户+其他 {summed:.2f}，"
                        f"佣金已按费率计算，手续费列仅作参考；"
                        f"若贵司把手续费记为佣金，请补「佣金」列或加 --commission-rate"
                    )
            elif commission is None:
                if total_fee is None:
                    total_fee = svc
                if warnings is not None:
                    warnings.append(
                        f"第 {row_no} 行：仅有「手续费」无「佣金」分项，已映射为总费用 {svc:.2f}，勿当纯佣金"
                    )

    return TradeFill(
        code=code,
        side=side,
        price=price,
        qty=qty,
        amount=amount,
        name=_cell(row, header_map, "name"),
        trade_date=_cell(row, header_map, "trade_date"),
        actual_commission=commission,
        actual_stamp=stamp,
        actual_transfer=transfer,
        actual_other=other,
        actual_total_fee=total_fee,
        raw=dict(row),
    )


def _read_text(path: Path, encoding: str | None) -> str:
    if encoding:
        return path.read_text(encoding=encoding)
    errors: list[str] = []
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError as e:
            errors.append(f"{enc}: {e.reason}")
            continue
    raise ValueError(
        f"无法识别 {path} 的文本编码（已尝试 utf-8-sig/utf-8/gb18030/gbk）: {'; '.join(errors)}"
    )


def load_settlement_csv(
    path: str | Path,
    encoding: str | None = None,
) -> LoadResult:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    text = _read_text(p, encoding)
    warnings: list[str] = []
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        raise ValueError("CSV 无表头")
    fieldnames = list(reader.fieldnames)
    header_map = _build_header_map(fieldnames)

    net_col = _find_col(fieldnames, _NET_CASH_ALIASES)
    if net_col and "amount" not in header_map:
        warnings.append(
            f"检测到「{net_col}」但无「成交金额」：发生金额多为扣费后净现金流，"
            f"已忽略该列，成交额改用 价格×数量"
        )
    elif net_col and "amount" in header_map:
        warnings.append(
            f"同时存在「成交金额」与「{net_col}」：佣金基数只用成交金额，忽略发生金额"
        )

    service_fee_col = _find_col(fieldnames, _SERVICE_FEE_ALIASES)
    if service_fee_col and "actual_commission" not in header_map:
        warnings.append(
            f"表头有「{service_fee_col}」无「佣金」：将按总费用处理，并在分项齐全时做合计校验"
        )

    missing = [k for k in ("code", "side", "price", "qty") if k not in header_map]
    if missing:
        raise ValueError(
            f"CSV 缺少必要列（映射后）: {missing}；已识别列={list(header_map)}"
        )
    fills: list[TradeFill] = []
    for i, row in enumerate(reader, start=2):
        if not any(str(v or "").strip() for v in row.values()):
            continue
        try:
            fills.append(
                row_to_fill(
                    row,
                    header_map,
                    service_fee_col=service_fee_col,
                    warnings=warnings,
                    row_no=i,
                )
            )
        except Exception as e:
            raise ValueError(f"第 {i} 行解析失败: {e}") from e
    return LoadResult(fills=fills, warnings=warnings)
