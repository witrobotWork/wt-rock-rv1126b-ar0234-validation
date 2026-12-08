#!/usr/bin/env python3
"""Offline analysis of camera DQBUF and IMU read events; never opens hardware."""
import argparse
import bisect
import hashlib
import json
import statistics
from pathlib import Path


def quantile(values, q):
    values = sorted(values)
    if not values:
        raise ValueError('empty population')
    p = (len(values) - 1) * q
    i = int(p)
    return values[i] + (values[min(i + 1, len(values) - 1)] - values[i]) * (p - i)


def stats(values):
    if not values:
        return {'n': 0}
    return {'n': len(values), 'median_ms': statistics.median(values),
            'min_ms': min(values), 'max_ms': max(values),
            'abs_p95_ms': quantile([abs(v) for v in values], .95)}


def nearest(times, t):
    i = bisect.bisect_left(times, t)
    return min(times[max(0, i - 1):min(len(times), i + 1)], key=lambda x: abs(t - x))


def analyze(rows, warmup, seconds):
    meta = next(r for r in rows if r['kind'] == 'meta')
    start = meta['start_ns'] + round(warmup * 1e9)
    stop = start + round(seconds * 1e9)
    end = next(r for r in reversed(rows) if r['kind'] == 'end')
    if end.get('status') != 'ok' or end['end_ns'] < stop:
        raise ValueError('capture did not complete the requested window')
    imu = {k: sorted(r['t_ns'] for r in rows if r['kind'] == 'imu' and r['type'] == k)
           for k in (0x51, 0x52, 0x53, 0x54)}
    out = {'window_seconds': seconds, 'window_start_ns': start, 'window_end_ns': stop,
           'camera_event': meta['camera_event'], 'imu_event': meta['imu_event'],
           'delta_definition': 'camera DQBUF completion minus nearest same-type IMU read completion',
           'future_matches_allowed': True, 'physical_sampling_sync': False,
           'cameras': {}, 'imu': {}}
    frames_by_node = {}
    for node in meta['formats']:
        all_frames = sorted((r for r in rows if r['kind'] == 'frame' and r['node'] == node),
                            key=lambda r: r['t_ns'])
        frames_by_node[node] = all_frames
        frames = [r for r in all_frames if start <= r['t_ns'] < stop]
        out['cameras'][node] = {
            'count': len(frames), 'fps_count_per_60s': len(frames) / seconds,
            'sequence_missing': sum(max(0, b['sequence'] - a['sequence'] - 1)
                                    for a, b in zip(frames, frames[1:])),
            'error_flag_frames': sum(bool(r['flags'] & 64) for r in frames),
            'interval_ms': stats([(b['t_ns'] - a['t_ns']) / 1e6
                                  for a, b in zip(frames, frames[1:])]),
            'dqbuf_minus_kernel_ms': stats([(r['t_ns'] - r['kernel_ns']) / 1e6 for r in frames]),
            'to_imu': {hex(k): stats([(r['t_ns'] - nearest(ts, r['t_ns'])) / 1e6
                                      for r in frames if ts and ts[0] <= r['t_ns'] <= ts[-1]])
                       for k, ts in imu.items()}}
    for k, times in imu.items():
        window = [t for t in times if start <= t < stop]
        intervals = [(b - a) / 1e6 for a, b in zip(window, window[1:])]
        out['imu'][hex(k)] = {'count': len(window), 'hz_count_per_60s': len(window) / seconds,
                             'interval_ms': stats(intervals),
                             'gaps_over_7_5ms': sum(v > 7.5 for v in intervals)}
    if '/dev/video0' in frames_by_node and '/dev/video11' in frames_by_node:
        b = [r['t_ns'] for r in frames_by_node['/dev/video11']]
        a = [r['t_ns'] for r in frames_by_node['/dev/video0'] if start <= r['t_ns'] < stop]
        out['camera_nearest_delta_ms'] = stats([(t - nearest(b, t)) / 1e6 for t in a] if b else [])
    return out


def timestamp_rows(rows):
    fields = {
        'meta': ('kind', 'clock', 'duration_s', 'baud', 'serial', 'camera_event', 'imu_event',
                 'physical_sync', 'buffer_size', 'formats', 'start_ns'),
        'frame': ('kind', 'node', 't_ns', 'kernel_ns', 'sequence', 'flags', 'bytesused'),
        'imu': ('kind', 't_ns', 'type'),
        'end': ('kind', 'status', 'error', 'end_ns', 'serial_bytes', 'checksum_failures')}
    return [{k: r[k] for k in fields[r['kind']] if k in r}
            for r in rows if r['kind'] in fields]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--warmup-seconds', type=float, default=2)
    p.add_argument('--window-seconds', type=float, default=60)
    p.add_argument('--timestamps-only-output', type=Path)
    args = p.parse_args()
    if args.warmup_seconds < 0 or args.window_seconds <= 0:
        p.error('warmup must be non-negative and window must be positive')
    for dest in [args.output, args.timestamps_only_output]:
        if dest is not None and dest.exists():
            p.error(f'output already exists: {dest}')
    data = args.input.read_bytes()
    rows = [json.loads(s) for s in data.decode('utf-8-sig').splitlines() if s.strip()]
    result = analyze(rows, args.warmup_seconds, args.window_seconds)
    result['input_sha256'] = hashlib.sha256(data).hexdigest()
    if args.timestamps_only_output:
        with args.timestamps_only_output.open('x', encoding='utf-8', newline='\n') as f:
            for row in timestamp_rows(rows):
                f.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n')
    with args.output.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps({'output': str(args.output), 'cameras': {
        node: {'count': v['count'], 'fps': v['fps_count_per_60s']} for node, v in result['cameras'].items()}},
        ensure_ascii=False))


if __name__ == '__main__':
    main()
