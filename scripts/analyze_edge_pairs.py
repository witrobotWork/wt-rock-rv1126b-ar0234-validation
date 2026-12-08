#!/usr/bin/env python3
"""Recompute STRB and STRB/UART statistics from archived CSVs; no hardware I/O."""
import argparse
import csv
import json
import statistics
from pathlib import Path


def quantile(values, q):
    values = sorted(values)
    p = (len(values) - 1) * q
    i = int(p)
    return values[i] + (values[min(i + 1, len(values) - 1)] - values[i]) * (p - i)


def stats(values):
    if not values:
        raise ValueError('No pairs in CSV')
    return {'n': len(values), 'median_us': statistics.median(values),
            'min_us': min(values), 'max_us': max(values),
            'p05_us': quantile(values, .05), 'p95_us': quantile(values, .95),
            'absolute_p95_us': quantile([abs(v) for v in values], .95)}


def analyze(directory):
    with (directory / 'strb-rising-pairs.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    values = [float(r['D1_minus_D0_us']) for r in rows]
    for row, value in zip(rows, values):
        actual = (float(row['D1_seconds']) - float(row['D0_seconds'])) * 1e6
        if abs(actual - value) > 1e-5:
            raise ValueError('STRB CSV time/delta mismatch')
    out = {'STRB_D1_minus_D0': stats(values), 'STRB_minus_UART_start': {},
           'physical_sampling_sync': False, 'future_matches_allowed': True}
    for channel in ('D0', 'D1'):
        with (directory / f'JY931-{channel}-pairs.csv').open(encoding='utf-8-sig', newline='') as f:
            pairs = list(csv.DictReader(f))
        groups = {}
        for row in pairs:
            value = float(row['STRB_minus_packet_start_us'])
            actual = (float(row['STRB_seconds']) - float(row['IMU_packet_start_seconds'])) * 1e6
            if abs(actual - value) > 1e-5:
                raise ValueError('UART CSV time/delta mismatch')
            groups.setdefault(row['imu_type'], []).append(value)
        out['STRB_minus_UART_start'][channel] = {k: stats(v) for k, v in sorted(groups.items())}
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('evidence_dir', type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    result = analyze(args.evidence_dir)
    with args.output.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
