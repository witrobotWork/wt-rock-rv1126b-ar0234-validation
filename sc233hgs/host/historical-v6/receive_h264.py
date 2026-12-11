"""Bounded WTH1 receiver; no ADB calls or device control.
Counts actual source IDs, decoded frames, and unique render submissions separately.
Use --file for offline validation; offline results never qualify as live capture.
"""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import queue
import socket
import struct
import threading
import time

HEADER = struct.Struct('<4sIIIIIQ')


def read_exact(stream, size, allow_eof=False):
    chunks = bytearray()
    while len(chunks) < size:
        part = stream.read(size - len(chunks))
        if not part:
            if allow_eof and not chunks:
                return None
            raise ValueError('Truncated WTH1 packet')
        chunks.extend(part)
    return bytes(chunks)


def packet_reader(stream):
    while True:
        header = read_exact(stream, HEADER.size, allow_eof=True)
        if header is None:
            return
        magic, width, height, length, seq, flags, capture_us = HEADER.unpack(header)
        if magic != b'WTH1' or (width, height) != (1920, 1080) or not 0 < length <= 16 * 1024 * 1024:
            raise ValueError('Unexpected protocol/resolution/packet length; no guessed decoding')
        yield seq, flags, capture_us, read_exact(stream, length)


def run(args):
    import av
    import cv2
    report_path = Path(args.report)
    if report_path.exists() or report_path.with_suffix('.first-frame.png').exists():
        raise FileExistsError('Report/image already exists; refusing overwrite')
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if args.show and args.file:
        raise ValueError('Offline input cannot be shown as a live preview')
    frames = queue.Queue(maxsize=2)
    done = threading.Event()
    request_stop = threading.Event()
    decoder = av.CodecContext.create('h264', 'r')
    decoder.thread_count = 2
    state = dict(mode='offline-framed-file' if args.file else 'live-tcp-receiver', protocol='WTH1',
                 packets=0, decoded_frames=0, rendered_unique_frames=0, display_queue_drops=0,
                 source_sequence_gaps=0, source_duplicate_ids=0, source_backward_ids=0,
                 source_buffer_error_frames=0, timestamp_nonincreasing=0, encoded_bytes=0,
                 resolution=[1920, 1080], error=None, first_capture_us=None, last_capture_us=None,
                 first_packet_host_ns=None, last_packet_host_ns=None, first_decode_host_ns=None,
                 last_decode_host_ns=None, decode_ms_sum=0.0, decode_ms_max=0.0)
    source = None
    sock = None
    previous = None
    previous_timestamp = None
    rendered = set()
    decode_pts_seen = set()
    capture_timestamps = set()
    decode_delays = []
    latest_source = {}
    interval_counts = Counter()
    first_image = True
    start_ns = time.monotonic_ns()

    def accept_frame(frame):
        nonlocal first_image
        ns = time.monotonic_ns()
        if (frame.width, frame.height) != (1920, 1080):
            raise ValueError('Decoder output is not 1920x1080')
        if frame.pts is None or frame.pts not in capture_timestamps:
            raise ValueError('Decoded frame does not map to a received capture timestamp')
        if frame.pts in decode_pts_seen:
            raise ValueError('Duplicate decoded capture timestamp')
        decode_pts_seen.add(frame.pts)
        state['decoded_frames'] += 1
        if state['first_decode_host_ns'] is None:
            state['first_decode_host_ns'] = ns
        state['last_decode_host_ns'] = ns
        interval_counts[int((ns - start_ns) / 1e9)] += 1
        if frame.pts in latest_source:
            decode_delays.append((ns - latest_source.pop(frame.pts)) / 1e6)
        if first_image:
            image = frame.to_ndarray(format='bgr24')
            if not cv2.imwrite(str(report_path.with_suffix('.first-frame.png')), image):
                raise RuntimeError('Cannot save first decoded frame')
            state['first_frame_sha256_bgr24'] = hashlib.sha256(image.tobytes()).hexdigest()
            state['first_frame_center_mean_bgr'] = image[270:810, 480:1440].mean(axis=(0, 1)).tolist()
            first_image = False
        if args.show:
            while True:
                try:
                    frames.put_nowait((frame.pts, frame))
                    break
                except queue.Full:
                    frames.get_nowait()
                    state['display_queue_drops'] += 1

    def worker():
        nonlocal previous, previous_timestamp
        try:
            for seq, flags, capture_us, data in packet_reader(source):
                if request_stop.is_set():
                    break
                ns = time.monotonic_ns()
                if previous is not None:
                    delta = (seq - previous) & 0xffffffff
                    if delta == 0:
                        state['source_duplicate_ids'] += 1
                    elif delta < 0x80000000:
                        state['source_sequence_gaps'] += delta - 1
                    else:
                        state['source_backward_ids'] += 1
                if previous_timestamp is not None and capture_us <= previous_timestamp:
                    state['timestamp_nonincreasing'] += 1
                previous, previous_timestamp = seq, capture_us
                if capture_us in capture_timestamps:
                    raise ValueError('Duplicate source capture timestamp')
                capture_timestamps.add(capture_us)
                latest_source[capture_us] = ns
                if flags & 0x40:
                    state['source_buffer_error_frames'] += 1
                state['packets'] += 1
                state['encoded_bytes'] += len(data)
                if state['first_capture_us'] is None:
                    state['first_capture_us'] = capture_us
                    state['first_packet_host_ns'] = ns
                state['last_capture_us'] = capture_us
                state['last_packet_host_ns'] = ns
                packet = av.Packet(data)
                packet.pts = packet.dts = capture_us
                packet.time_base = Fraction(1, 1_000_000)
                t = time.perf_counter()
                decoded = decoder.decode(packet)
                elapsed_ms = (time.perf_counter() - t) * 1000
                state['decode_ms_sum'] += elapsed_ms
                state['decode_ms_max'] = max(state['decode_ms_max'], elapsed_ms)
                for frame in decoded:
                    accept_frame(frame)
                if not args.file and (ns - start_ns) / 1e9 >= args.seconds:
                    break
            for frame in decoder.decode(None):
                accept_frame(frame)
        except Exception as e:
            state['error'] = repr(e)
        finally:
            done.set()

    try:
        if args.file:
            source = open(args.file, 'rb')
        else:
            sock = socket.create_connection(('127.0.0.1', args.port), timeout=15)
            sock.settimeout(8)
            source = sock.makefile('rb', buffering=262144)
        start_ns = time.monotonic_ns()
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        if args.show:
            cv2.namedWindow('SC233HGS real 1080p H264 - q to stop', cv2.WINDOW_NORMAL)
        deadline = time.monotonic() + (args.seconds + 20 if not args.file else 120)
        while not done.is_set() or not frames.empty():
            if time.monotonic() > deadline:
                state['error'] = state['error'] or 'Receiver deadline exceeded'
                request_stop.set()
                break
            try:
                pts, frame = frames.get(timeout=.01)
            except queue.Empty:
                if args.show:
                    cv2.waitKey(1)
                continue
            if args.show:
                image = frame.to_ndarray(format='bgr24')
                cv2.imshow('SC233HGS real 1080p H264 - q to stop', image)
                if pts not in rendered:
                    rendered.add(pts)
                    state['rendered_unique_frames'] += 1
                key = cv2.waitKey(1) & 0xff
                if key == ord('q'):
                    request_stop.set()
                    if sock:
                        sock.shutdown(socket.SHUT_RDWR)
                    break
        if not done.is_set() and sock:
            sock.shutdown(socket.SHUT_RDWR)
        thread.join(timeout=10)
        if thread.is_alive():
            raise RuntimeError('Receiver worker did not finish within bounded cleanup')
    except Exception as e:
        state['error'] = state['error'] or repr(e)
    finally:
        elapsed = (time.monotonic_ns() - start_ns) / 1e9
        if source:
            source.close()
        if sock:
            sock.close()
        if args.show:
            cv2.destroyAllWindows()
        state['elapsed_s'] = elapsed
        n = state['packets']
        span = ((state['last_capture_us'] or 0) - (state['first_capture_us'] or 0)) / 1e6
        host_span = ((state['last_packet_host_ns'] or 0) - (state['first_packet_host_ns'] or 0)) / 1e9
        state['source_timestamp_span_s'] = span
        state['source_delivered_fps'] = (n - 1) / span if n > 1 and span > 0 else None
        state['host_received_fps'] = (n - 1) / host_span if n > 1 and host_span > 0 else None
        state['decoded_throughput_fps'] = state['decoded_frames'] / elapsed if elapsed else None
        state['unique_render_submission_fps'] = state['rendered_unique_frames'] / elapsed if elapsed else None
        state['decode_mean_ms_per_packet'] = state['decode_ms_sum'] / n if n else None
        state['decode_interval_counts'] = dict(sorted(interval_counts.items()))
        state['decode_delay_mean_ms'] = sum(decode_delays) / len(decode_delays) if decode_delays else None
        state['latency_note'] = 'Host packet receive-to-decode only; not camera-to-photon latency.'
        state['render_note'] = 'Unique imshow submissions; not physical panel presentation measurement.'
        state['live_60fps_verified'] = False
        if args.file:
            state['qualification_note'] = 'Offline synthetic/file input cannot establish live-camera FPS.'
        else:
            state['qualification_note'] = 'Receiver statistics require matching board logs, sensor identity and quality validation.'
        with report_path.open('x', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        print(json.dumps(state, ensure_ascii=False), flush=True)
    if state['error'] or not state['decoded_frames']:
        raise SystemExit(1)


def self_test():
    import io
    payload = b'\x00\x00\x00\x01\x67test'
    valid = HEADER.pack(b'WTH1', 1920, 1080, len(payload), 7, 0, 1000000) + payload
    assert list(packet_reader(io.BytesIO(valid))) == [(7, 0, 1000000, payload)]
    for bad in (valid[:-1], valid[:12], HEADER.pack(b'BAD!', 1920, 1080, 1, 1, 0, 1) + b'x',
                HEADER.pack(b'WTH1', 1280, 720, 1, 1, 0, 1) + b'x',
                HEADER.pack(b'WTH1', 1920, 1080, 17 * 1024 * 1024, 1, 0, 1)):
        try:
            list(packet_reader(io.BytesIO(bad)))
        except ValueError:
            continue
        raise AssertionError('Malformed frame was accepted')
    assert list(packet_reader(io.BytesIO(b''))) == []
    print('Protocol self-test passed: complete frames accepted; corrupt/truncated frames rejected.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--file')
    mode.add_argument('--port', type=int)
    mode.add_argument('--self-test', action='store_true')
    p.add_argument('--report')
    p.add_argument('--seconds', type=float, default=60)
    p.add_argument('--show', action='store_true')
    args = p.parse_args()
    if args.self_test:
        self_test()
    else:
        if not args.report or not 1 <= args.seconds <= 1800:
            p.error('--report and seconds in 1..1800 are required')
        run(args)
