"""Two-account hedge ("straddle") on prop accounts: long on one account, short on another, same instrument, same time.

Usage: python3 -I hedge_straddle.py <dir of Nasdaq 1-minute .bi5> [<dir of gold 1-minute .bi5>]

Each account is used at full leverage (50x): the account is lost when its position is down by the drawdown room,
which is room / (balance x 50) = 0.08% of price on both the 10k/$400 and the 50k/$2,000 account.
One leg must lose first. What happens to the other leg decides the result. Rules tested for the surviving leg:
  hold        keep it to the 15:59 close (it can still be lost if price comes all the way back).
  breakeven   once the first leg is gone, exit the survivor if it falls back to its entry.
  target k    take profit when the survivor is up k times the room (2, 3, 5, 10); otherwise breakeven rule, else the close.
  trail       after the first leg is gone, exit the survivor after two 5-minute closes beyond the 5-minute EMA 20.
Money: a lost account costs its fee. Profit on an account is paid at the profit split. An account that ends the day
alive but down is charged that share of its fee (it has that much less room left).
Cost: 0.008% of notional per round trip per leg (about 2 Nasdaq points). Entry at a fixed minute every session.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot_strategies_intraday as B  # noqa: E402

N = B.N
FLOOR = 0.0008      # 0.08% of price: the drawdown room at 50x
COST = 0.00008      # round trip, per leg, as a fraction of price


def ema(x, n):
    out = np.empty(len(x))
    k, e = 2 / (n + 1), x[0]
    for i, v in enumerate(x):
        e = v * k + e * (1 - k)
        out[i] = e
    return out


def one_day(O, H, L, C, e5, d, m0, rule, k):
    """Returns the two legs' results as fractions of the room: -1.0 = account lost, else profit/room (can be negative)."""
    entry = O[d, m0]
    up_die = entry * (1 + FLOOR)     # the short dies here
    dn_die = entry * (1 - FLOOR)     # the long dies here
    dead = None
    for m in range(m0, N):
        hit_up, hit_dn = H[d, m] >= up_die, L[d, m] <= dn_die
        if hit_up and hit_dn:
            return [-1.0, -1.0]      # both inside one minute: assume the worst
        if hit_up or hit_dn:
            dead = (-1 if hit_up else 1, m)   # side of the dead leg
            break
    if dead is None:
        r = (C[d, N - 1] / entry - 1)
        return [(r - COST) / FLOOR, (-r - COST) / FLOOR]
    s = -dead[0]                      # the survivor's side
    m1 = dead[1]
    die2 = entry * (1 - s * FLOOR)
    # The minute that killed the first leg: its order of events is unknown. If it closed back on the wrong side of the
    # entry, the breakeven exit is assumed to have been hit inside that minute.
    if rule != 'hold' and (C[d, m1] - entry) * s <= 0:
        return [-1.0, -COST / FLOOR]
    for m in range(m1 + 1, N):
        hi, lo, cl = H[d, m], L[d, m], C[d, m]
        adverse = lo if s == 1 else hi
        favour = hi if s == 1 else lo
        if rule == 'hold':
            if (adverse <= die2) if s == 1 else (adverse >= die2):
                return [-1.0, -1.0]
            continue
        if (adverse <= entry) if s == 1 else (adverse >= entry):      # back to entry: out flat, costs only
            return [-1.0, -COST / FLOOR]
        if rule == 'target' and (favour - entry) * s / entry >= k * FLOOR:
            return [-1.0, k - COST / FLOOR]
        if rule == 'trail' and m % 5 == 4:
            b = m // 5
            c5, c5p = C[d, m], C[d, m - 5]
            if ((c5 < e5[d, b]) and (c5p < e5[d, b - 1])) if s == 1 else ((c5 > e5[d, b]) and (c5p > e5[d, b - 1])):
                return [-1.0, ((c5 / entry - 1) * s - COST) / FLOOR]
    return [-1.0, ((C[d, N - 1] / entry - 1) * s - COST) / FLOOR]


def money(legs, room, fee, split):
    total = 0.0
    for x in legs:
        if x <= -1.0:
            total -= fee
        elif x > 0:
            total += split * x * room
        else:
            total += x * fee          # alive but down: that share of the fee is used up
    return total


def study(name, folder):
    names, O, H, L, C, V = B.load_sessions(folder)
    D = len(O)
    e5 = ema(C[:, 4::5].ravel(), 20).reshape(D, 78)
    years = sorted({n[:4] for n in names})
    print(f'\n================ {name}: {D} sessions, {names[0]} to {names[-1]} ================')
    rules = [('hold', None), ('breakeven', None), ('target', 2), ('target', 3), ('target', 5), ('target', 10), ('trail', None)]
    for m0, lab in ((0, '09:30'), (30, '10:00'), (270, '14:00')):
        print(f'\n  Entry at {lab} New York, every session. Per straddle, in dollars:')
        print(f'  {"survivor rule":<14} | {"both lost":>9} {"survivor +":>10} {"avg win x room":>14} | {"10k: 80% split":>14} {"95% split":>10} | {"50k: 80% split":>14} {"95% split":>10} | by year, 50k at 95% split')
        for rule, k in rules:
            res = [one_day(O, H, L, C, e5, d, m0, rule, k) for d in range(1, D)]
            both = np.mean([a <= -1 and b <= -1 for a, b in res]) * 100
            surv = [max(a, b) for a, b in res]
            pos = np.mean([x > 0 for x in surv]) * 100
            avgwin = np.mean([x for x in surv if x > 0]) if any(x > 0 for x in surv) else 0
            cols = []
            for room, fee in ((400, 400), (2000, 1900)):
                for split in (0.8, 0.95):
                    cols.append(np.mean([money(r, room, fee, split) for r in res]))
            by = {y: [] for y in years}
            for d, r in zip(range(1, D), res):
                by[names[d][:4]].append(money(r, 2000, 1900, 0.95))
            label = rule if k is None else f'target {k}x'
            print(f'  {label:<14} | {both:8.0f}% {pos:9.0f}% {avgwin:14.2f} | {cols[0]:14,.0f} {cols[1]:10,.0f} | {cols[2]:14,.0f} {cols[3]:10,.0f} | '
                  + ' '.join(f'{y} {np.mean(v):+,.0f}' for y, v in by.items() if v))
    # the biggest sessions: where a straddle's money comes from
    res = [one_day(O, H, L, C, e5, d, 0, 'trail', None) for d in range(1, D)]
    pay = np.array([money(r, 2000, 1900, 0.95) for r in res])
    order = np.argsort(-pay)
    print(f'\n  09:30 trail rule on 50k at 95%: total ${pay.sum():,.0f} over {len(pay)} sessions; the 10 best sessions made ${pay[order[:10]].sum():,.0f}; '
          f'sessions that lost money {np.mean(pay < 0) * 100:.0f}%; median session ${np.median(pay):,.0f}')


def stress(name, folder):
    """The open straddle under harder assumptions."""
    global COST
    names, O, H, L, C, V = B.load_sessions(folder)
    D = len(O)
    e5 = ema(C[:, 4::5].ravel(), 20).reshape(D, 78)
    years = sorted({n[:4] for n in names})
    base = COST
    print(f'\n================ {name}: stress test of the morning straddle ================')
    print(f'  {"entry":<6} {"rule":<10} {"cost":>5} | {"10k 80%":>8} {"10k 90%":>8} | {"50k 80%":>8} {"50k 90%":>8} | 50k at 80% by year | share of 50k/80% total from the 10 best days | without them, per session')
    for m0, lab in ((0, '09:30'), (1, '09:31'), (5, '09:35'), (15, '09:45')):
        for rule in ('breakeven', 'trail', 'hold'):
            for mult in (1, 2):
                COST = base * mult
                res = [one_day(O, H, L, C, e5, d, m0, rule, None) for d in range(1, D)]
                cols = [np.mean([money(r, room, fee, sp) for r in res]) for room, fee in ((400, 400), (2000, 1900)) for sp in (0.8, 0.9)]
                pay = np.array([money(r, 2000, 1900, 0.8) for r in res])
                top = np.sort(pay)[::-1][:10].sum()
                by = {y: [] for y in years}
                for d, v in zip(range(1, D), pay):
                    by[names[d][:4]].append(v)
                print(f'  {lab:<6} {rule:<10} {mult:>4}x | {cols[0]:8,.0f} {cols[1]:8,.0f} | {cols[2]:8,.0f} {cols[3]:8,.0f} | '
                      + ' '.join(f'{y} {np.mean(v):+,.0f}' for y, v in by.items() if v) + f' | {top / pay.sum() * 100 if pay.sum() > 0 else float("nan"):.0f}% | {(pay.sum() - top) / (len(pay) - 10):+,.0f}')
    COST = base


def main():
    if len(sys.argv) > 2 and sys.argv[2] == 'stress':
        stress('NASDAQ', sys.argv[1])
        return
    study('NASDAQ', sys.argv[1])
    if len(sys.argv) > 2:
        study('GOLD', sys.argv[2])


if __name__ == '__main__':
    main()
