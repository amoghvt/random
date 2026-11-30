"""EMA 20 entry/exit mechanisms on 1, 3 and 5 minute Nasdaq bars, New York cash session.

Usage: python3 -I ema20_grid.py <dir of Nasdaq 1-minute .bi5>

Mechanism: go long after E consecutive closes above the EMA 20, go short after E consecutive closes below it.
Exit a long after X consecutive closes below the EMA (mirrored for shorts). E = X = 1 is the plain crossover,
always in the market. E and X of 2 or 3 are the "sustained bars" versions.
Filters:
  none          every signal.
  ema200        longs only above the EMA 200 of the same timeframe, shorts only below it.
  session call  only after the day's session direction call has fired, and only in its direction.
Fills at the next bar's open. Flat at the close, no entry in the last bar. Cost 1 point per side (2 per round trip).
Points are index points: $1 each per Vest NQ unit.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot_strategies_intraday as B  # noqa: E402
from jarvis_playbook_backtest import calls as session_calls  # noqa: E402

N = B.N
COST = 2.0


def ema(x, n):
    out = np.empty(len(x))
    k, e = 2 / (n + 1), x[0]
    for i, v in enumerate(x):
        e = v * k + e * (1 - k)
        out[i] = e
    return out


def run(o, c, e20, e200, E, X, filt, call_by_day, step):
    """o, c, e20, e200: arrays [day, bar]. Returns per-trade (day, points before cost, bars held)."""
    D, M = c.shape
    trades = []
    for d in range(60, D):
        pos, entry, ei = 0, 0.0, 0
        up = dn = 0
        call = call_by_day.get(d)  # (minute index of the check, side, with_trend)
        for i in range(M):
            if pos and i > 0:
                pass
            above = c[d, i] > e20[d, i]
            up, dn = (up + 1, 0) if above else (0, dn + 1)
            if i >= M - 1:
                break
            nxt = o[d, i + 1]
            # exits first
            if pos == 1 and dn >= X:
                trades.append((d, nxt - entry, i + 1 - ei, 1, ei))
                pos = 0
            elif pos == -1 and up >= X:
                trades.append((d, entry - nxt, i + 1 - ei, -1, ei))
                pos = 0
            if pos == 0:
                want = 1 if up >= E else -1 if dn >= E else 0
                # only on the bar that completes the run, so one signal gives one entry
                fresh = (want == 1 and up == E) or (want == -1 and dn == E) or (E == 1 and want != 0)
                if want and fresh:
                    ok = True
                    if filt == 'ema200':
                        ok = (c[d, i] > e200[d, i]) if want == 1 else (c[d, i] < e200[d, i])
                    elif filt == 'session call':
                        ok = call is not None and (i + 1) * step > call[0] and call[1] == want
                    if ok:
                        pos, entry, ei = want, nxt, i + 1
        if pos:
            trades.append((d, (c[d, M - 1] - entry) * pos, M - ei, pos, ei))
    return trades


def stats(tr, names, years):
    if len(tr) < 30:
        return None
    p = np.array([t[1] for t in tr])
    net = p - COST
    eq = np.cumsum(net)
    by = {y: 0.0 for y in years}
    for (d, pts, *_r) in tr:
        by[names[d][:4]] += pts - COST
    half = (60 + len(names)) // 2
    return dict(n=len(p), win=(net > 0).mean() * 100, gross=p.mean(), net=net.mean(), total=eq[-1], pf=net[net > 0].sum() / max(-net[net < 0].sum(), 1e-9),
                dd=(eq - np.maximum.accumulate(eq)).min(), hold=np.mean([t[2] for t in tr]), by=by,
                h1=sum(t[1] - COST for t in tr if t[0] < half), h2=sum(t[1] - COST for t in tr if t[0] >= half))


def main():
    names, O, H, L, C, V = B.load_sessions(sys.argv[1])
    D = len(O)
    years = sorted({n[:4] for n in names[60:]})
    sc = session_calls(O, C, names)
    rows = []
    for step in (1, 3, 5):
        M = N // step
        o = O[:, ::step][:, :M]
        c = C[:, step - 1::step][:, :M]
        e20 = ema(c.ravel(), 20).reshape(D, M)
        e200 = ema(c.ravel(), 200).reshape(D, M)
        print(f'\n===== {step}-minute bars =====  (sessions {D - 60})')
        print(f'{"filter":<13}{"entry":>6}{"exit":>5} | {"trades":>7} {"win":>4} {"gross":>7} {"net":>7} {"total pts":>10} {"PF":>5} {"maxDD":>8} {"hold":>5} | ' + ' '.join(f'{y:>7}' for y in years) + ' | halves')
        for filt in ('none', 'ema200', 'session call'):
            for E in (1, 2, 3):
                for X in (1, 2, 3):
                    s = stats(run(o, c, e20, e200, E, X, filt, sc, step), names, years)
                    if not s:
                        continue
                    rows.append((step, filt, E, X, s))
                    print(f'{filt:<13}{E:>6}{X:>5} | {s["n"]:>7} {s["win"]:>3.0f}% {s["gross"]:>+7.2f} {s["net"]:>+7.2f} {s["total"]:>+10.0f} {s["pf"]:>5.2f} {s["dd"]:>8.0f} {s["hold"] * step:>4.0f}m | '
                          + ' '.join(f'{s["by"][y]:>+7.0f}' for y in years) + f' | {s["h1"]:+.0f} / {s["h2"]:+.0f}')
    good = [r for r in rows if r[4]['h1'] > 0 and r[4]['h2'] > 0]
    print(f'\nRows tested: {len(rows)}. Positive after costs: {sum(r[4]["total"] > 0 for r in rows)}. Positive in both halves: {len(good)}. Positive in every year: {sum(all(v > 0 for v in r[4]["by"].values()) for r in rows)}.')
    print(f'Positive BEFORE costs: {sum(r[4]["gross"] > 0 for r in rows)} of {len(rows)}.')
    for step, filt, E, X, s in sorted(good, key=lambda r: -r[4]['total']):
        print(f'  {step}m {filt:<13} entry {E} exit {X}: {s["n"]} trades, {s["net"]:+.2f} pts a trade, total {s["total"]:+.0f}, PF {s["pf"]:.2f}, max drawdown {s["dd"]:.0f}, halves {s["h1"]:+.0f} / {s["h2"]:+.0f}')


def account_view(names, O, H, L, C, sc, step, E, X, filt, with_trend_only=False):
    """Trade-level detail on 1-minute bars: how far each trade went against you, and what that does to a prop account."""
    D = len(O)
    M = N // step
    o, c = O[:, ::step][:, :M], C[:, step - 1::step][:, :M]
    e20, e200 = ema(c.ravel(), 20).reshape(D, M), ema(c.ravel(), 200).reshape(D, M)
    calls_used = {d: v for d, v in sc.items() if v[2]} if with_trend_only else sc
    tr = run(o, c, e20, e200, E, X, filt, calls_used, step)
    rows = []
    for d, pts, hold, side, ei in tr:
        a, b = ei * step, min(N, (ei + hold) * step)
        entry = O[d, a]
        mae = (entry - L[d, a:b].min()) if side == 1 else (H[d, a:b].max() - entry)
        rows.append((d, pts - COST, max(mae, 0.0) + COST))
    p = np.array([r[1] for r in rows])
    mae = np.array([r[2] for r in rows])
    yrs = (D - 60) / 252
    label = f'{step}m EMA 20, {filt}{" (with-trend calls only)" if with_trend_only else ""}, entry {E} exit {X}'
    print(f'\n{label}: {len(p)} trades ({len(p) / yrs / 252:.1f} a day), win {(p > 0).mean() * 100:.0f}%, avg {p.mean():+.1f} pts, total {p.sum():+.0f}')
    print(f'  winners: median {np.median(p[p > 0]):+.0f}, 90th pct {np.percentile(p[p > 0], 90):+.0f}, best {p.max():+.0f} | losers: median {np.median(p[p <= 0]):.0f}, 10th pct {np.percentile(p[p <= 0], 10):.0f}, worst {p.min():.0f}')
    print(f'  worst point inside a trade (heat): median {np.median(mae):.0f} pts, 90th pct {np.percentile(mae, 90):.0f}, 99th pct {np.percentile(mae, 99):.0f}')
    days = {}
    for d, x, _m in rows:
        days[d] = days.get(d, 0.0) + x
    dv = np.array(list(days.values()))
    print(f'  per traded day: {len(dv)} days, positive {(dv > 0).mean() * 100:.0f}%, average {dv.mean():+.0f} pts, worst {dv.min():.0f}, best {dv.max():+.0f}')
    half = (60 + D) // 2
    for name, room, fee, sizes in (('10k / $400', 400, 400, (1, 2, 4, 9, 18.5)), ('50k / $2,000', 2000, 1900, (5, 10, 20, 46, 92.5))):
        for units in sizes:
            res = []
            for sub in (rows, [r for r in rows if r[0] < half], [r for r in rows if r[0] >= half]):
                deficit, lost, claimed, day = 0.0, 0, 0.0, None
                for d, x, m in sub:
                    if day is not None and d != day and deficit > 0:
                        claimed += deficit
                        deficit = 0.0
                    day = d
                    if deficit - units * m <= -room:      # breached inside the trade
                        lost += 1
                        deficit = 0.0
                        continue
                    deficit += units * x
                    if deficit <= -room:
                        lost += 1
                        deficit = 0.0
                claimed += max(deficit, 0.0)
                res.append((lost, claimed, claimed - lost * fee))
            lost, claimed, net = res[0]
            print(f'    {name:<13} {units:>5} units: accounts lost {lost:4d} | claimed ${claimed:9,.0f} | net ${net:9,.0f} (${net / yrs / 12:7,.0f} a month) | halves ${res[1][2]:9,.0f} / ${res[2][2]:9,.0f}')


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[2] == 'account':
        names, O, H, L, C, V = B.load_sessions(sys.argv[1])
        sc = session_calls(O, C, names)
        account_view(names, O, H, L, C, sc, 5, 1, 2, 'session call')
        account_view(names, O, H, L, C, sc, 5, 1, 2, 'session call', with_trend_only=True)
        account_view(names, O, H, L, C, sc, 3, 1, 3, 'session call')
    else:
        main()
