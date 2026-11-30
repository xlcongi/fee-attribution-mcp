"""费用归因数据模型。非投资建议。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Side = Literal["buy", "sell"]
Product = Literal[
    "stock", "stock_etf", "bond_etf", "gold_etf", "convertible", "bond", "other"
]


@dataclass(frozen=True)
class FeeSchedule:
    """可配置费率表。金额单位：元；比例为小数（0.0003=万三）。"""

    name: str
    commission_rate: float
    min_commission: float
    stamp_sell: float = 0.0005
    transfer_sh_one_way: float = 0.00001
    # True：深市过户另计（双向同比例）；False：深市过户视作已含在佣金内
    transfer_sz_extra: bool = False
    # 沪市 ETF/LOF 是否收过户费：行业口径免征，但部分券商（本机实盘）按 0.001% 收取
    transfer_on_etf_sh: bool = False
    stamp_on_etf: bool = False
    stamp_on_convertible: bool = False
    # 可转债可覆盖佣金（不设则用主佣金）
    commission_rate_cb_sh: float | None = None
    commission_rate_cb_sz: float | None = None
    min_commission_cb: float | None = None
    # 债券/货币 ETF：佣金是否按 0
    zero_commission_bond_etf: bool = False
    # 债券现券（国债/企业债等）佣金；None 表示沿用主佣金
    commission_rate_bond: float | None = None
    min_commission_bond: float | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TradeFill:
    """一笔成交（可含交割单上的实收费用）。"""

    code: str
    side: Side
    price: float
    qty: float
    amount: float | None = None
    name: str = ""
    trade_date: str = ""
    product: Product | None = None
    # 交割单实收（有则参与对账）
    actual_commission: float | None = None
    actual_stamp: float | None = None
    actual_transfer: float | None = None
    actual_other: float | None = None
    actual_total_fee: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def notional(self) -> float:
        if self.amount is not None and float(self.amount) > 0:
            return abs(float(self.amount))
        return abs(float(self.price) * float(self.qty))


@dataclass(frozen=True)
class FeeBreakdown:
    commission: float
    stamp: float
    transfer: float
    other: float = 0.0
    product: Product = "stock"
    schedule_name: str = ""
    notes: str = ""

    @property
    def total(self) -> float:
        return round(self.commission + self.stamp + self.transfer + self.other, 2)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["total"] = self.total
        return d


@dataclass(frozen=True)
class ReconcileRow:
    fill: TradeFill
    expected: FeeBreakdown
    delta_commission: float | None
    delta_stamp: float | None
    delta_transfer: float | None
    delta_total: float | None
    status: str  # match | mismatch | no_actual | partial
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.fill.trade_date,
            "code": self.fill.code,
            "name": self.fill.name,
            "side": self.fill.side,
            "price": self.fill.price,
            "qty": self.fill.qty,
            "amount": self.fill.notional(),
            "product": self.expected.product,
            "expected_commission": self.expected.commission,
            "expected_stamp": self.expected.stamp,
            "expected_transfer": self.expected.transfer,
            "expected_total": self.expected.total,
            "actual_commission": self.fill.actual_commission,
            "actual_stamp": self.fill.actual_stamp,
            "actual_transfer": self.fill.actual_transfer,
            "actual_other": self.fill.actual_other,
            "actual_total_fee": self.actual_total(),
            "delta_commission": self.delta_commission,
            "delta_stamp": self.delta_stamp,
            "delta_transfer": self.delta_transfer,
            "delta_total": self.delta_total,
            "status": self.status,
            "message": self.message,
        }

    def actual_total(self) -> float | None:
        if self.fill.actual_total_fee is not None:
            return float(self.fill.actual_total_fee)
        parts = [
            self.fill.actual_commission,
            self.fill.actual_stamp,
            self.fill.actual_transfer,
            self.fill.actual_other,
        ]
        if all(p is None for p in parts):
            return None
        return round(sum(float(p or 0) for p in parts), 2)

    # 兼容旧调用点
    _actual_total = actual_total


@dataclass(frozen=True)
class InferResult:
    inferred_commission_rate: float | None
    suggested_min_commission: float | None
    sample_count: int
    confidence: str  # high | medium | low | none
    message: str
    detail: dict[str, Any] = field(default_factory=dict)
