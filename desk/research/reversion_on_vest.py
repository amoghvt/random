"""The weak-close reversion trade run on Vest prop accounts, where an account is lost at a fixed dollar drawdown.

WARNING: this version checks only each day's cash-session low. Vest's perp trades around the clock, and the overnight
session almost always dips a little below the 16:00 entry, so the high-leverage rows here are far too optimistic.
Use reversion_on_vest_24h.py, which walks the 24-hour 1-minute bars, for any conclusion.

Usage: python3 -I reversion_on_vest.py <dir with Yahoo daily chart json>

Signal (unchanged): buy the close when the Nasdaq-100 (QQQ prices) closes in the bottom 20% of its day's range, sell the
first close in the top 20%.
Account: balance B, drawdown room 4% of B ($400 on 10k, $2,000 on 50k), static. Position notional = leverage x B.
The account is lost when the position is down by the room, i.e. when price falls 4% / leverage below the entry; checked
on each day's low (a gap through the level still only costs the account). Profit at the exit is claimed at the split.
A losing trade that does not kill the account leaves it with less room for the next trade.
Costs: 0.02% of notional per round trip (spread and fees) plus 0.005% per day held (funding). A lost account costs its fee.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from two_strategies import ibs_position, load  # noqa: E402


def trades(dates, o, h, lo, c, pos, start_year):
    out, entry = [], None
    for i in range(1, len(c)):
        if pos[i] and not pos[i - 1]:
            entry = i
        if entry is not None and not pos[i] and pos[i - 1]:
            if dates[entry].year >= start_year:
                worst = lo[entry + 1:i + 1].min() / c[entry] - 1
                out.append(dict(year=dates[entry].year, ret=c[i] / c[entry] - 1, worst=worst, days=i - entry, date=dates[entry]))
            entry = None
    return out


def simulate(tr, lev, balance, fee, split, sizing='fixed'):
    room = 0.04 * balance
    deficit, lost, claimed = 0.0, 0, 0.0
    by = {}
    for t in tr:
        left = room + deficit
        notional = lev * balance
        cost = notional * (0.0002 + 0.00005 * t['days'])
        y = by.setdefault(t['year'], [0.0, 0])
        if notional * t['worst'] - cost <= -left:        # the low took the account
            lost += 1
            deficit = 0.0
            y[0] -= fee
            y[1] += 1
            continue
        pnl = notional * t['ret'] - cost
        deficit += pnl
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
    d, o, h, lo, c = load(sys.argv[1], 'QQQ')
    pos, _ = ibs_position(h, lo, c)
    tr = trades(d, o, h, lo, c, pos, 2016)
    w = np.array([t['worst'] for t in tr])
    r = np.array([t['ret'] for t in tr])
    yrs = sorted({t['year'] for t in tr})
    n_years = (tr[-1]['date'] - tr[0]['date']).days / 365.25
    print(f'trades {len(tr)} from {tr[0]["date"]} to {tr[-1]["date"]} ({len(tr) / n_years:.0f} a year)')
    print(f'how far price went against the trade before it closed: median {np.median(w) * 100:.2f}%, a quarter worse than {np.percentile(w, 25) * 100:.2f}%, one in ten worse than {np.percentile(w, 10) * 100:.2f}%')
    print('share of trades that would lose the account, and share of all WINNING trades that die first, by leverage:')
    for lev in (1, 2, 3, 5, 10, 20, 50):
        fl = -0.04 / lev
        dead = w <= fl
        print(f'  {lev:>2}x (account lost {abs(fl) * 100:.2f}% below entry): lost on {dead.mean() * 100:3.0f}% of trades | winners killed before they paid {(dead & (r > 0)).sum() / max((r > 0).sum(), 1) * 100:3.0f}%'
              f' | average surviving winner +{np.mean(r[(~dead) & (r > 0)]) * lev * 100 if ((~dead) & (r > 0)).any() else 0:.1f}% of balance')
    for name, bal, fee in (('10k account ($400 room, $400 fee)', 10_000, 400), ('50k account ($2,000 room, $1,900 fee)', 50_000, 1900)):
        print(f'\n{name}: net per year at an 80% split (and at 90%), accounts lost per year, and each year at 80%')
        print(f'  {"lev":>4} {"notional":>10} | {"net/yr 80%":>10} {"90%":>9} | {"lost/yr":>7} | ' + ' '.join(f'{y:>7}' for y in yrs))
        for lev in (1, 2, 3, 5, 10, 20, 50):
            lost, claimed, net, by = simulate(tr, lev, bal, fee, 0.8)
            _l, _c, net90, _b = simulate(tr, lev, bal, fee, 0.9)
            print(f'  {lev:>3}x {lev * bal:>10,} | {net / n_years:>10,.0f} {net90 / n_years:>9,.0f} | {lost / n_years:>7.1f} | ' + ' '.join(f'{by.get(y, [0, 0])[0]:>+7,.0f}' for y in yrs))
    # the same on the other ETF-like perps Vest lists, own signals, 10k at 80%
    print('\nSame rule on other indexes (own signals), 10k account at 80% split, net per year by leverage:')
    for sym in ('QQQ', 'SPY', 'NQ=F', 'ES=F'):
        dd, oo, hh, ll, cc = load(sys.argv[1], sym)
        pp, _ = ibs_position(hh, ll, cc)
        tt = trades(dd, oo, hh, ll, cc, pp, 2016)
        ny = (tt[-1]['date'] - tt[0]['date']).days / 365.25
        print(f'  {sym:<5} ' + ' | '.join(f'{lev}x ${simulate(tt, lev, 10_000, 400, 0.8)[2] / ny:>7,.0f}' for lev in (1, 2, 3, 5, 10, 20)))


if __name__ == '__main__':
    main()
