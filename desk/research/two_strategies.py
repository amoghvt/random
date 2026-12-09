"""Candidate strategies with rules fixed in advance from published work, scored year by year.

Usage: python3 -I two_strategies.py <dir with Yahoo daily chart json> <dir of Nasdaq 1-minute .bi5>

None of the rules below was tuned on this data. Each comes from published work, and the years after publication are a
genuine out-of-sample test:
  1. WEAK-CLOSE REVERSION (daily). Internal bar strength IBS = (close - low) / (high - low). Buy the close when IBS < 0.2,
     sell the first close with IBS > 0.8. Published in the early 2010s; everything from 2016 on is out of sample.
     Tested on QQQ, on TQQQ (3x Nasdaq ETF, same signals, its own prices) and on four index futures.
  2. OVERNIGHT HOLD (daily). Buy the close, sell the next open. Documented since the 2000s.
     Also the conditional version: only after a weak close (IBS < 0.5).
  3. INTRADAY NOISE-BAND MOMENTUM (Zarattini, Aziz, Barbon, published 2024 on data to early 2024). Position sized as in
     the paper: leverage = min(4, 2% / 14-day daily volatility). Months after 2024-03 are out of sample.
Costs: 2 basis points per side on ETFs and futures daily strategies, 1 basis point per day for the overnight hold on
futures, 2 index points per round trip intraday. No interest earned on idle cash, no financing cost on leverage.
"""
import datetime
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def load(folder, sym):
    d = json.load(open(os.path.join(folder, sym + '.json')))['chart']['result'][0]
    q = d['indicators']['quote'][0]
    rows = [(t, o, h, lo, c) for t, o, h, lo, c in zip(d['timestamp'], q['open'], q['high'], q['low'], q['close']) if None not in (o, h, lo, c) and c > 0 and h > lo]
    a = np.array(rows, dtype=float)
    dates = [datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date() for t in a[:, 0]]
    return dates, a[:, 1], a[:, 2], a[:, 3], a[:, 4]


def ibs_position(h, lo, c, enter=0.2, leave=0.8, trend=None):
    ibs = (c - lo) / (h - lo)
    pos = np.zeros(len(c))
    p = 0
    for i in range(len(c)):
        if p and ibs[i] > leave:
            p = 0
        elif not p and ibs[i] < enter and (trend is None or trend[i]):
            p = 1
        pos[i] = p
    return pos, ibs


def yearly(dates, net, start_year):
    out = {}
    for d, r in zip(dates, net):
        if d.year >= start_year:
            out[d.year] = out.get(d.year, 1.0) * (1 + r)
    return {y: v - 1 for y, v in out.items()}


def summary(dates, net, start_year):
    m = np.array([d.year >= start_year for d in dates])
    r = net[m]
    if len(r) < 200:
        return None
    eq = np.cumprod(1 + r)
    yrs = len(r) / 252
    return dict(cagr=eq[-1] ** (1 / yrs) - 1, dd=(eq / np.maximum.accumulate(eq) - 1).min(), sharpe=r.mean() / r.std() * math.sqrt(252), inmkt=(r != 0).mean())


def show(label, dates, net, start_year, years):
    y = yearly(dates, net, start_year)
    s = summary(dates, net, start_year)
    if not s:
        print(f'  {label:<44} not enough data')
        return
    pos = sum(v > 0 for v in y.values())
    print(f'  {label:<44} {s["cagr"] * 100:6.1f}% {s["dd"] * 100:6.0f}% {s["sharpe"]:5.2f} {pos:>2}/{len(y):<2} | ' + ' '.join(f'{y.get(k, float("nan")) * 100:+6.0f}' for k in years))


def main():
    folder = sys.argv[1]
    years = list(range(2016, 2027))
    head = f'  {"":<44} {"CAGR":>7} {"maxDD":>7} {"Shrp":>5} {"+yrs":>5} | ' + ' '.join(f'{y:>6}' for y in years)

    # ───────── 1. weak-close reversion ─────────
    print('1. WEAK-CLOSE REVERSION (buy the close when IBS < 0.2, sell the first close with IBS > 0.8), 2016-2026, % per year')
    print(head)
    dq, oq, hq, lq, cq = load(folder, 'QQQ')
    posq, ibsq = ibs_position(hq, lq, cq)
    sig = dict(zip(dq, posq))
    for sym, lev_label in (('QQQ', 'QQQ'), ('TQQQ', 'TQQQ (3x), signals from QQQ'), ('NQ=F', 'Nasdaq futures, own signals'), ('ES=F', 'S&P 500 futures, own signals'),
                           ('YM=F', 'Dow futures, own signals'), ('RTY=F', 'Russell futures, own signals'), ('SPY', 'SPY, own signals')):
        d, o, h, lo, c = load(folder, sym)
        if sym == 'TQQQ':
            pos = np.array([sig.get(x, 0.0) for x in d])
        else:
            pos, _ = ibs_position(h, lo, c)
        r = np.r_[0.0, c[1:] / c[:-1] - 1]
        held = np.r_[0.0, pos[:-1]]
        turn = np.abs(np.diff(np.r_[0.0, pos]))
        net = held * r - np.r_[0.0, turn[:-1]] * 0.0002
        show(lev_label, d, net, 2016, years)
        if sym in ('QQQ', 'TQQQ'):
            show(f'   buy and hold {sym}', d, r, 2016, years)
    # variants fixed in advance
    sma200 = np.array([cq[max(0, i - 199):i + 1].mean() for i in range(len(cq))])
    for lab, pos in (('QQQ, only above the 200-day average', ibs_position(hq, lq, cq, trend=cq > sma200)[0]),
                     ('QQQ, only below the 200-day average', ibs_position(hq, lq, cq, trend=cq <= sma200)[0]),
                     ('QQQ, stricter entry IBS < 0.1', ibs_position(hq, lq, cq, enter=0.1)[0]),
                     ('QQQ, looser entry IBS < 0.3', ibs_position(hq, lq, cq, enter=0.3)[0])):
        r = np.r_[0.0, cq[1:] / cq[:-1] - 1]
        net = np.r_[0.0, pos[:-1]] * r - np.r_[0.0, np.abs(np.diff(np.r_[0.0, pos]))[:-1]] * 0.0002
        show(lab, dq, net, 2016, years)
    # trade statistics on QQQ since 2016
    trades, entry = [], None
    for i in range(1, len(cq)):
        if posq[i] and not posq[i - 1]:
            entry = i
        if entry is not None and not posq[i] and posq[i - 1]:
            if dq[entry].year >= 2016:
                trades.append((cq[i] / cq[entry] - 1 - 0.0004, i - entry))
            entry = None
    t = np.array([x[0] for x in trades])
    print(f'  QQQ trades since 2016: {len(t)} ({len(t) / 10.9:.0f} a year), win {(t > 0).mean() * 100:.0f}%, average {t.mean() * 100:+.2f}%, average win {t[t > 0].mean() * 100:+.2f}%, average loss {t[t <= 0].mean() * 100:.2f}%, '
          f'worst {t.min() * 100:.1f}%, average hold {np.mean([x[1] for x in trades]):.1f} days, time in market {posq[[x.year >= 2016 for x in dq]].mean() * 100:.0f}%')
    full = np.r_[0.0, posq[:-1]] * np.r_[0.0, cq[1:] / cq[:-1] - 1] - np.r_[0.0, np.abs(np.diff(np.r_[0.0, posq]))[:-1]] * 0.0002
    for a, b in ((1999, 2007), (2008, 2015), (2016, 2026)):
        m = np.array([a <= x.year <= b for x in dq])
        eq = np.cumprod(1 + full[m])
        print(f'    QQQ {a}-{b}: {(eq[-1] ** (252 / m.sum()) - 1) * 100:+.1f}% a year, max drawdown {(eq / np.maximum.accumulate(eq) - 1).min() * 100:.0f}%')

    # ───────── 2. overnight hold ─────────
    print('\n2. OVERNIGHT HOLD on QQQ prices (buy the close, sell the next open), 1 bp a day cost, % per year')
    print(head)
    on = np.r_[0.0, oq[1:] / cq[:-1] - 1]
    day = cq / oq - 1
    show('every night', dq, on - 0.0001, 2016, years)
    weak = np.r_[0.0, (ibsq[:-1] < 0.5).astype(float)]
    show('only after a weak close (IBS < 0.5)', dq, weak * (on - 0.0001), 2016, years)
    show('only after a strong close (IBS >= 0.5)', dq, (1 - weak) * (on - 0.0001), 2016, years)
    show('   for comparison: the day session only', dq, day, 2016, years)

    # ───────── 3. intraday noise-band momentum with the paper's sizing ─────────
    if len(sys.argv) > 2:
        import bot_strategies_intraday as B
        names, O, H, L, C, V = B.load_sessions(sys.argv[2])
        res = dict(B.noise_bands(O, H, L, C, V))
        close = C[:, -1]
        dret = np.r_[0.0, close[1:] / close[:-1] - 1]
        dts = [datetime.date.fromisoformat(n) for n in names]
        net1, netv = np.zeros(len(names)), np.zeros(len(names))
        for d in range(20, len(names)):
            pts = res.get(d, 0.0)
            vol = dret[d - 14:d].std()
            lev = min(4.0, 0.02 / vol) if vol > 0 else 1.0
            net1[d] = pts / O[d, 0]
            netv[d] = lev * pts / O[d, 0]
        yrs = sorted({x.year for x in dts})
        print('\n3. INTRADAY NOISE-BAND MOMENTUM on the Nasdaq cash session, % per year (2 points cost per trade)')
        print(f'  {"":<44} {"CAGR":>7} {"maxDD":>7} {"Shrp":>5} {"+yrs":>5} | ' + ' '.join(f'{y:>6}' for y in yrs))
        show('1x notional', dts, net1, yrs[0], yrs)
        show('paper sizing: min(4, 2% / daily vol)', dts, netv, yrs[0], yrs)
        oos = np.array([x >= datetime.date(2024, 3, 1) for x in dts])
        for lab, v in (('1x', net1), ('paper sizing', netv)):
            r = v[oos]
            eq = np.cumprod(1 + r)
            print(f'  after publication (2024-03 on), {lab}: {(eq[-1] ** (252 / len(r)) - 1) * 100:+.1f}% a year, max drawdown {(eq / np.maximum.accumulate(eq) - 1).min() * 100:.0f}%, '
                  f'Sharpe {r.mean() / r.std() * math.sqrt(252):.2f}, positive months {np.mean([m > 0 for m in monthly(dts, v, oos)]) * 100:.0f}%')
        hold = np.cumprod(1 + dret[20:])
        print(f'  for comparison, holding the index over the same sessions: {(hold[-1] ** (252 / len(hold)) - 1) * 100:+.1f}% a year, max drawdown {(hold / np.maximum.accumulate(hold) - 1).min() * 100:.0f}%')


def monthly(dts, v, mask):
    out = {}
    for d, r, m in zip(dts, v, mask):
        if m:
            k = (d.year, d.month)
            out[k] = out.get(k, 1.0) * (1 + r)
    return [x - 1 for x in out.values()]


if __name__ == '__main__':
    main()
