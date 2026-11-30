"""Two-account hedge opened one minute before a scheduled US release, on 1-minute Nasdaq bars (all hours).

Usage: python3 -I hedge_event_straddle.py <dir of Nasdaq 1-minute .bi5> <desk/data/recorded/calendar/us_events.json.gz>

Same account model as hedge_straddle.py: each leg at 50x dies 0.08% against it; a lost account costs its fee; profit is
paid at the split. Entry at the open of the minute before the release. The survivor is closed if price returns to the
entry (breakeven rule), otherwise at 16:00 New York the same day.
One-minute bars cannot show the order of a spike that crosses both levels inside one minute, so two cases are shown:
  worst case  both accounts are lost when one minute crosses both levels;
  best case   the leg on the side of that minute's close survives.
"""
import bisect
import datetime
import gzip
import json
import os
import sys
import zoneinfo

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ten_am_fade_backtest import load  # noqa: E402

ET = zoneinfo.ZoneInfo('America/New_York')
FLOOR, COST = 0.0008, 0.00008
EVENTS = {'Non Farm Payrolls': 'NFP', 'Inflation Rate YoY': 'CPI', 'Interest Rate': 'FOMC', 'Core PCE Price Index MoM': 'PCE',
          'PPI MoM': 'PPI', 'ISM Manufacturing PMI': 'ISM Mfg', 'ISM Services PMI': 'ISM Svc', 'Retail Sales MoM': 'Retail', 'JOLTs Job Openings': 'JOLTS'}


def straddle(bars, ts, t_rel, best_case):
    i0 = bisect.bisect_left(ts, t_rel - 60)
    if i0 >= len(bars) or bars[i0][0] - (t_rel - 60) > 180:
        return None
    entry = bars[i0][1]
    d = datetime.datetime.fromtimestamp(t_rel, ET)
    end = d.replace(hour=16, minute=0, second=0).timestamp()
    if end <= t_rel:
        end = t_rel + 4 * 3600
    up, dn = entry * (1 + FLOOR), entry * (1 - FLOOR)
    s = None
    i = i0
    while i < len(bars) and bars[i][0] < end:
        _t, _o, h, lo, c = bars[i]
        hu, hd = h >= up, lo <= dn
        if hu and hd:
            if not best_case:
                return [-1.0, -1.0], True
            s = 1 if c > entry else -1
            if (c - entry) * s <= 0:
                return [-1.0, -COST / FLOOR], True
            break
        if hu or hd:
            s = 1 if hu else -1
            if (c - entry) * s <= 0:
                return [-1.0, -COST / FLOOR], False
            break
        i += 1
    if s is None:
        r = bars[min(i, len(bars) - 1)][4] / entry - 1
        return [(r - COST) / FLOOR, (-r - COST) / FLOOR], False
    both = bars[i][2] >= up and bars[i][3] <= dn
    last = bars[i][4]
    for j in range(i + 1, len(bars)):
        t, _o, h, lo, c = bars[j]
        if t >= end:
            break
        if (lo <= entry) if s == 1 else (h >= entry):
            return [-1.0, -COST / FLOOR], both
        last = c
    return [-1.0, ((last / entry - 1) * s - COST) / FLOOR], both


def money(legs, room, fee, split):
    return sum(-fee if x <= -1 else split * x * room if x > 0 else x * fee for x in legs)


def main():
    bars = load(sys.argv[1])
    ts = [b[0] for b in bars]
    ev = json.loads(gzip.open(sys.argv[2]).read())
    seen = set()
    rows = {}
    for e in ev:
        code = EVENTS.get(e.get('title'))
        if not code or e.get('actual') is None:
            continue
        t = datetime.datetime.fromisoformat(e['date'].replace('Z', '+00:00')).timestamp()
        if (code, t) in seen or not ts[0] < t < ts[-1]:
            continue
        seen.add((code, t))
        for case in (False, True):
            r = straddle(bars, ts, t, case)
            if r:
                rows.setdefault(code, {False: [], True: []})[case].append((t, r[0], r[1]))
    print(f'{"release":<9} {"n":>3} {"spike crossed both":>18} | worst case: {"10k 80%":>8} {"50k 80%":>8} {"50k 90%":>8} | best case: {"10k 80%":>8} {"50k 80%":>8} {"50k 90%":>8} | best case 50k/80%: best 3 events, and the rest per event')
    tot = {False: [], True: []}
    for code, v in rows.items():
        n = len(v[False])
        crossed = np.mean([x[2] for x in v[True]]) * 100
        cols = []
        for case in (False, True):
            for room, fee, sp in ((400, 400, 0.8), (2000, 1900, 0.8), (2000, 1900, 0.9)):
                cols.append(np.mean([money(x[1], room, fee, sp) for x in v[case]]))
            tot[case] += [x[1] for x in v[case]]
        pay = np.sort([money(x[1], 2000, 1900, 0.8) for x in v[True]])[::-1]
        print(f'{code:<9} {n:>3} {crossed:17.0f}% | {"":11} {cols[0]:8,.0f} {cols[1]:8,.0f} {cols[2]:8,.0f} | {"":10} {cols[3]:8,.0f} {cols[4]:8,.0f} {cols[5]:8,.0f} | '
              f'{pay[:3].sum():+,.0f}, {pay[3:].mean() if n > 3 else float("nan"):+,.0f}')
    for case, lab in ((False, 'worst case'), (True, 'best case')):
        x = tot[case]
        print(f'ALL {len(x)} releases, {lab}: per straddle 10k/80% ${np.mean([money(r, 400, 400, 0.8) for r in x]):,.0f}, 50k/80% ${np.mean([money(r, 2000, 1900, 0.8) for r in x]):,.0f}, '
              f'50k/90% ${np.mean([money(r, 2000, 1900, 0.9) for r in x]):,.0f}; survivor ended positive {np.mean([max(r) > 0 for r in x]) * 100:.0f}%')


if __name__ == '__main__':
    main()
