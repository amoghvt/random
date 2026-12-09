"""Hour-by-hour behaviour of Nasdaq and gold (New York time, 24-hour market), and whether structure at the START of an
hour means more than the same structure at a random time.

Usage: python3 -I time_of_day_map.py <name> <dir of 1-minute .bi5> <cost as a fraction of price per round trip>
       e.g.  GOLD <gold dir> 0.00008     NASDAQ <nq dir> 0.00008

Part 1, the map. For every clock hour: its average range, how often it sets the session's high or low
(session = 18:00 to 17:00 New York), and what the rest of the hour does after the first 15 minutes
("follow-through": positive = the hour continues the way it started, negative = it reverses).
Part 2, structure at the hour open. LOWER HIGH AT THE OPEN OF THE HOUR: in the first 15 minutes price pushes above the
hour's open, the push stays below the previous hour's high, and by minute 15 price is back below the hour's open.
(Mirror: higher low.) Trade: enter at minute 15 against the failed push, stop just beyond the push, exit at the end of
the following hour (105 minutes) or at 2R. The same pattern is also measured starting at :30 as the "random time" control.
Every number is shown for the first and second half of the history; a pattern counts only if both agree.
"""
import datetime
import os
import sys
import zoneinfo

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ten_am_fade_backtest import load  # noqa: E402

ET = zoneinfo.ZoneInfo('America/New_York')


def grid(bars):
    """days x 1440 arrays of o, h, l, c on New York clock time; session day runs 18:00 -> 17:00."""
    idx = {}
    rows = []
    for t, o, h, lo, c in bars:
        d = datetime.datetime.fromtimestamp(t, ET)
        if d.weekday() == 5:
            continue
        key = d.date()
        if key not in idx:
            idx[key] = len(rows)
            rows.append(np.full((4, 1440), np.nan))
        rows[idx[key]][:, d.hour * 60 + d.minute] = (o, h, lo, c)
    days = sorted(idx)
    A = np.array([rows[idx[k]] for k in days])
    return days, A[:, 0], A[:, 1], A[:, 2], A[:, 3]


def hours(days, O, H, L, C, offset=0):
    """One record per (day, clock hour) with at least 50 of its 60 minutes. offset=30 shifts the 'hour' to start at :30."""
    out = []
    for d in range(len(days)):
        for hr in range(24):
            a = hr * 60 + offset
            b = a + 60
            if b > 1440:
                continue
            seg_c = C[d, a:b]
            ok = ~np.isnan(seg_c)
            if ok.sum() < 50 or np.isnan(O[d, a:a + 3]).all():
                continue
            o = O[d, a:b][~np.isnan(O[d, a:b])][0]
            f = slice(a, a + 15)
            if np.isnan(C[d, f]).all():
                continue
            c15 = C[d, f][~np.isnan(C[d, f])][-1]
            rec = dict(d=d, hr=hr, o=o, c15=c15, c=seg_c[ok][-1], h=np.nanmax(H[d, a:b]), l=np.nanmin(L[d, a:b]),
                       h15=np.nanmax(H[d, f]), l15=np.nanmin(L[d, f]), a=a)
            out.append(rec)
    return out


def add_context(recs):
    by = {(r['d'], r['a']): r for r in recs}
    last = []
    for r in recs:
        prev = by.get((r['d'], r['a'] - 60))
        r['ph'], r['pl'] = (prev['h'], prev['l']) if prev else (None, None)
        r['atr'] = np.mean(last[-20:]) if len(last) >= 10 else None
        last.append(r['h'] - r['l'])


def tstat(x):
    x = np.asarray(x)
    return x.mean() / (x.std(ddof=1) / len(x) ** 0.5) if len(x) > 5 and x.std() > 0 else 0.0


def lh_trades(recs, days, O, H, L, C, cost, go_with=False):
    """Lower high / higher low at the start of the hour. Returns per-trade dicts with R after costs.
    go_with=True takes the other side of the same setup: back in the direction of the first push, stop beyond the
    other end of the first 15 minutes."""
    out = []
    for r in recs:
        if r['ph'] is None or not r['atr']:
            continue
        A = r['atr']
        d, a = r['d'], r['a']
        for sign in (1, -1):   # 1: lower high -> short ; -1: higher low -> long
            push = (r['h15'] - r['o']) if sign == 1 else (r['o'] - r['l15'])
            inside = (r['h15'] < r['ph']) if sign == 1 else (r['l15'] > r['pl'])
            back = (r['c15'] < r['o']) if sign == 1 else (r['c15'] > r['o'])
            if push < 0.15 * A or not inside or not back:
                continue
            entry = r['c15']
            if go_with:
                stop = (r['l15'] - 0.05 * A) if sign == 1 else (r['h15'] + 0.05 * A)
                risk = (entry - stop) * sign
                s = sign
            else:
                stop = (r['h15'] + 0.05 * A) if sign == 1 else (r['l15'] - 0.05 * A)
                risk = (stop - entry) * sign
                s = -sign
            if risk <= 0 or risk < 3 * cost * entry:
                continue
            end = min(1440, a + 120)
            res = None
            for m in range(a + 15, end):
                if np.isnan(C[d, m]):
                    continue
                if (H[d, m] >= stop) if s == -1 else (L[d, m] <= stop):
                    res = -1.0
                    break
                if (L[d, m] <= entry - 2 * risk) if s == -1 else (H[d, m] >= entry + 2 * risk):
                    res = 2.0
                    break
                last = C[d, m]
            if res is None:
                res = (last - entry) * s / risk
            out.append(dict(d=d, hr=r['hr'], s=s, r=res - cost * entry / risk, risk=risk / entry))
            break
    return out


def main():
    name, folder, cost = sys.argv[1], sys.argv[2], float(sys.argv[3])
    bars = load(folder)
    days, O, H, L, C = grid(bars)
    half = len(days) // 2
    recs = hours(days, O, H, L, C)
    add_context(recs)
    print(f'================ {name}: {len(days)} days, {days[0]} to {days[-1]}; cost {cost * 1e4:.1f} bp per round trip ================')

    # session extremes: session = 18:00 previous day to 17:00
    hi_count, lo_count, sess = np.zeros(24), np.zeros(24), 0
    for d in range(1, len(days)):
        hs = np.r_[H[d - 1, 1080:], H[d, :1020]]
        ls = np.r_[L[d - 1, 1080:], L[d, :1020]]
        if np.isnan(hs).mean() > 0.3:
            continue
        sess += 1
        ih, il = int(np.nanargmax(hs)), int(np.nanargmin(ls))
        hi_count[((ih + 1080) % 1440) // 60] += 1
        lo_count[((il + 1080) % 1440) // 60] += 1

    print('\nPART 1. The map (New York time). Range and moves in basis points (1 bp = 0.01% of price).')
    print(f'{"hour":<6} {"n":>5} {"avg range":>9} {"sets session high":>17} {"low":>6} | follow-through after the first 15 min: {"all":>7} {"t":>5} {"1st half":>9} {"2nd half":>9} | {"first 15 min share of hour range":>32}')
    ft = {}
    for hr in range(24):
        v = [r for r in recs if r['hr'] == hr]
        if len(v) < 100:
            continue
        rng = np.mean([(r['h'] - r['l']) / r['o'] for r in v]) * 1e4
        cont = np.array([np.sign(r['c15'] - r['o']) * (r['c'] - r['c15']) / r['o'] for r in v]) * 1e4
        a = np.array([np.sign(r['c15'] - r['o']) * (r['c'] - r['c15']) / r['o'] for r in v if r['d'] < half]) * 1e4
        b = np.array([np.sign(r['c15'] - r['o']) * (r['c'] - r['c15']) / r['o'] for r in v if r['d'] >= half]) * 1e4
        share = np.mean([(r['h15'] - r['l15']) / max(r['h'] - r['l'], 1e-12) for r in v]) * 100
        ft[hr] = (cont.mean(), tstat(cont), a.mean(), b.mean())
        flag = '  <-- same sign in both halves, |t| > 2' if abs(tstat(cont)) > 2 and a.mean() * b.mean() > 0 else ''
        print(f'{hr:02d}:00  {len(v):>5} {rng:>9.1f} {hi_count[hr] / sess * 100:>16.1f}% {lo_count[hr] / sess * 100:>5.1f}% | {"":38} {cont.mean():>+7.2f} {tstat(cont):>+5.1f} {a.mean():>+9.2f} {b.mean():>+9.2f} | {share:>31.0f}%{flag}')

    print('\nPART 2. Lower high / higher low in the first 15 minutes of the hour, faded at minute 15 (R after costs)')
    tr = lh_trades(recs, days, O, H, L, C, cost)
    recs30 = hours(days, O, H, L, C, offset=30)
    add_context(recs30)
    tr30 = lh_trades(recs30, days, O, H, L, C, cost)

    def line(label, v):
        if len(v) < 60:
            return f'{label:<28} n={len(v)}'
        r = np.array([x['r'] for x in v])
        a = np.array([x['r'] for x in v if x['d'] < half])
        b = np.array([x['r'] for x in v if x['d'] >= half])
        flag = '  <-- positive in both halves' if a.mean() > 0 and b.mean() > 0 else ''
        return f'{label:<28} n={len(r):5d} win {(r > 0).mean() * 100:3.0f}% avg {r.mean():+.3f}R t {tstat(r):+.1f} | halves {a.mean():+.3f} / {b.mean():+.3f} | total {r.sum():+7.1f}R | median stop {np.median([x["risk"] for x in v]) * 1e4:4.1f} bp{flag}'
    print(line('ALL hours, at the hour open', tr))
    print(line('ALL hours, at :30 (control)', tr30))
    print(line('  shorts (lower high)', [x for x in tr if x['s'] == -1]))
    print(line('  longs (higher low)', [x for x in tr if x['s'] == 1]))
    good = []
    for hr in range(24):
        v = [x for x in tr if x['hr'] == hr]
        c = [x for x in tr30 if x['hr'] == hr]
        if len(v) >= 60:
            print(line(f'{hr:02d}:00', v))
            a = np.mean([x['r'] for x in v if x['d'] < half])
            b = np.mean([x['r'] for x in v if x['d'] >= half])
            if a > 0 and b > 0:
                good.append(hr)
            if len(c) >= 60:
                print('   ' + line(f'{hr:02d}:30 control', c))

    # PART 3: a system chosen on the first half only, scored on the second
    print('\nPART 3. System built on the FIRST half only, scored on the SECOND half')
    pick_fade = [hr for hr in range(24) if len([x for x in tr if x['hr'] == hr and x['d'] < half]) >= 30
                 and tstat([x['r'] for x in tr if x['hr'] == hr and x['d'] < half]) > 1.5]
    oos = [x for x in tr if x['hr'] in pick_fade and x['d'] >= half]
    print(f'  hours where the hour-open fade had t > 1.5 in the first half: {[f"{h:02d}:00" for h in pick_fade]}')
    if oos:
        r = np.array([x['r'] for x in oos])
        print(f'  second half on those hours: n={len(r)}, win {(r > 0).mean() * 100:.0f}%, avg {r.mean():+.3f}R, t {tstat(r):+.1f}, total {r.sum():+.1f}R')
    trw = lh_trades(recs, days, O, H, L, C, cost, go_with=True)
    print('\n  Both sides of the hour-open setup, per hour: FADE = against the first push, WITH = back in its direction')
    print(f'  {"hour":<6} | {"FADE: n":>8} {"1st half":>9} {"2nd half":>9} {"t":>5} | {"WITH: n":>8} {"1st half":>9} {"2nd half":>9} {"t":>5}')
    chosen = []
    for hr in range(24):
        cells = []
        for lab, src in (('fade', tr), ('with', trw)):
            v = [x for x in src if x['hr'] == hr]
            a_ = [x['r'] for x in v if x['d'] < half]
            b_ = [x['r'] for x in v if x['d'] >= half]
            if len(a_) < 25 or len(b_) < 25:
                cells.append(None)
                continue
            cells.append((len(v), np.mean(a_), np.mean(b_), tstat([x['r'] for x in v]), tstat(a_)))
            if tstat(a_) > 2:
                chosen.append((hr, lab, b_))
        if any(cells):
            print(f'  {hr:02d}:00  | ' + ' | '.join(f'{c[0]:>8} {c[1]:>+9.3f} {c[2]:>+9.3f} {c[3]:>+5.1f}' if c else f'{"":>34}' for c in cells))
    print('  Chosen on the first half alone (t > 2), then scored on the second half:')
    allr = []
    for hr, lab, b_ in chosen:
        print(f'    {hr:02d}:00 {lab}: second half n={len(b_)}, avg {np.mean(b_):+.3f}R, total {np.sum(b_):+.1f}R')
        allr += b_
    if allr:
        print(f'    together: n={len(allr)}, win {np.mean(np.array(allr) > 0) * 100:.0f}%, avg {np.mean(allr):+.3f}R, t {tstat(allr):+.1f}, total {np.sum(allr):+.1f}R')
    else:
        print('    none qualified')
    # follow-through system: hours with |t| > 2 in the first half, trade the sign in the second half
    picks = {}
    for hr in range(24):
        v = [r for r in recs if r['hr'] == hr and r['d'] < half]
        if len(v) < 100:
            continue
        x = np.array([np.sign(r['c15'] - r['o']) * (r['c'] - r['c15']) / r['o'] for r in v])
        if abs(tstat(x)) > 2:
            picks[hr] = 1 if x.mean() > 0 else -1
    print(f'  hours with a follow-through effect (|t| > 2) in the first half: ' + ', '.join(f'{h:02d}:00 {"continues" if s == 1 else "reverses"}' for h, s in picks.items()))
    res = []
    for r in recs:
        if r['hr'] in picks and r['d'] >= half and r['c15'] != r['o']:
            res.append((picks[r['hr']] * np.sign(r['c15'] - r['o']) * (r['c'] - r['c15']) / r['o'] - cost, r['hr'], r['d']))
    if res:
        x = np.array([q[0] for q in res]) * 1e4
        print(f'  second half, entering at minute 15 and exiting at the end of the hour: n={len(x)}, avg {x.mean():+.2f} bp after costs, t {tstat(x):+.1f}, total {x.sum():+.0f} bp')
        for hr in picks:
            y = np.array([q[0] for q in res if q[1] == hr]) * 1e4
            print(f'    {hr:02d}:00: n={len(y)}, avg {y.mean():+.2f} bp, total {y.sum():+.0f} bp')


if __name__ == '__main__':
    main()
