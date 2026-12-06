"""Two 10:00 New York strategies on 1-minute Nasdaq bars, each compared with the same rule at other times of day.

Usage: python3 -I ten_am_swing_strategies.py <dir of Nasdaq 1-minute .bi5>

A. REVERSAL AT THE ANCHOR TIME (described for a high; lows are mirrored)
   1. Inside the 11 minutes around the anchor (09:55 to 10:05 for 10:00) a bar makes the highest high since 15 minutes
      before the anchor, after a 1-minute up move of at least 12 points.
   2. Trigger: within 10 minutes a 1-minute bar closes below the last 1-minute swing low that preceded the high
      (the 1-minute trend has turned). If the high is exceeded first there is no trade. Enter at the next open.
   3. Stop: 2 points above the swing high. Stops wider than 60 points or tighter than 5 are skipped.
   4. Target: the closest draw on liquidity below the entry: an untaken 5-minute swing low from earlier in the session,
      the session low so far, the prior day's low or the prior day's close. Also shown: a fixed 2R target, and holding to 15:55.
B. RETEST OF THE ANCHOR SWING LATER IN THE DAY
   1. The swing: the extreme made in the same 11 minutes that is still the extreme 30 minutes after the anchor, with price
      at least 20 points away from it by then. Zone = from that bar's body edge to its wick.
   2. Later, price comes back into the zone (within 3 points).
      touch   sell the body edge on first touch, stop 10 points beyond the wick.
      bounce  wait for a 1-minute close back out of the zone (at least 3 points) within 10 minutes without the wick being
              exceeded by more than 5 points; enter next open, stop 2 points beyond the retest extreme.
Costs: 2 points per round trip, 1 more on a stop. Stop is assumed to be hit before the target inside a minute. Flat at 15:55.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot_strategies_intraday as B  # noqa: E402

N, FLAT = B.N, 385
COST, SLIP = 2.0, 1.0


def walk(Hd, Ld, Cd, k, s, entry, stop, target):
    for m in range(k, FLAT + 1):
        if (Ld[m] <= stop) if s == 1 else (Hd[m] >= stop):
            return (stop - entry) * s - SLIP - COST, 'stop'
        if target is not None and m > k and ((Hd[m] >= target) if s == 1 else (Ld[m] <= target)):
            return (target - entry) * s - COST, 'target'
    return (Cd[FLAT] - entry) * s - COST, 'time'


def dol_levels(h5, l5, d, upto_bar, sign, day_hi, day_lo, day_cl, Hd, Ld, upto_min):
    """Untaken liquidity in the direction of the trade. sign=-1: lows below (for a short); +1: highs above."""
    out = []
    if sign == -1:
        for b in range(2, upto_bar - 2):
            if l5[d, b] == l5[d, b - 2:b + 3].min() and Ld[(b + 1) * 5:upto_min].min(initial=1e18) > l5[d, b]:
                out.append(l5[d, b])
        out += [Ld[:upto_min].min(), day_lo[d - 1], day_cl[d - 1]]
    else:
        for b in range(2, upto_bar - 2):
            if h5[d, b] == h5[d, b - 2:b + 3].max() and Hd[(b + 1) * 5:upto_min].max(initial=-1e18) < h5[d, b]:
                out.append(h5[d, b])
        out += [Hd[:upto_min].max(), day_hi[d - 1], day_cl[d - 1]]
    return out


def strategy_a(O, H, L, C, names, a, ctx):
    h5, l5, e200, day_hi, day_lo, day_cl = ctx
    rows = []
    for d in range(2, len(O)):
        Hd, Ld, Cd, Od = H[d], L[d], C[d], O[d]
        for sign in (1, -1):      # 1: swing high -> short; -1: swing low -> long
            X = Hd if sign == 1 else -Ld          # "high" in mirrored space
            Y = -Ld if sign == 1 else Hd          # "-low" in mirrored space
            w0, w1 = a - 5, a + 5
            i = w0 + int(np.argmax(X[w0:w1 + 1]))
            if X[i] < X[a - 15:w1 + 1].max():
                continue
            if X[i] + Y[max(0, i - 15):i + 1].max() < 12:      # rise into the high: X[i] - min(low)
                continue
            # last 1-minute swing low before the high (lowest of 2 bars each side), else the low of the 3 bars before it
            ref = None
            for q in range(i - 2, max(i - 12, 2), -1):
                seg = -Y[q - 2:q + 3]
                if -Y[q] == seg.min():
                    ref = -Y[q]
                    break
            if ref is None:
                ref = (-Y[max(0, i - 3):i]).min() if i >= 1 else None
            if ref is None:
                continue
            trig = None
            for m in range(i + 1, min(i + 11, FLAT - 5)):
                if X[m] > X[i]:
                    break
                c = Cd[m] if sign == 1 else -Cd[m]
                if c < ref:
                    trig = m
                    break
            if trig is None:
                continue
            s = -sign
            entry = Od[trig + 1]
            stop = (Hd[i:trig + 1].max() + 2) if sign == 1 else (Ld[i:trig + 1].min() - 2)
            risk = (stop - entry) * sign
            if not 5 <= risk <= 60:
                continue
            lv = dol_levels(h5, l5, d, (trig + 1) // 5, s, day_hi, day_lo, day_cl, Hd, Ld, trig + 1)
            cands = [x for x in lv if (entry - x) * sign >= 3]
            tgt = (max(cands) if sign == 1 else min(cands)) if cands else None
            res = {}
            if tgt is not None:
                res['dol'] = walk(Hd, Ld, Cd, trig + 1, s, entry, stop, tgt)[0]
            res['2R'] = walk(Hd, Ld, Cd, trig + 1, s, entry, stop, entry + s * 2 * risk)[0]
            res['hold'] = walk(Hd, Ld, Cd, trig + 1, s, entry, stop, None)[0]
            b5 = (trig + 1) // 5 - 1
            with_trend = (C[d, (b5 + 1) * 5 - 1] - e200[d, b5]) * s > 0
            rows.append(dict(d=d, risk=risk, rr=None if tgt is None else abs(entry - tgt) / risk, res=res, wt=with_trend, year=names[d][:4], s=s, i=i, trig=trig, entry=entry, sign=sign))
            break
    return rows


def strategy_b(O, H, L, C, names, a, ctx):
    h5, l5, e200, day_hi, day_lo, day_cl = ctx
    rows, swings, retests = [], 0, 0
    for d in range(2, len(O)):
        Hd, Ld, Cd, Od = H[d], L[d], C[d], O[d]
        for sign in (1, -1):
            X = Hd if sign == 1 else -Ld
            Cm = Cd if sign == 1 else -Cd
            Om = Od if sign == 1 else -Od
            w0, w1 = a - 5, a + 5
            i = w0 + int(np.argmax(X[w0:w1 + 1]))
            if X[i] < X[a - 15:a + 31].max():
                continue
            if X[i] - Cm[a + 30] < 20:
                continue
            swings += 1
            level = X[i]
            edge = max(Om[i], Cm[i])           # body edge nearest the wick
            s = -sign
            t0 = a + 31
            touch = next((m for m in range(t0, FLAT - 5) if X[m] >= edge - 3), None)
            if touch is None:
                break
            retests += 1
            out = dict(d=d, year=names[d][:4], s=s, minute=touch, res={}, i=i, sign=sign, level=level * sign, edge=edge * sign)
            b5 = touch // 5 - 1
            out['wt'] = (C[d, (b5 + 1) * 5 - 1] - e200[d, b5]) * s > 0
            # touch entry: limit at the body edge (or the open if it gaps through), stop 10 beyond the wick
            e_m = max(edge, Om[touch]) if Om[touch] > edge else edge
            if X[touch] >= edge:
                entry = e_m * sign
                stop = (level + 10) * sign
                risk = abs(stop - entry)
                if 5 <= risk <= 80:
                    for lab, tg in (('2R', entry + s * 2 * risk), ('3R', entry + s * 3 * risk), ('hold', None)):
                        out['res']['touch ' + lab] = (walk(Hd, Ld, Cd, touch, s, entry, stop, tg)[0], risk)
            # bounce entry
            for m in range(touch, min(touch + 11, FLAT - 5)):
                if X[m] > level + 5:
                    break
                if Cm[m] < edge - 3 and Cm[m] < Om[m]:
                    entry = Od[m + 1]
                    ext = X[touch:m + 1].max()
                    stop = (ext + 2) * sign
                    risk = (stop - entry) * sign
                    if 5 <= risk <= 60:
                        for lab, tg in (('2R', entry + s * 2 * risk), ('3R', entry + s * 3 * risk), ('hold', None)):
                            out['res']['bounce ' + lab] = (walk(Hd, Ld, Cd, m + 1, s, entry, stop, tg)[0], risk)
                    break
            rows.append(out)
            break
    return rows, swings, retests


def line(label, pts, risks, days, half, years, yr_of):
    if len(pts) < 25:
        return f'    {label:<30} n={len(pts)}'
    p, r = np.array(pts), np.array(pts) / np.array(risks)
    eq = np.cumsum(r)
    by = {y: 0.0 for y in years}
    for x, y in zip(r, yr_of):
        by[y] += x
    h1 = sum(x for x, dd in zip(r, days) if dd < half)
    h2 = sum(x for x, dd in zip(r, days) if dd >= half)
    return (f'    {label:<30} n={len(p):4d} win {(p > 0).mean() * 100:3.0f}% | avg {r.mean():+.2f}R ({p.mean():+5.1f} pts) | total {r.sum():+6.1f}R | worst run {(eq - np.maximum.accumulate(eq)).min():+5.1f}R'
            f' | stop {np.median(risks):3.0f} | halves {h1:+5.1f} / {h2:+5.1f} | ' + ' '.join(f'{y} {by[y]:+.0f}' for y in years))


def main():
    names, O, H, L, C, V = B.load_sessions(sys.argv[1])
    D = len(O)
    h5, l5, c5 = H.reshape(D, 78, 5).max(axis=2), L.reshape(D, 78, 5).min(axis=2), C[:, 4::5]
    e = np.empty(D * 78)
    k, v = 2 / 201, c5[0, 0]
    for i, x in enumerate(c5.ravel()):
        v = x * k + v * (1 - k)
        e[i] = v
    ctx = (h5, l5, e.reshape(D, 78), h5.max(axis=1), l5.min(axis=1), c5[:, -1])
    years = sorted({n[:4] for n in names})
    half = D // 2
    clock = lambda a: f'{(570 + a) // 60:02d}:{(570 + a) % 60:02d}'  # noqa: E731
    print(f'sessions {D}, {names[0]} to {names[-1]}')

    print('\n================ A. REVERSAL AT THE ANCHOR TIME ================')
    for a in (30, 15, 45, 60, 90, 120, 180, 240):
        rows = strategy_a(O, H, L, C, names, a, ctx)
        print(f'\n  anchor {clock(a)}{"   <-- the 10:00 strategy" if a == 30 else ""}: setups {len(rows)} ({len(rows) / D * 100:.0f}% of sessions)')
        for key, lab in (('dol', 'target: closest DOL'), ('2R', 'target: 2R'), ('hold', 'hold to 15:55')):
            sub = [r for r in rows if key in r['res']]
            print(line(lab, [r['res'][key] for r in sub], [r['risk'] for r in sub], [r['d'] for r in sub], half, years, [r['year'] for r in sub]))
        if a == 30:
            sub = [r for r in rows if 'dol' in r['res']]
            print(f'    closest DOL is typically {np.median([r["rr"] for r in sub]):.1f}R away (a quarter are under {np.percentile([r["rr"] for r in sub], 25):.1f}R)')
            for lab, f in (('DOL at least 1R away', lambda r: r['rr'] >= 1), ('DOL at least 2R away', lambda r: r['rr'] >= 2), ('with the 5m 200 EMA trend', lambda r: r['wt']),
                           ('against the trend', lambda r: not r['wt']), ('shorts (10:00 high)', lambda r: r['s'] == -1), ('longs (10:00 low)', lambda r: r['s'] == 1)):
                s2 = [r for r in sub if f(r)]
                print(line('  DOL, ' + lab, [r['res']['dol'] for r in s2], [r['risk'] for r in s2], [r['d'] for r in s2], half, years, [r['year'] for r in s2]))

    print('\n================ B. RETEST OF THE ANCHOR SWING LATER IN THE DAY ================')
    for a in (30, 60, 90, 120, 180):
        rows, swings, retests = strategy_b(O, H, L, C, names, a, ctx)
        print(f'\n  anchor {clock(a)}{"   <-- the 10:00 strategy" if a == 30 else ""}: swing formed on {swings} sessions ({swings / D * 100:.0f}%), retested later on {retests} ({retests / max(swings, 1) * 100:.0f}% of those)')
        for key in ('touch 2R', 'touch 3R', 'touch hold', 'bounce 2R', 'bounce 3R', 'bounce hold'):
            sub = [r for r in rows if key in r['res']]
            print(line(key, [r['res'][key][0] for r in sub], [r['res'][key][1] for r in sub], [r['d'] for r in sub], half, years, [r['year'] for r in sub]))
        if a == 30:
            for lab, f in (('with the trend', lambda r: r['wt']), ('against the trend', lambda r: not r['wt']), ('retest before 12:00', lambda r: r['minute'] < 150), ('retest after 12:00', lambda r: r['minute'] >= 150)):
                for key in ('touch 2R', 'bounce 2R'):
                    sub = [r for r in rows if key in r['res'] and f(r)]
                    print(line(f'  {key}, {lab}', [r['res'][key][0] for r in sub], [r['res'][key][1] for r in sub], [r['d'] for r in sub], half, years, [r['year'] for r in sub]))


if __name__ == '__main__':
    main()
