"""Which levels give a V reversal, and which get swept a second time before the real turn?

Usage: python3 -I v_vs_resweep.py <dir of Nasdaq 1-minute .bi5>

Unit of study: a swing low on the 5-minute cash-session chart (lowest low of 3 bars each side), mirrored for highs.
A = ATR(14) of 5-minute bars. From the bar that confirms the swing, the next 3 hours (36 bars) decide the outcome:
  V          price reaches the swing + 3A without trading below it.
  RESWEEP    price trades below the swing by at most 1A, a 5-minute bar closes back above it within 6 bars, and price then
             reaches the swing + 3A before making a lower low than the sweep.
  FAILED     price trades below the swing and neither of the above happens (the level broke).
  (no result inside 3 hours or before the close: left out.)
Level tags for the swing (it is "at" a level when its extreme is within 0.3A of it, or pierced it by up to 1A and the bar
closed back): prior day low/high, prior day close, today's open, opening 30-minute range, round 100, 5-day extreme,
an earlier swing of the same session (equal lows/highs), or none of these.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot_strategies_intraday as B  # noqa: E402

K, HORIZON = 3, 36


def main():
    names, O, H, L, C, V = B.load_sessions(sys.argv[1])
    D = len(O)
    o5, h5, l5, c5 = O[:, ::5], H.reshape(D, 78, 5).max(axis=2), L.reshape(D, 78, 5).min(axis=2), C[:, 4::5]
    fc, fh, fl = c5.ravel(), h5.ravel(), l5.ravel()
    pc = np.roll(fc, 1)
    pc[0] = fc[0]
    tr = np.maximum(fh - fl, np.maximum(abs(fh - pc), abs(fl - pc)))
    atr = (np.convolve(tr, np.ones(14) / 14, mode='full')[:len(tr)]).reshape(D, 78)
    e = np.empty(len(fc))
    k, v = 2 / 201, fc[0]
    for i, x in enumerate(fc):
        v = x * k + v * (1 - k)
        e[i] = v
    ema200 = e.reshape(D, 78)
    day_hi, day_lo, day_cl = h5.max(axis=1), l5.min(axis=1), c5[:, -1]
    rows = []
    for d in range(6, D):
        for sign in (1, -1):  # 1: swing low (support), -1: swing high (resistance); prices are mirrored through `sign`
            ext = l5[d] if sign == 1 else -h5[d]      # the extreme, as a "low"
            opp = h5[d] if sign == 1 else -l5[d]      # the other side, as a "high"
            cl = c5[d] * sign
            prior_swings = []
            for i in range(K, 78 - K - 2):
                w = ext[i - K:i + K + 1]
                if ext[i] != w.min() or list(w).index(ext[i]) != K:
                    continue
                A = atr[d, i]
                if A <= 0:
                    continue
                Lw = ext[i]
                # ---- outcome ----
                out, j0 = None, i + K + 1
                end = min(78, j0 + HORIZON)
                j = j0
                while j < end:
                    if ext[j] < Lw:
                        break
                    if opp[j] >= Lw + 3 * A:
                        out = 'V'
                        break
                    j += 1
                if out is None and j < end:
                    sweep_low, reclaimed = ext[j], None
                    for q in range(j, min(end, j + 6)):
                        sweep_low = min(sweep_low, ext[q])
                        if cl[q] > Lw:
                            reclaimed = q
                            break
                    if reclaimed is None or Lw - sweep_low > A:
                        out = 'FAILED'
                    else:
                        out = None
                        for q in range(reclaimed + 1, min(78, reclaimed + 1 + HORIZON)):
                            if ext[q] < sweep_low:
                                out = 'FAILED'
                                break
                            if opp[q] >= Lw + 3 * A:
                                out = 'RESWEEP'
                                break
                # ---- tags ----
                def at(level):
                    lv = level * sign
                    return abs(Lw - lv) <= 0.3 * A or (lv - A <= Lw < lv and cl[i] > lv)
                tags = []
                if at(day_lo[d - 1] if sign == 1 else day_hi[d - 1]):
                    tags.append('prior day low/high')
                if at(day_cl[d - 1]):
                    tags.append('prior day close')
                if at(O[d, 0]) and i >= 3:
                    tags.append("today's open")
                if i >= 6 and at(l5[d, :6].min() if sign == 1 else h5[d, :6].max()):
                    tags.append('opening 30m range')
                px = Lw * sign
                if abs(px - round(px / 100) * 100) <= 0.3 * A:
                    tags.append('round 100')
                if at(day_lo[d - 5:d].min() if sign == 1 else day_hi[d - 5:d].max()):
                    tags.append('5-day low/high')
                if any(abs(Lw - p) <= 0.3 * A or (p - A <= Lw < p and cl[i] > p) for p in prior_swings):
                    tags.append('earlier swing today (equal lows/highs)')
                if not tags:
                    tags.append('no level (mid-air)')
                flush = (opp[max(0, i - 6):i + 1].max() - Lw) >= 3 * A
                with_trend = (c5[d, i] - ema200[d, i]) * sign > 0   # a low while above the 200 EMA: turning with the trend
                first_of_day = Lw <= ext[:i + 1].min()             # the low of the day so far
                prior_swings.append(Lw)
                if out:
                    rows.append(dict(out=out, tags=tags, flush=flush, wt=with_trend, lod=first_of_day, minute=i * 5, year=names[d][:4], sign=sign))

    def line(label, v):
        n = len(v)
        if n < 40:
            return f'  {label:<46} n={n}'
        a, b, c = (sum(x['out'] == o for x in v) / n * 100 for o in ('V', 'RESWEEP', 'FAILED'))
        held = a + b
        return f'  {label:<46} n={n:5d} | V {a:4.0f}% | resweep then reversal {b:4.0f}% | failed {c:4.0f}% | of the ones that held, V share {a / held * 100 if held else 0:3.0f}%'

    print(f'sessions {D - 6}, swings with a result {len(rows)}')
    print(line('ALL swings', rows))
    print('\nBy level:')
    for t in ('prior day low/high', '5-day low/high', 'prior day close', "today's open", 'opening 30m range', 'round 100',
              'earlier swing today (equal lows/highs)', 'no level (mid-air)'):
        print(line(t, [x for x in rows if t in x['tags']]))
    print(line('two or more levels together', [x for x in rows if len(x['tags']) >= 2 and 'no level (mid-air)' not in x['tags']]))
    print('\nBy how price arrived and where it is:')
    print(line('fast flush into it (3 ATR in 30 minutes)', [x for x in rows if x['flush']]))
    print(line('slow grind into it', [x for x in rows if not x['flush']]))
    print(line('turning WITH the 200 EMA trend', [x for x in rows if x['wt']]))
    print(line('turning AGAINST the trend', [x for x in rows if not x['wt']]))
    print(line('it is the low/high of the day so far', [x for x in rows if x['lod']]))
    print(line('inside the day range (a higher low / lower high)', [x for x in rows if not x['lod']]))
    print(line('swing lows', [x for x in rows if x['sign'] == 1]))
    print(line('swing highs', [x for x in rows if x['sign'] == -1]))
    print('\nCombinations:')
    print(line('with trend + inside the day range', [x for x in rows if x['wt'] and not x['lod']]))
    print(line('with trend + low/high of day', [x for x in rows if x['wt'] and x['lod']]))
    print(line('against trend + low/high of day', [x for x in rows if not x['wt'] and x['lod']]))
    print(line('against trend + flush + low/high of day', [x for x in rows if not x['wt'] and x['lod'] and x['flush']]))
    print(line('equal lows/highs + against trend', [x for x in rows if 'earlier swing today (equal lows/highs)' in x['tags'] and not x['wt']]))
    print(line('equal lows/highs + with trend', [x for x in rows if 'earlier swing today (equal lows/highs)' in x['tags'] and x['wt']]))
    print(line('prior day low/high + against trend', [x for x in rows if 'prior day low/high' in x['tags'] and not x['wt']]))
    print(line('prior day low/high + with trend', [x for x in rows if 'prior day low/high' in x['tags'] and x['wt']]))
    print('\nBy time (New York):')
    for lab, a, b in (('09:45-10:30', 15, 60), ('10:30-12:00', 60, 150), ('12:00-14:00', 150, 270), ('14:00-15:30', 270, 360)):
        print(line(lab, [x for x in rows if a <= x['minute'] < b]))
    print('\nBy year:')
    for y in sorted({x['year'] for x in rows}):
        print(line(y, [x for x in rows if x['year'] == y]))


if __name__ == '__main__':
    main()
