#!/usr/bin/env python3
"""Check repository hashes, local links and measurements without accessing hardware."""
import hashlib
import importlib.util
import json
import math
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def equal(a, b, location='value'):
    if isinstance(b, dict):
        for key, value in b.items():
            if key not in a:
                raise ValueError(f'{location}: missing {key}')
            equal(a[key], value, location + '.' + key)
    elif isinstance(b, list):
        if len(a) != len(b):
            raise ValueError(f'{location}: length mismatch')
        for index, (x, y) in enumerate(zip(a, b)):
            equal(x, y, f'{location}[{index}]')
    elif isinstance(b, (int, float)) and not isinstance(b, bool):
        if not math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-9):
            raise ValueError(f'{location}: {a} != {b}')
    elif a != b:
        raise ValueError(f'{location}: mismatch')


def load(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        self.links.extend(value for key, value in attrs if key in ('href', 'src') and value)


def check_link(origin, target):
    target = target.strip('<>')
    if urlsplit(target).scheme or target.startswith(('#', '//')):
        return
    path = unquote(target.split('#', 1)[0].split('?', 1)[0])
    if not path:
        return
    resolved = (origin.parent / path).resolve()
    if not resolved.is_relative_to(ROOT) or not resolved.exists():
        raise ValueError(f'{origin.relative_to(ROOT)}: missing/escaped link {target}')


def main():
    manifest = {}
    for line in (ROOT / 'SHA256SUMS').read_text(encoding='utf-8').splitlines():
        digest, name = line.split('  ', 1)
        if name in manifest or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('invalid/duplicate manifest row')
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise ValueError(f'invalid manifest path {name}')
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'hash mismatch: {name}')
        manifest[name] = digest
    links = 0
    for name in manifest:
        path = ROOT / name
        if path.suffix == '.json':
            json.loads(path.read_text(encoding='utf-8'))
        if path.suffix == '.md':
            text = path.read_text(encoding='utf-8')
            for target in re.findall(r'!?\[[^\]]*\]\(([^\s)]+)\)', text):
                check_link(path, target)
                links += 1
        elif path.suffix == '.html':
            parser = Links()
            parser.feed(path.read_text(encoding='utf-8'))
            for target in parser.links:
                check_link(path, target)
                links += 1
    timestamps = ROOT / 'validation/2026-12-07/software-timestamps.jsonl'
    rows = [json.loads(line) for line in timestamps.read_text(encoding='utf-8').splitlines()]
    if any('hex' in row or row['kind'] == 'serial_read' for row in rows):
        raise ValueError('payload in timestamps-only derivative')
    software = module('analyze_software_sync').analyze(rows, 2, 60)
    original = load('validation/2026-12-07/summary.json')
    equal(software['cameras'], original['cameras'], 'software.cameras')
    for key, value in original['imu'].items():
        expected = {k: v for k, v in value.items() if k != 'note'}
        equal(software['imu'][key], expected, 'software.imu.' + key)
    equal(software['camera_nearest_delta_ms'], original['camera_nearest_delta_ms'], 'camera pairing')
    edges = module('analyze_edge_pairs').analyze(ROOT / 'validation/2026-12-07')
    original_edges = load('validation/2026-12-07/strb-analysis.json')['phase']['rising']
    equal(edges['STRB_D1_minus_D0'], {
        'n': original_edges['pairs'], 'median_us': original_edges['median_us'],
        'min_us': original_edges['min_us'], 'max_us': original_edges['max_us'],
        'p05_us': original_edges['p05_us'], 'p95_us': original_edges['p95_us']}, 'STRB')
    jy = load('validation/2026-12-07/JY931-summary.json')['cameras']
    for channel, data in jy.items():
        for packet_type, values in data['to_imu'].items():
            equal(edges['STRB_minus_UART_start'][channel][packet_type], values, 'JY931.' + channel)
    trigger = load('validation/2026-12-07/trigger-result.json')
    if trigger['stages'][1]['frames'] != [1053, 1053] or not trigger['failure']:
        raise ValueError('trigger failure provenance missing')
    if manifest['validation/2026-12-07/DSLogic-U2Basic-la-261207-183355.dsl'] != '77eda29b1c46649191abff0877cdbb88b3e8bd39d1dc2b201cd4a1f317848636':
        raise ValueError('raw waveform source mismatch')
    videos = load('validation/2026-12-03/video-recheck-timebase-20261208.json')['videos']
    for video in videos:
        equal(video['frames'], 899, video['file'])
        equal(video['pts_span_seconds'], 14.996, video['file'])
        if video['decode_returncode'] or video['decode_stderr'] or not video['pts_nondecreasing']:
            raise ValueError('video decode failed')
        equal(manifest['media/2026-12-03/' + video['file']], video['sha256'], 'video hash')
    print(f'PASS: {len(manifest)} hashes, {links} links, JSON parsing, software/edge statistics, video and trigger evidence')


if __name__ == '__main__':
    main()
