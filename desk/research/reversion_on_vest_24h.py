"""The weak-close reversion trade on Vest accounts, walked minute by minute through the full 24-hour session.

Usage: python3 -I reversion_on_vest_24h.py <dir of Nasdaq 1-minute .bi5 (all hours)>

Signal from the New York cash session only (09:30-16:00): buy the 16:00 close when it is in the bottom 20% of the cash
session's range; sell the first 16:00 close in the top 20%.
Between entry and exit every 1-minute bar of the 24-hour market is checked: the account is lost when price is
4% / leverage below the entry (the $400 room on a 10k account, $2,000 on 50k). Profit at the exit is paid at the split;
a small loss leaves the account with less room. Costs: 0.02% of notional per round trip plus 0.005% a day held.
"""
import bisect
import datetime
import os
import sys
import zoneinfo

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ten_am_fade_backtest import load  # noqa: E402

ET = zoneinfo.ZoneInfo('America/New_York')


def sessions(bars):
    days = {}
    for i, (t, o, h, lo, c) in enumerate(bars):
        d = datetime.datetime.fromtimestamp(t, ET)
        m = d.hour * 60 + d.minute
        if d.weekday() > 4 or not 570 <= m < 960:
            continue
        s = days.setdefault(d.date(), dict(h=-1e18, l=1e18, c=None, i=None, n=0))
        s['h'], s['l'], s['c'], s['i'], s['n'] = max(s['h'], h), min(s['l'], lo), c, i, s['n'] + 1
    return [(d, s) for d, s in sorted(days.items()) if s['n'] >= 380]


def build_trades(bars, sess, enter=0.2, leave=0.8):
    out, entry = [], None
    lows = np.array([b[3] for b in bars])
    for k, (d, s) in enumerate(sess):
        ibs = (s['c'] - s['l']) / (s['h'] - s['l'])
        if entry is not None and ibs > leave:
            e = entry
            seg = lows[e['i'] + 1:s['i'] + 1]
            run_min = np.minimum.accumulate(seg) / e['px'] - 1
            out.append(dict(date=e['d'], year=e['d'].year, ret=s['c'] / e['px'] - 1, worst=float(run_min.min()), days=(d - e['d']).days,
                            path=run_min, t0=bars[e['i']][0], times=None, i0=e['i']))
            entry = None
        elif entry is None and ibs < enter:
            entry = dict(d=d, px=s['c'], i=s['i'])
    return out


def simulate(tr, lev, balance, fee, split):
    room = 0.04 * balance
    deficit, lost, claimed = 0.0, 0, 0.0
    by = {}
    for t in tr:
        left = room + deficit
        notional = lev * balance
        cost = notional * (0.0002 + 0.00005 * max(t['days'], 1))
        y = by.setdefault(t['year'], [0.0, 0, 0])
        y[2] += 1
        if notional * t['worst'] - cost <= -left:
            lost += 1
            deficit = 0.0
            y[0] -= fee
            y[1] += 1
            continue
        deficit += notional * t['ret'] - cost
        if deficit <= -room:
            lost += 1
            deficit = 0.0
            y[0] -= fee
            y[1] += 1
        elif deficit > 0:
            claimed += split * deficit
            y[0] += split * deficit
            deficit = 0.0
    return lost, claimed, claimed - lost * fee, by


def main():
    bars = load(sys.argv[1])
    sess = sessions(bars)
    tr = build_trades(bars, sess)
    n_years = (tr[-1]['date'] - tr[0]['date']).days / 365.25
    r = np.array([t['ret'] for t in tr])
    w = np.array([t['worst'] for t in tr])
    yrs = sorted({t['year'] for t in tr})
    print(f'cash sessions {len(sess)}, trades {len(tr)} from {tr[0]["date"]} to {tr[-1]["date"]} ({len(tr) / n_years:.0f} a year), winners {(r > 0).mean() * 100:.0f}%, average {r.mean() * 100:+.2f}%')
    print(f'worst point in the 24-hour market before the exit: median {np.median(w) * 100:.2f}%, a quarter worse than {np.percentile(w, 25) * 100:.2f}%')
    # how soon the first dip comes
    first_hour = np.array([t['path'][:60].min() if len(t['path']) >= 60 else t['path'].min() for t in tr])
    print(f'in the first hour after the 16:00 entry, price was already 0.08% below it on {np.mean(first_hour <= -0.0008) * 100:.0f}% of trades, 0.4% below on {np.mean(first_hour <= -0.004) * 100:.0f}%')
    print('by leverage: share of trades that lose the account, and of winning trades that die before they pay')
    for lev in (1, 2, 3, 5, 10, 20, 50):
        dead = w <= -0.04 / lev
        print(f'  {lev:>2}x: account lost on {dead.mean() * 100:3.0f}% of trades | winners killed first {(dead & (r > 0)).sum() / max((r > 0).sum(), 1) * 100:3.0f}%')
    for name, bal, fee in (('10k account ($400 room, $400 fee)', 10_000, 400), ('50k account ($2,000 room, $1,900 fee)', 50_000, 1900)):
        print(f'\n{name}: net per year')
        print(f'  {"lev":>4} | {"80% split":>10} {"90% split":>10} | {"accounts lost/yr":>16} | ' + ' '.join(f'{y:>8}' for y in yrs) + '   (each year at 80%)')
        for lev in (1, 2, 3, 5, 10, 20, 50):
            lost, claimed, net, by = simulate(tr, lev, bal, fee, 0.8)
            net90 = simulate(tr, lev, bal, fee, 0.9)[2]
            print(f'  {lev:>3}x | {net / n_years:>10,.0f} {net90 / n_years:>10,.0f} | {lost / n_years:>16.1f} | ' + ' '.join(f'{by.get(y, [0])[0]:>+8,.0f}' for y in yrs))
    # variant: enter only if price is still at or above the 16:00 close at a later time (avoid the immediate dip)
    print('\nUnlevered reference over the same trades: total ' + f'{(np.prod(1 + r) - 1) * 100:+.0f}%, {((np.prod(1 + r)) ** (1 / n_years) - 1) * 100:+.1f}% a year')


if __name__ == '__main__':
    main()
