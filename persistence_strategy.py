"""Pure rules for phase2 hold24. No network or order execution."""
from dataclasses import dataclass
from math import log, isfinite
from statistics import median
from persistence_math import Candle, HOUR, FOUR, DAY, relative_travel, thresholds, candles

HOLD_HOURS=24
PERSISTENCE_MIN=.33
REVERSAL_MAX=.33
RELATIVE_MIN=1.0

@dataclass(frozen=True)
class Signal:
    side: str | None
    persistence: float
    reversals: int
    relative: float


def signal(hours, boundary):
    """Phase2 uses closed observations, not the current bar. A zero return is
    neither positive nor negative. 12 adjacent sign comparisons use 13 returns.
    Reproduce the common finite-feature mask of phase2 (even unused features).
    """
    past=[r for r in hours if r.ts+HOUR<=boundary]
    if len(past)<25 or past[-1].ts!=boundary-HOUR:
        return None
    # Research windows are observations; do not fabricate missing bars.
    c=[r.c for r in past]
    recent=past[-12:]
    returns=[log(b)-log(a) for a,b in zip(c[-25:],c[-24:])]
    if not any(returns[-12:]) or not any(returns[:12]): return None
    if max(r.h for r in recent)<=min(r.l for r in recent): return None
    if not any(r.h>r.l for r in recent): return None
    # overlap denominator must be finite for >=6 of the last 12 pairs.
    pairs=zip(past[-13:-1],past[-12:])
    if sum(max(a.h,b.h)>min(a.l,b.l) for a,b in pairs)<6: return None
    rel=relative_travel(c)
    if rel is None or not isfinite(rel): return None
    signs=[(r>0)-(r<0) for r in returns[-13:]]
    p=sum(signs[-12:])/12
    flips=sum(a*b<0 for a,b in zip(signs,signs[1:]))
    side=None
    if abs(p)>=PERSISTENCE_MIN and flips/12<=REVERSAL_MAX and rel>=RELATIVE_MIN:
        side='Buy' if p>0 else 'Sell'
    return Signal(side,p,flips,rel)


def timed_exit(boundary, entry_boundary):
    return boundary>=entry_boundary+HOLD_HOURS*HOUR


def quantity(qty):
    v=float(qty)/2.5
    if not isfinite(v) or v<=0: raise ValueError('Cantidad inválida')
    return round(v,3) if v<1 else int(v)
