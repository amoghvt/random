"""Does price drift in a consistent direction at particular hours? A time-of-day system chosen on old data and scored on new.

Usage: python3 -I hour_drift_system.py <dir of SYM_YYYY-MM.bi5 hourly files> <SYM> <scale> [cost bp per round trip]
       e.g. hour_drift_system.py <dir> XAUUSD 1000 0.8      |      <dir> USATECHIDXUSD 1000 0.8

For every New York clock hour: the average open-to-close move of that hour in basis points, with its t-statistic, in
three periods. Then a system: hours whose drift had |t| > 2 in the DISCOVERY period (first ~45% of the history) are held
long or short in the VALIDATION period (the rest), one unit, with a cost each time the position changes.
"""
import datetime
import math
import os
import sys
import zoneinfo

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fx_patterns import read  # noqa: E402

ET = zoneinfo.ZoneInfo('America/New_York')
UTC = datetime.timezone.utc


def load(folder, sym, scale):
    bars = []
    for fn in sorted(f for f in os.listdir(folder) if f.startswith(sym + '_')):
        y, m = int(fn[len(sym) + 1:len(sym) + 5]), int(fn[len(sym) + 6:len(sym) + 8])
        bars += read(os.path.join(folder, fn), datetime.datetime(y, m, 1, tzinfo=UTC).timestamp(), scale)
    return bars


def t_of(x):
    x = np.asarray(x)
    return x.mean() / (x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 10 and x.std() > 0 else 0.0


def main():
    folder, sym, scale = sys.argv[1], sys.argv[2], float(sys.argv[3])
    cost = float(sys.argv[4]) / 1e4 if len(sys.argv) > 4 else 0.00008
    bars = load(folder, sym, scale)
    rows = []
    for t, o, h, lo, c in bars:
        d = datetime.datetime.fromtimestamp(t, ET)
        if d.weekday() == 5:
            continue
        rows.append((d, d.hour, c / o - 1, (h - lo) / o))
    years = sorted({r[0].year for r in rows})
    split = years[int(len(years) * 0.45)]
    periods = [(years[0], split - 1), (split, split + (years[-1] - split) // 2), (split + (years[-1] - split) // 2 + 1, years[-1])]
    print(f'================ {sym}: {len(rows):,} hourly bars, {rows[0][0].date()} to {rows[-1][0].date()}; discovery {periods[0][0]}-{periods[0][1]}, validation {split}-{years[-1]} ================')
    print(f'{"hour":<6} {"avg range":>9} | ' + ' | '.join(f'{a}-{b}: {"bp":>6} {"t":>5}' for a, b in periods) + ' | all: bp      t')
    picks = {}
    for hr in range(24):
        v = [r for r in rows if r[1] == hr]
        if len(v) < 300:
            continue
        cells = []
        for a, b in periods:
            x = np.array([r[2] for r in v if a <= r[0].year <= b]) * 1e4
            cells.append((x.mean() if len(x) else float('nan'), t_of(x)))
        allx = np.array([r[2] for r in v]) * 1e4
        same = all(np.sign(c[0]) == np.sign(cells[0][0]) for c in cells)
        if abs(cells[0][1]) > 2:
            picks[hr] = 1 if cells[0][0] > 0 else -1
        flag = ('  <-- chosen in discovery' if hr in picks else '') + ('  (same direction in all three periods)' if same and abs(t_of(allx)) > 2 else '')
        print(f'{hr:02d}:00  {np.mean([r[3] for r in v]) * 1e4:>9.1f} | ' + ' | '.join(f'{"":>10} {c[0]:>+6.2f} {c[1]:>+5.1f}' for c in cells) + f' | {allx.mean():>+6.2f} {t_of(allx):>+6.1f}{flag}')
    print(f'\nSystem from the discovery period: ' + (', '.join(f'{h:02d}:00 {"long" if s == 1 else "short"}' for h, s in sorted(picks.items())) or 'no hour qualified'))
    if not picks:
        return
    # validation: position per hour, cost on each change of position
    val = [r for r in rows if r[0].year >= split]
    pos_prev, pnl = 0, []
    by = {}
    for d, hr, ret, _rng in val:
        p = picks.get(hr, 0)
        x = p * ret - abs(p - pos_prev) * cost / 2
        pos_prev = p
        pnl.append(x)
        by[d.year] = by.get(d.year, 0.0) + x
    x = np.array(pnl)
    gross = sum(picks.get(hr, 0) * ret for _d, hr, ret, _r in val)
    yrs = (val[-1][0] - val[0][0]).days / 365.25
    eq = np.cumsum(x)
    print(f'validation {split}-{years[-1]}: before costs {gross * 100:+.1f}% total ({gross / yrs * 100:+.1f}% a year); after costs {x.sum() * 100:+.1f}% total ({x.sum() / yrs * 100:+.1f}% a year), '
          f'max drawdown {(eq - np.maximum.accumulate(eq)).min() * 100:.1f}%, unlevered')
    print('  by year after costs: ' + ' '.join(f'{y} {v * 100:+.1f}%' for y, v in sorted(by.items())))
    for hr, s in sorted(picks.items()):
        y = np.array([s * r[2] for r in val if r[1] == hr]) * 1e4
        print(f'    {hr:02d}:00 {"long" if s == 1 else "short"}: validation avg {y.mean():+.2f} bp an hour (t {t_of(y):+.1f}), discovery sign {"held" if y.mean() > 0 else "FLIPPED"}')
    hold = val[-1][2]
    px0 = [b for b in bars if datetime.datetime.fromtimestamp(b[0], ET).year >= split][0][1]
    print(f'  for comparison, holding over the validation period: {(bars[-1][4] / px0 - 1) * 100:+.0f}% total')


if __name__ == '__main__':
    main()
