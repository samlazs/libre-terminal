"""Daily comparisons for derived series. Overlays retain each source's own dates."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal, TypedDict

from .num import finite


@dataclass(frozen=True, slots=True)
class Observation:
    value: float | None
    unit: str
    date: str
    currency: str = ""
    period: str = ""     # LTM/TTM for fundamentals, YYYY-MM for delivery contracts
    series: str = ""     # same issuer, contract root or inventory definition where required


class Comparison(TypedDict):
    value: float | None
    unit: str
    inputDates: list[str]
    status: Literal["ok", "indicative", "unavailable"]
    reason: str


def as_percent(value, unit):
    """Convert a source-declared IV or rate. Size never determines the scale."""
    v = finite(value)
    if v is None or unit not in ("fraction", "percent"):
        return None
    return finite(v * 100) if unit == "fraction" else v


def funding_apr(value, unit, interval_hours):
    """Simple annual funding rate in percent, using the venue's actual interval."""
    rate, hours = as_percent(value, unit), finite(interval_hours)
    return finite(rate * 365 * 24 / hours) if rate is not None and hours and hours > 0 else None


def _indicative(a, b):
    # Daily dates represent session labels, so elapsed time is measured at UTC midnight.
    start, end = sorted((a, b))
    gap = (end - start).days
    return gap <= 3 and sum((start + dt.timedelta(days=i)).weekday() < 5 for i in range(1, gap + 1)) <= 1


def compare(left: Observation, right: Observation, op: str,
            alignment_policy: Literal["common", "indicative"] = "common") -> Comparison:
    """Compute a dated point. Only 'ok' points belong in history, rankings and alerts."""
    dates = [left.date, right.date]

    def unavailable(reason):
        return Comparison(value=None, unit="", inputDates=dates, status="unavailable", reason=reason)

    a, b = finite(left.value), finite(right.value)
    if a is None or b is None:
        return unavailable("Missing or invalid leg")
    try:
        d1, d2 = map(dt.date.fromisoformat, dates)
    except (ValueError, TypeError):
        return unavailable("Missing or invalid session date")
    if alignment_policy not in ("common", "indicative"):
        return unavailable("Unknown alignment policy")
    if not left.unit or left.unit != right.unit or left.currency != right.currency:
        return unavailable("Matching units and currencies required")
    unit = left.unit
    indicative = False
    if op in ("change", "reciprocal"):
        if d1 <= d2 or b <= 0 or a <= 0 or not left.series or left.series != right.series:
            return unavailable("Two positive quotes for the same pair, latest first, required")
        value = ((b / a if op == "reciprocal" else a / b) - 1) * 100
        unit = "%"
    else:
        if d1 != d2:
            if op != "spread" or alignment_policy != "indicative" or not _indicative(d1, d2):
                return unavailable("No eligible common observation date")
            indicative = True
        if op in ("ratio", "multiple"):
            if op == "multiple":
                if not left.currency or not left.series or left.series != right.series:
                    return unavailable("Same issuer and declared currency required")
                if any(x.period not in ("LTM", "TTM") for x in (left, right)):
                    return unavailable("Trailing twelve months required")
            if not b:
                return unavailable("Zero denominator")
            value, unit = a / b, "x"
        elif op == "spread":
            value = a - b
            if unit == "yield_pct":
                value, unit = value * 100, "bp"
        elif op == "calendar_spread":
            try:
                near, far = (dt.date.fromisoformat(x.period + "-01") for x in (left, right))
            except (TypeError, ValueError):
                return unavailable("Both delivery months required")
            if not left.series or left.series != right.series or near >= far or not left.currency:
                return unavailable("Same contract root and currency, nearer delivery first, required")
            value = a - b
        elif op == "seasonal":
            if left.series != "commercial_crude_ex_spr" or right.series != left.series or not left.period or left.period != right.period:
                return unavailable("Matched ex-SPR commercial inventory coverage required")
            value = a - b
        else:
            return unavailable("Unknown operation")
    if finite(value) is None:
        return unavailable("Non-finite result")
    return Comparison(value=value, unit=unit, inputDates=dates, status="indicative" if indicative else "ok",
                      reason="Different observation dates" if indicative else "")
