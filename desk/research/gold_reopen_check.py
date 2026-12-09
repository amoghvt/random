"""Is gold's drift around the 17:00 close and 18:00 reopen real, or an artifact of bid-only quotes?

Usage: python3 -I gold_reopen_check.py <dir of XAUUSD hourly BID .bi5> <dir of XAUUSD hourly ASK .bi5 for some months>

Spreads widen into the close and narrow after the reopen, which moves the BID without the market moving.
For every New York hour this prints the average hourly drift on the bid, on the ask and on the MID (the real move),
and the average spread at the hour's open and close.
"""
import datetime
import os
import sys
import zoneinfo

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fx_patterns import read  # noqa: E402

ET, UTC = zoneinfo.ZoneInfo('America/New_York'), datetime.timezone.utc


def loadm(folder, fn):
    y, m = int(fn[7:11]), int(fn[12:14])
    return read(os.path.join(folder, fn), datetime.datetime(y, m, 1, tzinfo=UTC).timestamp(), 1000)


def main():
    bid_dir, ask_dir = sys.argv[1], sys.argv[2]
    rows, months = {}, []
    for fn in sorted(os.listdir(ask_dir)):
        ask = loadm(ask_dir, fn)
        if not ask:
            continue
        months.append(fn[7:14])
        bid = {b[0]: b for b in loadm(bid_dir, fn)}
        for t, o, h, lo, c in ask:
            if t not in bid:
                continue
            b = bid[t]
            mo, mc = (o + b[1]) / 2, (c + b[4]) / 2
            rows.setdefault(datetime.datetime.fromtimestamp(t, ET).hour, []).append(
                ((b[4] / b[1] - 1) * 1e4, (c / o - 1) * 1e4, (mc / mo - 1) * 1e4, (o - b[1]) / mo * 1e4, (c - b[4]) / mc * 1e4))
    print('months with both sides:', ', '.join(months))
    print('hour     n | bid drift | ask drift | MID drift  (t)  | spread at the hour open -> close, bp')
    for hr in sorted(rows):
        a = np.array(rows[hr])
        if len(a) < 20:
            continue
        t = a[:, 2].mean() / (a[:, 2].std(ddof=1) / len(a) ** 0.5)
        print(f'{hr:02d}:00 {len(a):5d} | {a[:, 0].mean():+9.2f} | {a[:, 1].mean():+9.2f} | {a[:, 2].mean():+9.2f} ({t:+.1f}) | {a[:, 3].mean():6.2f} -> {a[:, 4].mean():6.2f}')


if __name__ == '__main__':
    main()
