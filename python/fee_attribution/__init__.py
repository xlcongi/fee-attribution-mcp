"""费用归因：默认万三免五，可改参 / 交割单推算。非投资建议。"""

from fee_attribution.engine import calc_fee, reconcile_all, reconcile_fill, summarize
from fee_attribution.models import FeeBreakdown, FeeSchedule, TradeFill
from fee_attribution.schedules import DEFAULT_WANSAN_MIAN5, PRESET_USER_BROKER, get_schedule

__all__ = [
    "FeeBreakdown",
    "FeeSchedule",
    "TradeFill",
    "DEFAULT_WANSAN_MIAN5",
    "PRESET_USER_BROKER",
    "get_schedule",
    "calc_fee",
    "reconcile_fill",
    "reconcile_all",
    "summarize",
]

__version__ = "0.1.0"
