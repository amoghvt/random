"""On which days does the 10:00 reversal work? Conditions knowable at entry, found on the first half, checked on the second.

Usage: python3 -I ten_am_conditions.py <dir of Nasdaq 1-minute .bi5> [<us_events.json.gz>]

Setups come from ten_am_swing_strategies.py (strategy A: 1-minute reversal around 10:00, stop beyond the 10:00 swing;
strategy B: later retest of the 10:00 swing). Every condition below uses only information available at the entry.
For each condition the average result is shown when it is true and when it is false, separately for the first and the
second half of the history. A condition counts only if it is positive in BOTH halves with at least 15 trades in each.
Results in R after costs. Three exits for A: closest DOL, fixed 2R, hold to 15:55.
"""
import datetime
import gzip
import json
import os
import sys
import zoneinfo

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot_strategies_intraday as B  # noqa: E402
import ten_am_swing_strategies as T  # noqa: E402

ET = zoneinfo.ZoneInfo('America/New_York')


def ten_am_release_days(path):
    out = set()
    if not path:
        return out
    for e in json.loads(gzip.open(path).read()):
        if e.get('importance', -1) < 1:
            continue
        d = datetime.datetime.fromisoformat(e['date'].replace('Z', '+00:00')).astimezone(ET)
        if d.hour == 10 and d.minute == 0:
            out.add(d.date().isoformat())
    return out


def main():
    names, O, H, L, C, V = B.load_sessions(sys.argv[1])
    D = len(O)
    h5, l5, c5 = H.reshape(D, 78, 5).max(axis=2), L.reshape(D, 78, 5).min(axis=2), C[:, 4::5]
    e = np.empty(D * 78)
    k, v = 2 / 201, c5[0, 0]
    for i, x in enumerate(c5.ravel()):
        v = x * k + v * (1 - k)
        e[i] = v
    day_hi, day_lo, day_cl = h5.max(axis=1), l5.min(axis=1), c5[:, -1]
    ctx = (h5, l5, e.reshape(D, 78), day_hi, day_lo, day_cl)
    rng = day_hi - day_lo
    rel10 = ten_am_release_days(sys.argv[2] if len(sys.argv) > 2 else None)
    cal_from = min(rel10) if rel10 else '9999'
    half = D // 2
    rows = [r for r in T.strategy_a(O, H, L, C, names, 30, ctx) if r['d'] >= 51]

    def feats(r):
        d, i, sign, entry = r['d'], r['i'], r['sign'], r['entry']        # sign=1: 10:00 high, we short
        Hd, Ld = H[d], L[d]
        swing = Hd[i] if sign == 1 else Ld[i]
        pc, op = day_cl[d - 1], O[d, 0]
        adr = rng[d - 20:d].mean()
        run = (swing - op) * sign                                        # how far the open-to-swing move went, in the swing's direction
        f = {}
        f['swing is the high/low of the day so far'] = (swing >= Hd[:i + 1].max()) if sign == 1 else (swing <= Ld[:i + 1].min())
        f['swing took out the prior day high/low'] = (swing > day_hi[d - 1]) if sign == 1 else (swing < day_lo[d - 1])
        f['swing took out the 09:30-09:45 range'] = (swing > Hd[:15].max()) if sign == 1 else (swing < Ld[:15].min())
        f['fade points back toward the prior close'] = (entry - pc) * sign > 0
        f['fade points back toward the open'] = (entry - op) * sign > 0
        f['day gapped in the swing direction (fade = gap fill)'] = (op - pc) * sign > 0
        f['gap larger than 0.5%'] = abs(op / pc - 1) > 0.005
        f['open-to-swing run above 40% of the average day range'] = run > 0.4 * adr
        f['open-to-swing run under 15% of the average day range'] = run < 0.15 * adr
        f['fade agrees with the 50-day trend'] = ((pc > day_cl[d - 50:d].mean()) and sign == -1) or ((pc < day_cl[d - 50:d].mean()) and sign == 1)
        f['fade agrees with the 5m 200 EMA'] = bool(r['wt'])
        f['prior day closed in the fade direction'] = (day_cl[d - 1] - O[d - 1, 0]) * sign < 0
        f['prior day range above its 20-day average'] = rng[d - 1] > adr
        f['open inside the prior day range'] = day_lo[d - 1] <= op <= day_hi[d - 1]
        f['stop 30 points or less'] = r['risk'] <= 30
        f['swing bar within a minute of 10:00'] = abs(i - 30) <= 1
        f['swing after 10:00 (10:01-10:05)'] = i > 30
        f['short (10:00 high)'] = sign == 1
        wd = datetime.date.fromisoformat(names[d]).weekday()
        for n, lab in enumerate(('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday')):
            f[lab] = wd == n
        if names[d] >= cal_from:
            f['10:00 data release that day'] = names[d] in rel10
        f['first 30 minutes range above 35% of average day range'] = (Hd[:30].max() - Ld[:30].min()) > 0.35 * adr
        return f

    for r in rows:
        r['f'] = {k: bool(v) for k, v in feats(r).items()}
    keys = ['dol', '2R', 'hold']

    def avg(sub, key):
        v = [x['res'][key] / x['risk'] for x in sub if key in x['res']]
        return (np.mean(v) if v else float('nan')), len(v)

    print(f'Strategy A setups at 10:00: {len(rows)}. First half {sum(r["d"] < half for r in rows)}, second half {sum(r["d"] >= half for r in rows)}.')
    print('All setups: ' + ' | '.join(f'{k}: first half {avg([r for r in rows if r["d"] < half], k)[0]:+.2f}R, second half {avg([r for r in rows if r["d"] >= half], k)[0]:+.2f}R' for k in keys))
    print(f'\n{"condition":<58} {"":>4} | {"DOL target":^23} | {"2R target":^23} | {"hold to 15:55":^23}')
    print(f'{"":<58} {"n":>4} | {"1st half":>11} {"2nd half":>11} | {"1st half":>11} {"2nd half":>11} | {"1st half":>11} {"2nd half":>11}')
    passed = []
    names_f = sorted({k for r in rows for k in r['f']})
    for name in names_f:
        for val in (True, False):
            sub = [r for r in rows if r['f'].get(name) is val]
            if len(sub) < 20:
                continue
            a, b = [r for r in sub if r['d'] < half], [r for r in sub if r['d'] >= half]
            cells, ok = [], []
            for key in keys:
                (x, nx), (y, ny) = avg(a, key), avg(b, key)
                cells.append(f'{x:+.2f}R ({nx:2d}) {y:+.2f}R ({ny:2d})')
                ok.append(x > 0 and y > 0 and nx >= 15 and ny >= 15)
            mark = '  <-- positive in both halves' if any(ok) else ''
            print(f'{("" if val else "NOT: ") + name:<58} {len(sub):>4} | ' + ' | '.join(f'{c:>23}' for c in cells) + mark)
            if any(ok):
                passed.append((name, val, [k for k, o in zip(keys, ok) if o]))
    print(f'\nConditions tested: {sum(1 for n in names_f for v in (True, False) if len([r for r in rows if r["f"].get(n) is v]) >= 20)}. Positive in both halves on at least one exit: {len(passed)}.')
    for name, val, ks in passed:
        sub = [r for r in rows if r['f'].get(name) is val]
        for key in ks:
            v = [(x['res'][key] / x['risk'], x['year']) for x in sub if key in x['res']]
            by = {}
            for rr, y in v:
                by.setdefault(y, []).append(rr)
            print(f'  {("" if val else "NOT: ") + name} [{key}]: n={len(v)}, avg {np.mean([q[0] for q in v]):+.2f}R, win {np.mean([q[0] > 0 for q in v]) * 100:.0f}%, by year ' + ' '.join(f'{y} {np.sum(q):+.1f}R ({len(q)})' for y, q in sorted(by.items())))

    # what winners and losers looked like (hold exit), descriptive only
    win = [r for r in rows if r['res']['hold'] > 0]
    lose = [r for r in rows if r['res']['hold'] <= 0]
    print(f'\nWinners ({len(win)}) vs losers ({len(lose)}) on the hold exit: share of each group where the condition is true')
    diffs = []
    for name in names_f:
        a = [r['f'][name] for r in win if name in r['f']]
        b = [r['f'][name] for r in lose if name in r['f']]
        if len(a) >= 10 and len(b) >= 10:
            diffs.append((np.mean(a) - np.mean(b), name, np.mean(a), np.mean(b)))
    for dlt, name, a, b in sorted(diffs, key=lambda x: -abs(x[0]))[:8]:
        print(f'  {name:<58} winners {a * 100:3.0f}%  losers {b * 100:3.0f}%  (difference {dlt * 100:+.0f} points)')

    # ---- strategy B ----
    rb, swings, retests = T.strategy_b(O, H, L, C, names, 30, ctx)
    rb = [r for r in rb if r['d'] >= 51]
    print(f'\nStrategy B (retest of the 10:00 swing): {len(rb)} retests')

    def fb(r):
        d, i, sign, m = r['d'], r['i'], r['sign'], r['minute']
        Hd, Ld = H[d], L[d]
        level = r['level']
        away = ((level - Ld[i:m].min()) if sign == 1 else (Hd[i:m].max() - level))
        adr = rng[d - 20:d].mean()
        pc = day_cl[d - 1]
        return {
            'swing is still the high/low of the day at the retest': (level >= Hd[:m].max() - 1e-9) if sign == 1 else (level <= Ld[:m].min() + 1e-9),
            'price moved away more than 25% of the average day range': away > 0.25 * adr,
            'retest before 12:00': m < 150, 'retest after 14:00': m >= 270,
            'bounce agrees with the 50-day trend': ((pc > day_cl[d - 50:d].mean()) and sign == -1) or ((pc < day_cl[d - 50:d].mean()) and sign == 1),
            'bounce agrees with the 5m 200 EMA': bool(r['wt']),
            'first return to the zone took over 90 minutes': m - i > 90,
            'short (10:00 high)': sign == 1,
        }
    for r in rb:
        r['f'] = {k: bool(v) for k, v in fb(r).items()}
    kb = ['touch 2R', 'bounce 2R', 'bounce hold']
    print(f'{"condition":<58} {"n":>4} | ' + ' | '.join(f'{k + ": 1st / 2nd half":^26}' for k in kb))
    passed_b = 0
    for name in sorted({k for r in rb for k in r['f']}):
        for val in (True, False):
            sub = [r for r in rb if r['f'][name] is val]
            if len(sub) < 20:
                continue
            cells, ok = [], False
            for key in kb:
                a = [x['res'][key][0] / x['res'][key][1] for x in sub if key in x['res'] and x['d'] < half]
                b = [x['res'][key][0] / x['res'][key][1] for x in sub if key in x['res'] and x['d'] >= half]
                x, y = (np.mean(a) if a else float('nan')), (np.mean(b) if b else float('nan'))
                cells.append(f'{x:+.2f}R ({len(a):2d}) {y:+.2f}R ({len(b):2d})')
                ok = ok or (x > 0 and y > 0 and len(a) >= 15 and len(b) >= 15)
            passed_b += ok
            print(f'{("" if val else "NOT: ") + name:<58} {len(sub):>4} | ' + ' | '.join(f'{c:>26}' for c in cells) + ('  <-- positive in both halves' if ok else ''))
    print(f'Strategy B conditions positive in both halves: {passed_b}')


if __name__ == '__main__' and not (len(sys.argv) > 2 and sys.argv[2] == 'combo'):
    main()


def combo(argv):
    """The conditions that passed, stacked. Fitted on the whole history, so treat the result as an upper bound."""
    names, O, H, L, C, V = B.load_sessions(argv[1])
    D = len(O)
    h5, l5, c5 = H.reshape(D, 78, 5).max(axis=2), L.reshape(D, 78, 5).min(axis=2), C[:, 4::5]
    e = np.empty(D * 78)
    k, v = 2 / 201, c5[0, 0]
    for i, x in enumerate(c5.ravel()):
        v = x * k + v * (1 - k)
        e[i] = v
    ctx = (h5, l5, e.reshape(D, 78), h5.max(axis=1), l5.min(axis=1), c5[:, -1])
    rel10 = ten_am_release_days(argv[3] if len(argv) > 3 else None)
    rows = [r for r in T.strategy_a(O, H, L, C, names, 30, ctx) if r['d'] >= 51]
    half = D // 2

    def show(label, sub):
        r = np.array([x['res']['hold'] / x['risk'] for x in sub])
        if len(r) < 8:
            print(f'  {label:<64} n={len(r)}')
            return
        by = {}
        for x in sub:
            by.setdefault(x['year'], []).append(x['res']['hold'] / x['risk'])
        se = r.std(ddof=1) / len(r) ** 0.5
        print(f'  {label:<64} n={len(r):3d} win {(r > 0).mean() * 100:3.0f}% avg {r.mean():+.2f}R (+/- {1.96 * se:.2f}) total {r.sum():+5.1f}R | best trade {r.max():+.1f}R | without the 3 best {np.sort(r)[:-3].sum():+5.1f}R | '
              + ' '.join(f'{y} {np.sum(q):+.1f}' for y, q in sorted(by.items())))
    print('\nHold-to-15:55 exit, conditions stacked (fitted on all the data):')
    show('all 10:00 reversal setups', rows)
    a = [r for r in rows if not r['wt']]
    show('against the 5m 200 EMA', a)
    b = [r for r in a if r['risk'] > 30]
    show('  + stop wider than 30 points', b)
    c = [r for r in b if names[r['d']] not in rel10]
    show('  + no 10:00 data release (dates known from 2024-07 only)', c)
    show('  same, shorts only', [r for r in c if r['sign'] == 1])
    print('  The same stacked rule at other anchor times (against the 200 EMA, stop over 30, hold):')
    for anchor in (15, 45, 60, 90, 120, 180, 240):
        rr = [r for r in T.strategy_a(O, H, L, C, names, anchor, ctx) if r['d'] >= 51 and not r['wt'] and r['risk'] > 30]
        show(f'    anchor {(570 + anchor) // 60:02d}:{(570 + anchor) % 60:02d}', rr)


if __name__ == '__main__' and len(sys.argv) > 2 and sys.argv[2] == 'combo':
    combo(sys.argv)
