#!/usr/bin/env python3
"""Verify archived MP4 frames, PTS and decoding using FFprobe and FFmpeg."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('media_dir', type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    results = []
    for name in ('AR0234-camera0-1080p60-15sec.mp4', 'AR0234-camera1-1080p60-15sec.mp4'):
        path = args.media_dir / name
        probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                '-show_frames', '-show_entries',
                                'frame=best_effort_timestamp_time,width,height:stream=time_base,r_frame_rate,avg_frame_rate:format=duration',
                                '-of', 'json', str(path)], capture_output=True, check=True)
        data = json.loads(probe.stdout)
        frames = data['frames']
        pts = [float(f['best_effort_timestamp_time']) for f in frames]
        decode = subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-xerror',
                                 '-i', str(path), '-map', '0:v:0', '-fps_mode', 'passthrough',
                                 '-enc_time_base', 'demux', '-f', 'null', '-'], capture_output=True)
        span = pts[-1] - pts[0]
        results.append({'file': name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                        'frames': len(frames), 'sizes': sorted({(f['width'], f['height']) for f in frames}),
                        'pts_span_seconds': span,
                        'fps_first_to_last': (len(pts) - 1) / span,
                        'pts_nondecreasing': all(b >= a for a, b in zip(pts, pts[1:])),
                        'pts_equal_pairs': sum(b == a for a, b in zip(pts, pts[1:])),
                        'container_duration_s': float(data['format']['duration']),
                        'decode_returncode': decode.returncode,
                        'decode_stderr': decode.stderr.decode('utf-8', 'replace')})
    with args.output.open('x', encoding='utf-8', newline='\n') as f:
        json.dump({'review_date': '2026-12-08', 'videos': results}, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(r['decode_returncode'] == 0 and not r['decode_stderr'] for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
