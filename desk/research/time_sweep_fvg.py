"""Time of day combined with liquidity sweeps and higher-timeframe fair value gaps, on 24-hour 1-minute data.

Usage: python3 -I time_sweep_fvg.py <name> <dir of 1-minute .bi5> <cost bp per round trip>

Every setup is looked for in the first 15 minutes of a clock hour (New York time) and, as the control, in the first
15 minutes after :30. Described for shorts; longs are mirrored. A = average range of the last 20 hours.
  sweep prior hour     price trades above the previous hour's high in the first 15 minutes, then a 1-minute bar closes
                       back below that high by minute 30. Short that close, stop just above the sweep high.
  sweep session level  the same, but the level is an untaken prior-session high, Asia-session high (18:00-03:00) or
                       London-session high (03:00-08:00).
  FVG tap              an unfilled bearish fair value gap on the 1-hour (or 4-hour) chart sits above; in the first
                       15 minutes price trades up into it without going through it, and at minute 15 is back below it.
                       Short at minute 15, stop just above the tap high.
  sweep INTO an FVG    a sweep (either kind) whose high is inside an unfilled bearish 1-hour or 4-hour gap.
Exit: 2R target, the stop, or 105 minutes after entry. R is after costs. A fair value gap is three bars where the
third bar's high is below the first bar's low (bearish), at least 0.1 A wide; it stays live for 48 bars or until filled.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ten_am_fade_backtest import load  # noqa: E402
from time_of_day_map import grid  # noqa: E402


def tstat(x):
    x = np.asarray(x, dtype=float)
    return x.mean() / (x.std(ddof=1) / len(x) ** 0.5) if len(x) > 5 and x.std() > 0 else 0.0


class Market:
    def __init__(self, folder):
        self.days, O, H, L, C = grid(load(folder))
        self.O, self.H, self.L, self.C = O.ravel(), H.ravel(), L.ravel(), C.ravel()
        self.D = len(self.days)
        self.absmin = np.repeat([d.toordinal() * 1440 for d in self.days], 1440) + np.tile(np.arange(1440), self.D)
        self.hours = self.build_hours(0)
        self.fvg1 = self.fvgs(self.hours, self.hours)
        self.fvg4 = self.fvgs(self.four_hour(), self.hours)
        self.session_levels()

    def build_hours(self, offset):
        out = []
        for d in range(self.D):
            for hr in range(24):
                g = d * 1440 + hr * 60 + offset
                if g + 60 > len(self.C):
                    continue
                c = self.C[g:g + 60]
                ok = ~np.isnan(c)
                if ok.sum() < 50:
                    continue
                o = self.O[g:g + 60]
                out.append(dict(g=g, d=d, hr=hr, o=o[~np.isnan(o)][0], h=np.nanmax(self.H[g:g + 60]), l=np.nanmin(self.L[g:g + 60]), c=c[ok][-1], t=self.absmin[g]))
        for k, r in enumerate(out):
            prev = out[k - 1] if k and out[k - 1]['t'] == r['t'] - 60 else None
            r['ph'], r['pl'] = (prev['h'], prev['l']) if prev else (None, None)
            rng = [x['h'] - x['l'] for x in out[max(0, k - 20):k]]
            r['A'] = float(np.mean(rng)) if len(rng) >= 10 else None
        return out

    def four_hour(self):
        out = []
        for r in self.hours:
            key = (r['t'] - 18 * 60) // 240
            if out and out[-1]['key'] == key:
                b = out[-1]
                b['h'], b['l'], b['c'], b['end'] = max(b['h'], r['h']), min(b['l'], r['l']), r['c'], r['t'] + 60
            else:
                out.append(dict(key=key, o=r['o'], h=r['h'], l=r['l'], c=r['c'], t=r['t'], end=r['t'] + 60))
        for k, b in enumerate(out):
            rng = [x['h'] - x['l'] for x in out[max(0, k - 20):k]]
            b['A'] = float(np.mean(rng)) if len(rng) >= 10 else None
        return out

    @staticmethod
    def fvgs(bars, hourly):
        """List of gaps: (live_from_absmin, dead_absmin, low_edge, high_edge, kind) with kind +1 bullish, -1 bearish.
        A gap is dead from the END of the first hourly bar that trades through its far edge. Using the end of that bar
        means a gap being filled during the current hour is still "live" at decision time (no look-ahead); the
        minute-level rules then see for themselves whether price has gone through it."""
        import bisect
        ht = [h['t'] for h in hourly]
        out = []
        for k in range(2, len(bars)):
            a, c = bars[k - 2], bars[k]
            A = c.get('A')
            if not A:
                continue
            live = bars[k].get('end', bars[k]['t'] + 60)
            if c['l'] - a['h'] >= 0.1 * A:
                lo, hi, kind = a['h'], c['l'], 1
            elif a['l'] - c['h'] >= 0.1 * A:
                lo, hi, kind = c['h'], a['l'], -1
            else:
                continue
            life = 48 * (bars[k]['t'] - bars[k - 1]['t'] if bars[k]['t'] - bars[k - 1]['t'] in (60, 240) else 60)
            dead = live + life
            j = bisect.bisect_left(ht, live)
            while j < len(hourly) and hourly[j]['t'] < live + life:
                if (hourly[j]['l'] <= lo) if kind == 1 else (hourly[j]['h'] >= hi):
                    dead = hourly[j]['t'] + 60
                    break
                j += 1
            out.append((live, dead, lo, hi, kind))
        return out

    def session_levels(self):
        """Per day: prior session (18:00 two days back to 17:00 yesterday) high/low, Asia and London highs/lows of the current session."""
        self.lv = {}
        for d in range(2, self.D):
            base = d * 1440
            def hl(a, b):
                if a < 0:
                    return None
                h, lo = self.H[a:b], self.L[a:b]
                return (np.nanmax(h), np.nanmin(lo)) if (~np.isnan(h)).sum() > 0.5 * (b - a) else None
            self.lv[d] = dict(prior=hl(base - 1440 - 360, base - 420), asia=hl(base - 360, base + 180), london=hl(base + 180, base + 480))

    def live_gap(self, gaps, t, price_hi, kind):
        """A live gap of `kind` that the price `price_hi` (the sweep/tap extreme, in mirrored terms the high) is inside."""
        for live, dead, lo, hi, k in gaps:
            if k == kind and live <= t < dead and lo <= price_hi <= hi:
                return (lo, hi)
        return None

    def walk(self, e, s, entry, stop, risk, cost):
        last = entry
        for j in range(e + 1, min(e + 106, len(self.C))):
            if np.isnan(self.C[j]):
                continue
            if (self.H[j] >= stop) if s == -1 else (self.L[j] <= stop):
                return -1.0 - cost * entry / risk
            if (self.L[j] <= entry - 2 * risk) if s == -1 else (self.H[j] >= entry + 2 * risk):
                return 2.0 - cost * entry / risk
            last = self.C[j]
        return (last - entry) * s / risk - cost * entry / risk

    def scan(self, offset, cost):
        hours = self.hours if offset == 0 else self.build_hours(offset)
        out = []
        for r in hours:
            if r['ph'] is None or not r['A']:
                continue
            g, A, d, hr = r['g'], r['A'], r['d'], r['hr']
            Hs, Ls, Cs = self.H[g:g + 30], self.L[g:g + 30], self.C[g:g + 30]
            if np.isnan(Cs[:15]).all():
                continue
            lv = self.lv.get(d, {})
            for sign in (1, -1):            # 1: action at highs -> short ; -1: at lows -> long
                X = Hs if sign == 1 else -Ls
                Cm = Cs if sign == 1 else -Cs
                s = -sign
                # candidate levels to sweep
                levels = [('sweep prior hour', (r['ph'] if sign == 1 else -r['pl']))]
                minute = hr * 60 + offset
                for name, key, ok in (('prior session', 'prior', True), ('Asia', 'asia', 180 <= minute < 1020), ('London', 'london', 480 <= minute < 1020)):
                    v = lv.get(key)
                    if v and ok:
                        level = v[0] if sign == 1 else -v[1]
                        a0 = d * 1440 + (180 if key == 'asia' else 480 if key == 'london' else -420)
                        since = (self.H[a0:g] if sign == 1 else -self.L[a0:g])
                        if len(since) == 0 or np.nanmax(since) <= level:     # still untaken at the start of the hour
                            levels.append(('sweep session level', level))
                done = set()
                for name, level in levels:
                    if name in done:
                        continue
                    first15 = X[:15]
                    if np.isnan(first15).all() or np.nanmax(first15) <= level + 0.02 * A:
                        continue
                    m_sweep = int(np.nanargmax(first15 > level + 0.02 * A))
                    entry_m = next((m for m in range(m_sweep, 30) if not np.isnan(Cm[m]) and Cm[m] < level), None)
                    if entry_m is None:
                        continue
                    ext = np.nanmax(X[:entry_m + 1])
                    entry = self.C[g + entry_m]
                    stop = (ext + 0.05 * A) * sign
                    risk = (stop - entry) * sign
                    if risk < 3 * cost * entry or risk > 1.5 * A:
                        continue
                    done.add(name)
                    t = r['t'] + entry_m
                    in1 = self.live_gap(self.fvg1, t, ext * sign if sign == 1 else -ext, -sign) is not None
                    in4 = self.live_gap(self.fvg4, t, ext * sign if sign == 1 else -ext, -sign) is not None
                    res = self.walk(g + entry_m, s, entry, stop, risk, cost)
                    out.append(dict(setup=name, d=d, hr=hr, s=s, r=res, fvg1=in1, fvg4=in4))
                # FVG tap: push into a live gap of the opposing kind, back out by minute 15
                c15 = self.C[g:g + 15]
                if np.isnan(c15).all():
                    continue
                c15v = c15[~np.isnan(c15)][-1]
                ext = np.nanmax(X[:15])
                price_ext = ext if sign == 1 else -ext
                for tf, gaps in (('1h', self.fvg1), ('4h', self.fvg4)):
                    z = self.live_gap(gaps, r['t'], price_ext, -sign)
                    if not z:
                        continue
                    near = z[0] if sign == 1 else z[1]            # the edge price enters through
                    opened_outside = (r['o'] < near) if sign == 1 else (r['o'] > near)
                    back_out = (c15v < near) if sign == 1 else (c15v > near)
                    if not (opened_outside and back_out):
                        continue
                    entry = c15v
                    stop = price_ext + sign * 0.05 * A
                    risk = (stop - entry) * sign
                    if risk < 3 * cost * entry or risk > 1.5 * A:
                        continue
                    out.append(dict(setup=f'FVG tap {tf}', d=d, hr=hr, s=s, r=self.walk(g + 14, s, entry, stop, risk, cost), fvg1=tf == '1h', fvg4=tf == '4h'))
        return out


def line(label, v, half):
    if len(v) < 40:
        return f'  {label:<44} n={len(v)}'
    r = np.array([x['r'] for x in v])
    a = [x['r'] for x in v if x['d'] < half]
    b = [x['r'] for x in v if x['d'] >= half]
    ma, mb = (np.mean(a) if a else float('nan')), (np.mean(b) if b else float('nan'))
    flag = '  <-- positive in both halves' if ma > 0 and mb > 0 else ''
    return f'  {label:<44} n={len(r):5d} win {(r > 0).mean() * 100:3.0f}% avg {r.mean():+.3f}R t {tstat(r):+.1f} | halves {ma:+.3f} / {mb:+.3f} | total {r.sum():+7.1f}R{flag}'


def main():
    name, folder, cost = sys.argv[1], sys.argv[2], float(sys.argv[3]) / 1e4
    mk = Market(folder)
    half = mk.D // 2
    at_open = mk.scan(0, cost)
    at_half = mk.scan(30, cost)
    print(f'================ {name}: {mk.D} days {mk.days[0]} to {mk.days[-1]}; cost {cost * 1e4:.1f} bp; live 1h gaps {len(mk.fvg1)}, 4h gaps {len(mk.fvg4)} ================')
    setups = ['sweep prior hour', 'sweep session level', 'FVG tap 1h', 'FVG tap 4h']
    print('\nAt the hour open, and the same setup at :30 (control):')
    for su in setups:
        print(line(su + ' | hour open', [x for x in at_open if x['setup'] == su], half))
        print(line(su + ' | at :30', [x for x in at_half if x['setup'] == su], half))
    print('\nSweeps at the hour open, split by whether the sweep ran INTO a higher-timeframe gap:')
    sw = [x for x in at_open if x['setup'].startswith('sweep')]
    for lab, f in (('into a 1h gap', lambda x: x['fvg1']), ('into a 4h gap', lambda x: x['fvg4']), ('into either', lambda x: x['fvg1'] or x['fvg4']), ('no gap there', lambda x: not (x['fvg1'] or x['fvg4']))):
        print(line('sweep (any level), ' + lab, [x for x in sw if f(x)], half))
    print('\nBy hour (New York), hour-open setups:')
    cells = []
    for su in setups + ['sweep into a gap']:
        src = [x for x in sw if x['fvg1'] or x['fvg4']] if su == 'sweep into a gap' else [x for x in at_open if x['setup'] == su]
        for hr in range(24):
            v = [x for x in src if x['hr'] == hr]
            a = [x['r'] for x in v if x['d'] < half]
            b = [x['r'] for x in v if x['d'] >= half]
            if len(a) >= 20 and len(b) >= 20:
                cells.append((su, hr, len(v), np.mean(a), np.mean(b), tstat(a), b))
    print(f'  cells with at least 20 trades in each half: {len(cells)}; positive in both halves: {sum(1 for c in cells if c[3] > 0 and c[4] > 0)}')
    for su, hr, n, ma, mb, ta, b in sorted(cells, key=lambda c: -min(c[3], c[4]))[:12]:
        print(f'    {su:<22} {hr:02d}:00  n={n:4d}  first half {ma:+.3f}R  second half {mb:+.3f}R')
    print('  the worst cells:')
    for su, hr, n, ma, mb, ta, b in sorted(cells, key=lambda c: max(c[3], c[4]))[:6]:
        print(f'    {su:<22} {hr:02d}:00  n={n:4d}  first half {ma:+.3f}R  second half {mb:+.3f}R')
    chosen = [c for c in cells if c[5] > 2]
    print(f'\nChosen on the first half alone (t > 2): {[(c[0], f"{c[1]:02d}:00") for c in chosen] or "none"}')
    allb = [x for c in chosen for x in c[6]]
    if allb:
        print(f'  scored on the second half: n={len(allb)}, win {np.mean(np.array(allb) > 0) * 100:.0f}%, avg {np.mean(allb):+.3f}R, t {tstat(allb):+.1f}, total {np.sum(allb):+.1f}R')
    # sessions rather than single hours
    print('\nBy session window, hour-open setups:')
    wins = (('Asia 18:00-02:59', lambda h: h >= 18 or h < 3), ('London 03:00-07:59', lambda h: 3 <= h < 8), ('New York AM 08:00-11:59', lambda h: 8 <= h < 12), ('New York PM 12:00-16:59', lambda h: 12 <= h < 17))
    for su in setups + ['sweep into a gap']:
        src = [x for x in sw if x['fvg1'] or x['fvg4']] if su == 'sweep into a gap' else [x for x in at_open if x['setup'] == su]
        for wl, f in wins:
            print(line(f'{su} | {wl}', [x for x in src if f(x['hr'])], half))


if __name__ == '__main__':
    main()
