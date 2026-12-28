"""Compare a confirmed J5 loopback with a periodic, loaded, two-pole RC model.

This is a model residual check with unknown phase. Its thresholds are reporting
heuristics, not board limits. Never infer the PWM setting from a later LAB reply.
"""
from __future__ import annotations

import math

TAU_IN = 10.0
TAU_LP = 1000.0 * 200.0 / 210.0
FAST_MV = 3300.0 * 200.0 / 201.0
SMOOTH_MV = 3300.0 * 200.0 / 210.0
SKEW_US = 7.0


def quantized(hz: int, duty: int) -> tuple[float, float]:
    # Match TIM3 settings on the nominal 48 MHz clock (Firmware/src/board.c).
    div = (48000000 + 65535*hz - 1) // (65535*hz)
    top = (48000000 + div*hz//2) // (div*hz)
    high = (top*duty + 50)//100
    return 48000000 / (div*top), high / top


def _filter(tau: float, period: float, high: float):
    peak = math.expm1(-high/tau) / math.expm1(-period/tau)
    low = peak * math.exp((high-period)/tau)

    def value(t):
        if t < high:
            return 1.0 - (1.0-low) * math.exp(-t/tau)
        return peak * math.exp((high-t)/tau)
    return value


def _fit(a, b, dt, period, high, reverse):
    short = _filter(TAU_IN, period, high)
    long = _filter(TAU_LP, period, high)
    t = [(i*dt) % period for i in range(len(a))]
    # A always precedes B, including when the two jumpers are interchanged.
    shift_fast, shift_slow = (SKEW_US, 0) if reverse else (0, SKEW_US)
    fast, slow = (b, a) if reverse else (a, b)

    def evaluate(offset):
        err = 0.0
        for x, y, sample in zip(fast, slow, t):
            tf = (sample+offset+shift_fast) % period
            ts = (sample+offset+shift_slow) % period
            filtered = (TAU_LP*long(ts) - TAU_IN*short(ts)) / (TAU_LP - TAU_IN)
            err += abs(x - FAST_MV*short(tf)) + abs(y - SMOOTH_MV*filtered)
        return err / (2*len(t))

    stride = period/256
    error, phase = min((evaluate(i*stride), i*stride) for i in range(256))
    for _ in range(10):
        stride *= 0.5
        error, phase = min((error, phase), (evaluate(phase-stride), phase-stride),
                           (evaluate(phase+stride), phase+stride))
    return round(error, 1)


def analyse(rows: list[tuple[int, int]], dt: int, preset: tuple[int, int] | None):
    """Return numeric observations and a constrained, non-certifying interpretation."""
    a, b = zip(*rows)
    rate = 1000000 // dt
    channels = {}
    for key, values in zip("AB", (a, b)):
        channels[key] = dict(min_mv=min(values), max_mv=max(values),
                             mean_mv=round(sum(values)/len(values), 1),
                             span_mv=max(values)-min(values))
    data = dict(samples=len(rows), rate_hz=rate, step_us=dt, last_us=dt*(len(a)-1),
                channels=channels, a_mv=list(a), b_mv=list(b), interpretation="not_declared")
    if not preset:
        return data
    hz, duty = preset
    freq, ratio = quantized(hz, duty)
    folded = abs(freq-rate*round(freq/rate))
    period = 1000000 / freq
    cycles = dt*(len(rows)-1)/period
    data.update(expected_hz=hz, expected_duty_pct=duty, nominal_hz=round(freq, 4),
                fold_hz=round(folded, 4), cycles=round(cycles, 3),
                pairs_per_cycle=round(rate/freq, 3))
    if duty in (0, 100):
        data.update(interpretation="constant")
    elif freq*2 >= rate:
        data.update(interpretation="alias")
    elif cycles < 2 or rate/freq < 8 or (rate/freq)*min(ratio, 1-ratio) < 1.95:
        data.update(interpretation="sparse")
    elif max(max(a), max(b)) > 5000:
        data.update(interpretation="outside")
    else:
        direct, reverse = [_fit(a, b, dt, period, ratio*period, swap) for swap in (False, True)]
        data.update(direct_mae_mv=direct, swapped_mae_mv=reverse)
        best, other = sorted((direct, reverse))
        if best > 300:
            outcome = "deviation"
        elif best > 190 or other < 1.8*best or other-best < 220:
            outcome = "ambiguous"
        elif reverse < direct:
            outcome = "swapped"
        else:
            outcome = "closer_to_direct"
        data["interpretation"] = outcome
    return data
