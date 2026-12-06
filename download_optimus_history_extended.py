#!/usr/bin/env python3
"""Download public Bybit OHLCV data for Optimus. No credentials or orders."""
import argparse
import csv
import json
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SYMBOLS = (
    'BTCUSDT TSLAUSDT TSMUSDT INTCUSDT HOODUSDT METAUSDT GOOGLUSDT '
    'AMZNUSDT SNDKUSDT AAPLUSDT PLTRUSDT MSTRUSDT COINUSDT NVDAUSDT '
    'CSCOUSDT ORCLUSDT EWYUSDT BABAUSDT SPYUSDT SOXLUSDT SPCXUSDT '
    'NOKIAUSDT HYUNDAIUSDT XAUUSDT CLUSDT NFLXUSDT ANTUSDT'
).split()
INTERVALS = {'15': 900000, '60': 3600000, '240': 14400000, 'D': 86400000}
URL = 'https://api.bybit.com/v5/market/kline'
FIELDS = ['symbol', 'interval', 'open_time_utc', 'close_time_utc',
          'open_time_ms', 'open', 'high', 'low', 'close', 'volume', 'turnover']


def utc_text(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def request_page(symbol, interval, start, end):
    query = urlencode(dict(category='linear', symbol=symbol, interval=interval,
                           start=start, end=end, limit=1000))
    for attempt in range(5):
        try:
            req = Request(f'{URL}?{query}', headers={'User-Agent': 'OptimusHistory/1.0'})
            with urlopen(req, timeout=30) as response:
                data = json.load(response)
            if data.get('retCode') != 0:
                message = f"Bybit {data.get('retCode')}: {data.get('retMsg')}"
                if data.get('retCode') in (10001, 10029):
                    raise ValueError(message)
                raise RuntimeError(message)
            time.sleep(0.25)
            return data['result']['list']
        except ValueError:
            raise
        except (OSError, RuntimeError, KeyError) as exc:
            if attempt == 4:
                raise RuntimeError(str(exc)) from exc
            time.sleep(2 ** attempt)


def download(symbol, interval, start, end):
    step = INTERVALS[interval]
    # Align to UTC candle boundaries and exclude incomplete candles.
    first = ((start + step - 1) // step) * step
    stop = (end // step) * step
    rows, errors = {}, []
    # Fixed time windows: empty windows do not stop the download.
    for left in range(first, stop, 1000 * step):
        right = min(left + 1000 * step, stop)
        try:
            page = request_page(symbol, interval, left, right - 1)
            for candle in page:
                ts = int(candle[0])
                if left <= ts < right and ts + step <= stop:
                    rows[ts] = candle[1:7]
        except ValueError as exc:
            errors.append(f'{utc_text(left)}: {exc}')
            break
        except RuntimeError as exc:
            errors.append(f'{utc_text(left)} to {utc_text(right)}: {exc}')
    return rows, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=1095)
    parser.add_argument('--start', help='UTC start date YYYY-MM-DD, overrides --days')
    parser.add_argument('--end', help='UTC end date YYYY-MM-DD (exclusive); default now')
    parser.add_argument('--output', type=Path, default=Path('optimus_history_extended'))
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    parse = lambda value: datetime.strptime(value, '%Y-%m-%d').replace(tzinfo=timezone.utc)
    end_dt = min(parse(args.end), now) if args.end else now
    start_dt = parse(args.start) if args.start else end_dt - timedelta(days=args.days)
    if start_dt >= end_dt:
        parser.error('Start must precede end')
    start, end = int(start_dt.timestamp() * 1000), int(end_dt.timestamp() * 1000)
    args.output.mkdir(parents=True, exist_ok=True)
    coverage = []
    files = []
    for interval, step in INTERVALS.items():
        path = args.output / f'ohlcv_{interval}.csv'
        files.append(path)
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            for symbol in SYMBOLS:
                rows, errors = download(symbol, interval, start, end)
                stamps = sorted(rows)
                for ts in stamps:
                    writer.writerow([symbol, interval, utc_text(ts), utc_text(ts + step), ts, *rows[ts]])
                missing_inside = sum(max(0, (b-a)//step-1) for a,b in zip(stamps, stamps[1:]))
                coverage.append(dict(symbol=symbol, interval=interval, candles=len(stamps),
                                     first_utc=utc_text(stamps[0]) if stamps else None,
                                     last_utc=utc_text(stamps[-1]) if stamps else None,
                                     missing_intervals_inside=missing_inside, errors=errors))
                print(f'{symbol:14} {interval:>3}  {len(stamps):>6} candles  {len(errors)} errors', flush=True)
    manifest = args.output / 'coverage.json'
    manifest.write_text(json.dumps(dict(source=URL, category='linear', timezone='UTC',
        requested_start_utc=utc_text(start), requested_end_utc=utc_text(end),
        note='Gaps may reflect market sessions, listing dates or missing data; never filled.',
        coverage=coverage), indent=2), encoding='utf-8')
    files.append(manifest)
    archive = args.output / 'optimus_history.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(path, arcname=path.name)
    print(f'Archive: {archive.resolve()}')
    if any(item['errors'] or not item['candles'] for item in coverage):
        print('WARNING: some requests failed or returned no data; check coverage.json.')


if __name__ == '__main__':
    main()
