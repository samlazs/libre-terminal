"""Public layout helpers and the ordered dashboard list used by the generator."""

from .dsl import (
    W as W,
    CURVE as CURVE,
    ECON_CAL as ECON_CAL,
    EARN_CAL as EARN_CAL,
    HIST as HIST,
    M as M,
    C as C,
    LIB as LIB,
    METRICS as METRICS,
    ANALYST_ACTIONS as ANALYST_ACTIONS,
    MOVERS as MOVERS,
    X as X,
    NEWS as NEWS,
    OVB as OVB,
    WATCH as WATCH,
    HYPERSCALERS as HYPERSCALERS,
    T as T,
    D as D,
    SYMBOL as SYMBOL,
    REPORT as REPORT,
    COUNTRY as COUNTRY,
    MACRO_COUNTRY as MACRO_COUNTRY,
    SECTIONS as SECTIONS,
    PERF as PERF,
)
from .specs import overview, equities, rates_credit, derivatives_fx_comm, macro_policy, research

DASHBOARDS = [
    *overview.DASHBOARDS,
    *equities.DASHBOARDS,
    *rates_credit.DASHBOARDS,
    *derivatives_fx_comm.DASHBOARDS,
    *macro_policy.DASHBOARDS,
    *research.DASHBOARDS,
]
