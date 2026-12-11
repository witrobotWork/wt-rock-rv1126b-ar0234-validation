#!/usr/bin/env python3
"""Bounded Windows RAW preview; only new source frames count toward measured FPS.
Bayer reconstruction and software display adjustment are not a calibrated ISP.
The explicitly selected device and separately verified sender are never restarted.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import socket
import struct
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk
import zlib

HEADER = struct.Struct('<4sIIIIIQ')
CONTROL_TIMEOUT = 12.0
CONVERTER_TIMEOUT = 5.0
PROCESS_EXIT_TIMEOUT = 1.0


def png(path, data, width, height, channels=1):
    def chunk(kind, value):
        return struct.pack('>I', len(value)) + kind + value + struct.pack('>I', zlib.crc32(kind + value) & 0xffffffff)
    raw = b''.join(bytes([0]) + data[y * width * channels:(y + 1) * width * channels] for y in range(height))
    path.write_bytes(bytes([137]) + b'PNG\r\n' + bytes([26]) + b'\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2 if channels == 3 else 0, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def read_exact(stream, size):
    data = bytearray(size)
    view = memoryview(data)
    offset = 0
    while offset < size:
        count = stream.readinto(view[offset:])
        if not count:
            if offset == 0:
                return None
            raise RuntimeError('二进制帧不完整，不显示截断图像。')
        offset += count
    return bytes(data)


def adb_environment():
    env = os.environ.copy()
    for key in ('ADB_SERVER_SOCKET', 'ANDROID_ADB_SERVER_ADDRESS', 'ANDROID_ADB_SERVER_PORT', 'ANDROID_SERIAL', 'ADB_TRACE'):
        env.pop(key, None)
    return env


def stop_process(process):
    """Run only on a worker: reap with bounded waits, including after kill."""
    if process is None:
        return
    if process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass
    try:
        process.wait(timeout=PROCESS_EXIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass
        process.wait(timeout=PROCESS_EXIT_TIMEOUT)


class BayerConverter:
    """Drain output concurrently with input; never close a pipe under a blocked IO.

    One frame is in flight. Pipe workers own their handles; the reader worker
    enforces a per-frame deadline and process exit/IO joins are separately bounded.
    """
    def __init__(self, argv, stderr):
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, bufsize=0, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.stopped = threading.Event()
        self.inputs = queue.Queue(maxsize=1)
        self.outputs = queue.Queue(maxsize=2)
        self.output_size = int(argv[1]) * int(argv[2]) * 3
        self.threads = [threading.Thread(target=self.write_loop, daemon=True), threading.Thread(target=self.read_loop, daemon=True)]
        for thread in self.threads:
            thread.start()

    def publish(self, value):
        while not self.stopped.is_set():
            try:
                self.outputs.put(value, timeout=0.05)
                return
            except queue.Full:
                pass

    def write_loop(self):
        try:
            while not self.stopped.is_set():
                try:
                    pixels = self.inputs.get(timeout=0.05)
                except queue.Empty:
                    continue
                view = memoryview(pixels)
                offset = 0
                while offset < len(view) and not self.stopped.is_set():
                    count = self.process.stdin.write(view[offset:])
                    if not count:
                        raise RuntimeError('Bayer转换程序输入中断')
                    offset += count
                self.process.stdin.flush()
        except Exception as error:
            self.publish((None, 'Bayer转换输入失败：' + str(error)))
        finally:
            try:
                self.process.stdin.close()
            except OSError:
                pass

    def read_loop(self):
        try:
            while not self.stopped.is_set():
                pixels = read_exact(self.process.stdout, self.output_size)
                if pixels is None:
                    raise RuntimeError('Bayer转换程序输出结束，缺少彩色重建帧')
                self.publish((pixels, None))
        except Exception as error:
            self.publish((None, 'Bayer转换输出失败：' + str(error)))
        finally:
            try:
                self.process.stdout.close()
            except OSError:
                pass

    def convert(self, pixels, stop_event):
        deadline = time.perf_counter() + CONVERTER_TIMEOUT
        self.inputs.put_nowait(pixels)
        while True:
            if stop_event.is_set():
                raise RuntimeError('本次预览正在停止')
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError('Bayer转换单帧超时（%.1fs），已停止本次预览' % CONVERTER_TIMEOUT)
            try:
                converted, error = self.outputs.get(timeout=min(0.05, remaining))
            except queue.Empty:
                continue
            if error:
                raise RuntimeError(error)
            return converted

    def close(self, expected_stop=False):
        self.stopped.set()
        exit_code = self.process.poll()
        try:
            stop_process(self.process)
        finally:
            for thread in self.threads:
                thread.join(timeout=PROCESS_EXIT_TIMEOUT)
        if any(thread.is_alive() for thread in self.threads):
            raise RuntimeError('Bayer转换管道线程未在退出期限内结束')
        if exit_code not in (None, 0) and not expected_stop:
            raise RuntimeError('Bayer转换程序异常退出：%s' % exit_code)


class Viewer:
    def __init__(self, root, args):
        self.root = root
        self.args = args
        self.lock = threading.Lock()
        self.latest = None
        self.process = None
        self.connection = None
        self.converter = None
        self.last_shown = 0
        self.error = None
        self.finished = False
        self.saved = False
        self.saving = False
        self.save_error = None
        self.closing = False
        self.destroyed = False
        self.stop_reason = None
        self.end_time = None
        self.cleanup_errors = []
        self.stop_event = threading.Event()
        self.done = threading.Event()
        self.rx = self.rendered = 0
        self.first_rx = self.last_rx = self.first_render = self.last_render = None
        self.first_ts = self.last_ts = self.first_seq = self.last_seq = None
        self.seq_gaps = self.buffer_errors = 0
        self.intervals = []
        self.first_hash = self.last_hash = None
        self.start = time.perf_counter()
        self.last_stats = self.start
        self.last_rx_count = self.last_render_count = 0
        self.receive_rate = self.render_rate = 0.0
        self.control_results = queue.Queue()
        self.report_results = queue.Queue()
        self.control_busy = False
        self.control_failure = None
        self.controls = None
        self.control_attempts = []
        self.hardware_control_events = []
        self.channels = 1
        self.auto_close_at = None
        self.lut = bytes(range(256))
        self.software_values = {'brightness': args.brightness, 'contrast': args.contrast, 'gamma': args.gamma}
        self.width, self.height = 1920 // args.scale, 1200 // args.scale
        root.title('WT-Rock CSI1 · 低延迟预览与曝光调参')
        self.info = tk.StringVar(value='连接中；等待真实帧。')
        ttk.Label(root, textvariable=self.info, wraplength=920, padding=8).pack(fill='x')
        self.canvas = tk.Canvas(root, width=self.width, height=self.height, bg='#161616', highlightthickness=0)
        self.canvas.pack(padx=8, pady=5)
        self.photo = None
        self.image_id = None
        ttk.Label(root, text='采集1920×1200 → 预览%d×%d；屏幕模式%dHz，提交计数不是光学呈现测量。' % (self.width, self.height, args.display_hz), wraplength=920, padding=8).pack(fill='x')
        controls = ttk.LabelFrame(root, text='实际传感器控制（标准V4L2）', padding=8)
        controls.pack(fill='x', padx=8, pady=4)
        self.exposure = tk.StringVar()
        self.control_notice = tk.StringVar(value='正在读取当前SC的真实控制范围……')
        ttk.Label(controls, text='曝光（行）').grid(row=0, column=0)
        self.exposure_spin = ttk.Spinbox(controls, textvariable=self.exposure, width=10, state='disabled')
        self.exposure_spin.grid(row=0, column=1, padx=6)
        self.apply_button = ttk.Button(controls, text='应用并回读', command=self.apply_exposure, state='disabled')
        self.apply_button.grid(row=0, column=2)
        self.fetch_button = ttk.Button(controls, text='重新读取', command=self.fetch_controls)
        self.fetch_button.grid(row=0, column=3, padx=6)
        ttk.Label(controls, textvariable=self.control_notice, wraplength=720).grid(row=1, column=0, columnspan=4, sticky='w', pady=5)
        display = ttk.LabelFrame(root, text='Windows软件显示处理（非ISP；不校正白平衡）', padding=8)
        display.pack(fill='x', padx=8, pady=4)
        self.soft_vars = {}
        for row, (name, label, lo, hi) in enumerate((('brightness', '亮度', 0.5, 2.0), ('contrast', '对比度', 0.5, 2.0), ('gamma', 'Gamma', 0.5, 3.0))):
            var = tk.DoubleVar(value=self.software_values[name])
            self.soft_vars[name] = var
            ttk.Label(display, text=label).grid(row=row, column=0, sticky='w')
            ttk.Scale(display, variable=var, from_=lo, to=hi, command=lambda value: self.update_lut(), length=260).grid(row=row, column=1, sticky='ew')
        ttk.Label(root, text='按指定Bayer排列重建彩色，未经白平衡/ISP标定；先Gamma，再显示对比度。曝光范围取自当前驱动，曝光时长与抗频闪需按当前时序实测。', wraplength=760, padding=6).pack(fill='x')
        self.stop_button = ttk.Button(root, text='停止本次预览并保存', command=self.close)
        self.stop_button.pack(pady=6)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.update_lut()
        root.after(50, self.pump_controls)
        root.after(250, self.fetch_controls)
        threading.Thread(target=self.reader, daemon=True).start()
        root.after(1, self.paint)

    def update_lut(self):
        if len(self.soft_vars) != 3:
            return
        values = {key: var.get() for key, var in self.soft_vars.items()}
        self.software_values = values
        self.lut = bytes(round(255 * min(1, max(0, (((x / 255) ** (1 / values['gamma']) - 0.5) * values['contrast'] + 0.5) * values['brightness']))) for x in range(256))
        with self.lock:
            frame = self.latest
        if frame and self.photo is not None:
            self.photo.configure(data=self.frame_packet(frame), format='PPM')

    def frame_packet(self, frame):
        return (b'P6\n' if frame[2] == 3 else b'P5\n') + b'%d %d\n255\n' % (self.width, self.height) + frame[1].translate(self.lut)

    def update_control_widgets(self):
        active = not (self.finished or self.closing or self.stop_event.is_set() or self.saving or self.saved)
        item = (self.controls or {}).get('controls', {}).get('exposure', {})
        writable = active and not self.control_busy and item.get('available') and item.get('writable')
        self.exposure_spin.configure(state='normal' if writable else 'disabled')
        self.apply_button.configure(state='normal' if writable else 'disabled')
        self.fetch_button.configure(state='normal' if active and not self.control_busy else 'disabled')

    @staticmethod
    def validate_controls(result):
        controls = result.get('controls')
        if not isinstance(controls, dict) or not isinstance(controls.get('exposure'), dict):
            raise ValueError('控制回读缺少真实曝光范围')
        item = controls['exposure']
        if item.get('available'):
            if any(type(item.get(key)) is not int for key in ('min', 'max', 'step', 'value')) or not isinstance(item.get('writable'), bool):
                raise ValueError('驱动曝光范围/步长/当前值格式不完整')
            if item['min'] > item['max'] or item['step'] <= 0 or not item['min'] <= item['value'] <= item['max'] or (item['value'] - item['min']) % item['step']:
                raise ValueError('驱动曝光范围/步长/当前值不一致')
        return result

    def run_control(self, arguments, deadline):
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            raise TimeoutError('控制请求超过总时限')
        a = self.args
        if not re.fullmatch(r'[A-Za-z0-9_-]+', a.serial):
            raise ValueError('控制必须指定有效目标序列号')
        command = '( /usr/local/bin/wt-camera-control ' + ' '.join(arguments) + ' ); rc=$?; printf "\\n__CAM_CTRL_RC__=%s\\n" "$rc"; exit "$rc"'
        argv = [a.adb, '-H', '127.0.0.1', '-P', '5037', '-s', a.serial, 'shell', command]
        result = subprocess.run(argv, capture_output=True, timeout=remaining, env=adb_environment(), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        text = result.stdout.decode(errors='replace')
        values = []
        for line in text.splitlines():
            if line.strip().startswith('{'):
                try:
                    values.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        if result.returncode or re.findall(r'__CAM_CTRL_RC__=(\d+)', text) != ['0'] or len(values) != 1 or not isinstance(values[0], dict) or not values[0].get('ok'):
            detail = result.stderr.decode(errors='replace').strip()[:500]
            raise RuntimeError('标准控制失败/回读不完整（退出码%s）；不自动重试%s' % (result.returncode, '：' + detail if detail else ''))
        return values[0]

    def control_work(self, arguments):
        if self.finished or self.closing or self.stop_event.is_set() or self.saving or self.saved:
            self.control_notice.set('实时预览已结束或正在停止；曝光操作已禁用。')
            return
        if self.control_busy:
            self.control_notice.set('控制请求进行中，请等待回读（总时限%.0fs）。' % CONTROL_TIMEOUT)
            return
        self.control_busy = True
        self.control_failure = None
        self.control_notice.set('控制中：%s（含回读总时限%.0fs）；预览继续接收真实帧。' % ('应用曝光并更新真实范围' if arguments[0] == '--set' else '读取当前范围', CONTROL_TIMEOUT))
        self.update_control_widgets()

        def worker():
            started = time.perf_counter()
            request = {'operation': arguments[0], 'requested_value': int(arguments[3]) if arguments[0] == '--set' else None, 'started_elapsed_seconds': started - self.start, 'success': False, 'hardware_events': [], 'controls': None, 'error': None}
            try:
                deadline = started + CONTROL_TIMEOUT
                result = self.run_control(arguments, deadline)
                if arguments[0] == '--set':
                    event = {'control': 'exposure', 'requested_value': request['requested_value'], 'value': result.get('value'), 'driver_readback_verified': False, 'sensor_register_measurement': False}
                    request['hardware_events'].append(event)
                    if result.get('control') != 'exposure' or result.get('value') != request['requested_value']:
                        raise ValueError('设置回执与请求不一致，曝光结果未确认')
                    # The driver may change limits with frame length; do not retain a
                    # pre-write range or assume the set receipt describes all limits.
                    current = self.validate_controls(self.run_control(['--get', '/dev/v4l-subdev4'], deadline))
                    request['controls'] = current
                    item = current['controls']['exposure']
                    event['value'] = item.get('value')
                    if not item.get('available') or item['value'] != request['requested_value']:
                        raise ValueError('设置后真实曝光回读与请求不一致')
                    event['driver_readback_verified'] = True
                else:
                    request['controls'] = self.validate_controls(result)
                request['success'] = True
            except subprocess.TimeoutExpired:
                request['error'] = '控制请求超时（含设置及回读总时限%.1fs）；结果未确认，不自动重试。' % CONTROL_TIMEOUT
            except Exception as error:
                request['error'] = str(error)
            finally:
                request['duration_seconds'] = time.perf_counter() - started
                request['outcome_unconfirmed'] = arguments[0] == '--set' and not request['success']
                self.control_results.put(request)
        threading.Thread(target=worker, daemon=True).start()

    def fetch_controls(self):
        self.control_work(['--get', '/dev/v4l-subdev4'])

    def apply_exposure(self):
        try:
            if self.finished or self.closing or self.stop_event.is_set():
                raise ValueError('实时预览已结束或正在停止；曝光操作已禁用。')
            if self.control_busy:
                raise ValueError('控制请求进行中，请等待回读。')
            if not self.controls:
                raise ValueError('先读取实际范围。')
            item = self.controls['controls']['exposure']
            value = int(self.exposure.get())
            if not item.get('available') or not item.get('writable') or not item['min'] <= value <= item['max'] or (value - item['min']) % item['step']:
                raise ValueError('曝光不在驱动实际范围/步长内。')
            self.control_work(['--set', '/dev/v4l-subdev4', 'exposure', str(value)])
        except (ValueError, KeyError, TypeError) as error:
            self.control_notice.set(str(error))

    def timing_from_controls(self, result):
        controls = result.get('controls', {})
        hblank, pixel_rate = controls.get('hblank', {}), controls.get('pixel_rate', {})
        if not hblank.get('available') or not pixel_rate.get('available'):
            return None
        if type(hblank.get('value')) is not int or type(pixel_rate.get('value')) is not int or hblank['value'] < 0 or pixel_rate['value'] <= 0:
            return None
        # V4L2 sensor line time; never infer it from requested FPS or an old mode.
        line_seconds = (1920 + hblank['value']) / pixel_rate['value']
        exposure = controls['exposure']
        return {'source_width': 1920, 'hblank': hblank['value'], 'pixel_rate': pixel_rate['value'], 'line_seconds': line_seconds, 'exposure_max_ms': exposure['max'] * line_seconds * 1000, 'basis': 'V4L2 hblank and pixel_rate; not a register/optical measurement'} if exposure.get('available') else None

    def pump_controls(self):
        if self.destroyed:
            return
        try:
            while True:
                request = self.control_results.get_nowait()
                self.control_busy = False
                self.hardware_control_events.extend(request['hardware_events'])
                self.control_attempts.append({key: value for key, value in request.items() if key not in ('controls', 'hardware_events')})
                if request['error']:
                    self.control_failure = request['error']
                    self.controls = None  # A timed-out write may already have changed the device.
                    self.control_notice.set('失败：' + request['error'] + ' 继续操作前须重新读取真实范围。')
                else:
                    self.control_failure = None
                    self.controls = request['controls']
                    item = self.controls['controls']['exposure']
                    if item.get('available'):
                        self.exposure.set(str(item['value']))
                        self.exposure_spin.configure(from_=item['min'], to=item['max'], increment=item['step'])
                        self.control_notice.set('曝光 %d…%d 行，步长%d；真实回读%d行；%s。传感器增益：%s。' % (item['min'], item['max'], item['step'], item['value'], '可写' if item['writable'] else '只读', '可查询' if self.controls['controls'].get('analogue_gain', {}).get('available') else '驱动未实现'))
                        timing = self.timing_from_controls(self.controls)
                        if timing:
                            self.control_notice.set(self.control_notice.get() + ' 按真实hblank/pixel_rate推算：%.3fµs/行，上限约%.3fms（未测量抗频闪）。' % (timing['line_seconds'] * 1e6, timing['exposure_max_ms']))
                        else:
                            self.control_notice.set(self.control_notice.get() + ' 未回读完整行时序，不猜测曝光毫秒数。')
                    else:
                        self.exposure.set('')
                        self.control_notice.set('当前驱动未提供曝光控制；不提供假范围。')
                    if self.finished or self.closing:
                        self.control_notice.set(self.control_notice.get() + ' 预览已结束，曝光操作已禁用。')
                self.update_control_widgets()
        except queue.Empty:
            pass
        self.root.after(50, self.pump_controls)

    def reader(self):
        a = self.args
        stream = None
        cmd = 'test "$(cat /etc/wt-rock-image-build)" = WT-Rock-RV1126B-WIFI50M-SPI0-DUALSCV2-20261201-UNSIGNED && /dev/shm/wt-camera-raw-preview-current /dev/video11 %d %d 2>/dev/shm/wt-camera-raw-preview-current.stderr' % (a.seconds, a.scale)
        argv = [a.adb, '-H', '127.0.0.1', '-P', '5037', '-s', a.serial, 'exec-out', cmd]
        try:
            with a.report.with_suffix('.adb-stderr.log').open('xb') as err:
                if a.forward_port:
                    self.connection = socket.create_connection(('127.0.0.1', a.forward_port), timeout=8)
                    self.connection.settimeout(8)
                    stream = self.connection.makefile('rb', buffering=0)
                else:
                    self.process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL, bufsize=0, env=adb_environment(), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    stream = self.process.stdout
                while not self.stop_event.is_set():
                    head = read_exact(stream, HEADER.size)
                    if head is None:
                        self.stop_reason = self.stop_reason or '板端数据流结束（EOF；有界采集结束或发送端已关闭）'
                        break
                    magic, width, height, length, sequence, flags, timestamp = HEADER.unpack(head)
                    if magic not in (b'WTR1', b'WTZ1', b'WTB1') or width != self.width or height != self.height or not 1 <= length <= width * height * 2:
                        raise RuntimeError('帧头/尺寸不匹配，拒绝猜测解析。')
                    pixels = read_exact(stream, length)
                    if pixels is None:
                        raise RuntimeError('缺少真实像素')
                    if magic in (b'WTZ1', b'WTB1'):
                        decoder = zlib.decompressobj()
                        pixels = decoder.decompress(pixels, width * height + 1)
                        if len(pixels) != width * height or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                            raise RuntimeError('压缩像素长度不符，拒绝显示。')
                    elif len(pixels) != width * height:
                        raise RuntimeError('原始像素长度不符')
                    channels = 1
                    if magic == b'WTB1':
                        if not a.converter or not Path(a.converter).is_file():
                            raise RuntimeError('需要已验证的本地Bayer转换程序，不显示假彩色。')
                        if self.converter is None:
                            self.converter = BayerConverter([a.converter, str(width), str(height), a.bayer_pattern], err)
                        pixels = self.converter.convert(pixels, self.stop_event)
                        channels = 3
                        self.channels = 3
                    wall = time.perf_counter()
                    with self.lock:
                        if self.rx:
                            if sequence <= self.last_seq:
                                raise RuntimeError('源帧序号不递增；拒绝把重复/倒退帧计为新帧')
                            if timestamp <= self.last_ts:
                                raise RuntimeError('采集时间戳不递增')
                            self.seq_gaps += sequence - self.last_seq - 1
                        else:
                            self.first_rx, self.first_ts, self.first_seq = wall, timestamp, sequence
                        self.rx += 1
                        self.last_rx, self.last_ts, self.last_seq = wall, timestamp, sequence
                        if flags & 0x40:
                            self.buffer_errors += 1
                        self.latest = (self.rx, pixels, channels)
                    if self.rx == 1:
                        self.first_hash = hashlib.sha256(pixels).hexdigest()
                        png(a.report.with_suffix('.first-frame.png'), pixels, width, height, channels)
                    self.last_hash = hashlib.sha256(pixels).hexdigest()
                if self.rx == 0 and not self.stop_event.is_set():
                    raise RuntimeError('没有收到任何真实帧')
                if self.process and not self.stop_event.is_set():
                    try:
                        code = self.process.wait(timeout=PROCESS_EXIT_TIMEOUT)
                    except subprocess.TimeoutExpired as error:
                        raise RuntimeError('ADB数据流已结束，但子进程未在期限内退出') from error
                    if code:
                        raise RuntimeError('ADB二进制通道退出码非0：%s' % code)
        except Exception as error:
            if not self.stop_event.is_set():
                self.error = str(error)
                self.stop_reason = self.error
        finally:
            self.end_time = time.perf_counter()
            self.finished = True  # Disable controls as soon as frames stop, before cleanup.
            self.stop_reason = self.stop_reason or ('用户停止本次预览' if self.closing else '本次预览停止')
            for cleanup in (
                lambda: self.converter.close(expected_stop=self.stop_event.is_set()) if self.converter else None,
                lambda: stop_process(self.process),
                lambda: stream.close() if stream else None,
                lambda: self.connection.close() if self.connection else None,
            ):
                try:
                    cleanup()
                except Exception as error:
                    self.cleanup_errors.append(str(error))
            if self.cleanup_errors and not self.error:
                self.error = '退出清理失败：' + '; '.join(self.cleanup_errors)
            self.done.set()

    def request_stop(self, reason, error=None):
        if self.stop_event.is_set() or self.finished:
            return
        self.stop_reason = reason
        if error:
            self.error = error
        self.stop_event.set()
        self.update_control_widgets()

        def interrupt():
            connection = self.connection
            if connection:
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            # Killing pipes happens off Tk; pipe owners close them after reads exit.
            for process in (self.process, self.converter.process if self.converter else None):
                if process:
                    try:
                        stop_process(process)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
        threading.Thread(target=interrupt, daemon=True).start()

    def paint(self):
        if self.destroyed:
            return
        now = time.perf_counter()
        with self.lock:
            frame, rx = self.latest, self.rx
        if frame and frame[0] != self.last_shown:
            packet = self.frame_packet(frame)
            if self.photo is None:
                self.photo = tk.PhotoImage(data=packet, format='PPM')
                self.image_id = self.canvas.create_image(0, 0, anchor='nw', image=self.photo)
            else:
                self.photo.configure(data=packet, format='PPM')
            self.last_shown = frame[0]
            self.rendered += 1
            stamp = time.perf_counter()
            if self.first_render is None:
                self.first_render = stamp
            self.last_render = stamp
        if now - self.last_stats >= 1 and not self.saved and not self.saving:
            interval = now - self.last_stats
            self.receive_rate = (rx - self.last_rx_count) / interval
            self.render_rate = (self.rendered - self.last_render_count) / interval
            self.intervals.append({'elapsed_seconds': now - self.start, 'interval_seconds': interval, 'windows_received_fps': self.receive_rate, 'render_submitted_fps': self.render_rate})
            self.last_stats, self.last_rx_count, self.last_render_count = now, rx, self.rendered
        if not self.finished and not self.stop_event.is_set() and now - self.start > self.args.seconds + 20:
            self.request_stop('主机有界预览超时（含连接/传输余量）', error='主机有界预览超时')
        self.update_control_widgets()
        self.save()
        try:
            error = self.report_results.get_nowait()
            self.saving = False
            self.save_error = error
            self.saved = error is None
        except queue.Empty:
            pass
        elapsed = max(0, (self.end_time if self.end_time is not None else now) - self.start)
        if self.finished:
            phase = '预览失败' if self.error else '预览已结束'
            pending = '；控制回读收尾中' if self.control_busy else ''
            report_status = '报告保存失败：' + self.save_error if self.save_error else ('结果已保存' if self.saved else '等待清理/回读后保存报告')
            message = '%s｜停流原因：%s｜运行%.1fs；真实帧%d；最后画面已冻结%s；%s。' % (phase, self.stop_reason, elapsed, rx, pending, report_status)
            if self.cleanup_errors:
                message += ' 清理异常：' + '; '.join(self.cleanup_errors)
            self.stop_button.configure(text='关闭窗口' if self.saved or self.save_error else '停止并等待报告保存')
        elif self.stop_event.is_set():
            message = '正在停止｜%s｜已运行%.1fs；等待后台退出与控制回读。' % (self.stop_reason, elapsed)
        else:
            phase = '控制中' if self.control_busy else ('运行中' if rx else '连接中')
            message = '%s｜本次上限%ds；已运行%.1fs；剩余约%.1fs（板端可能先结束）｜Windows实收%.1f fps；画面提交%.1f fps；已收%d帧；源序号缺口%d｜%s %d×%d' % (phase, self.args.seconds, elapsed, max(0, self.args.seconds - elapsed), self.receive_rate, self.render_rate, rx, self.seq_gaps, 'Bayer彩色' if self.channels == 3 else '灰度', self.width, self.height)
            if self.control_failure:
                message += '｜控制失败，预览接收独立运行'
        self.info.set(message)
        if self.saved and (self.closing or not self.args.stay_open):
            if self.auto_close_at is None:
                self.auto_close_at = now + (0 if self.closing else 2)
            if now >= self.auto_close_at:
                self.destroy_window()
                return
        self.root.after(8 if not self.finished else 50, self.paint)

    def save(self):
        # The UI consumes every completed control before taking an immutable report
        # snapshot. Neither a stopped stream nor a close click can bypass this gate.
        if self.saved or self.saving or self.save_error or not self.done.is_set() or self.control_busy or not self.control_results.empty():
            return
        rx_span = (self.last_rx - self.first_rx) if self.first_rx is not None and self.last_rx is not None else 0
        render_span = (self.last_render - self.first_render) if self.first_render is not None and self.last_render is not None else 0
        report = {'date': '2026-12-01', 'actual_frame_source': 'CSI1 SC233HGS via CIF unpacked low-aligned RAW10', 'source_resolution': [1920, 1200], 'preview_resolution': [self.width, self.height], 'preview_pixel_format': 'RGB8 from real Bayer reconstruction; uncalibrated ISP' if self.channels == 3 else '8-bit RAW-derived grayscale, not ISP color', 'bayer_pattern': self.args.bayer_pattern if self.channels == 3 else None, 'windows_received_frames': self.rx, 'windows_received_wall_span_seconds': rx_span, 'windows_received_fps': (self.rx - 1) / rx_span if self.rx > 1 and rx_span > 0 else 0, 'render_submitted_frames': self.rendered, 'render_submitted_wall_span_seconds': render_span, 'render_submitted_fps': (self.rendered - 1) / render_span if self.rendered > 1 and render_span > 0 else 0, 'primary_display_mode_hz': self.args.display_hz, 'optical_or_presentmon_display_fps_measured': False, 'source_sequence_gaps': self.seq_gaps, 'buffer_error_frames': self.buffer_errors, 'sensor_timestamp_span_seconds': (self.last_ts - self.first_ts) / 1e6 if self.rx > 1 else 0, 'first_frame_sha256': self.first_hash, 'last_frame_sha256': self.last_hash, 'synthetic_frames_generated': False, 'frames_duplicated_for_fps': False, 'gain_or_exposure_changed': None if any(attempt['outcome_unconfirmed'] for attempt in self.control_attempts) else bool(self.hardware_control_events), 'hardware_control_events': self.hardware_control_events, 'hardware_controls_last_read': self.controls, 'sensor_timing_from_controls': self.timing_from_controls(self.controls) if self.controls else None, 'control_attempts': self.control_attempts, 'control_timeout_seconds': CONTROL_TIMEOUT, 'software_display_adjustments': self.software_values, 'software_display_pipeline': 'linear RAW/RGB -> gamma -> display contrast -> brightness -> clip; not calibrated ISP', 'preview_limit_seconds': self.args.seconds, 'preview_duration_seconds': max(0, (self.end_time if self.end_time is not None else time.perf_counter()) - self.start), 'stop_reason': self.stop_reason, 'cleanup_errors': self.cleanup_errors, 'error': self.error, 'user_closed': self.closing, 'intervals': self.intervals}
        snapshot = copy.deepcopy(report)
        self.saving = True

        def writer():
            error = None
            try:
                with self.args.report.open('x', encoding='utf-8') as output:
                    output.write(json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n')
            except Exception as failure:
                error = str(failure)
            self.report_results.put(error)
        threading.Thread(target=writer, daemon=True).start()

    def destroy_window(self):
        self.destroyed = True
        for timer in self.root.tk.call('after', 'info'):
            self.root.after_cancel(timer)
        self.root.destroy()

    def close(self):
        if self.destroyed:
            return
        if self.save_error and self.done.is_set() and not self.control_busy:
            self.destroy_window()
            return
        if self.closing:
            return
        self.closing = True
        self.request_stop('用户停止本次预览')
        self.update_control_widgets()
        # The event loop stays responsive while worker cleanup/readback/save finish.
        # paint() destroys the window only after the completed report is acknowledged.


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adb', required=True)
    p.add_argument('--serial', required=True)
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--seconds', type=int, default=120)
    p.add_argument('--scale', type=int, choices=(3, 4, 6), default=3)
    p.add_argument('--display-hz', type=int, default=0)
    p.add_argument('--forward-port', type=int, default=0)
    p.add_argument('--converter')
    p.add_argument('--bayer-pattern', choices=('bggr', 'rggb', 'grbg', 'gbrg'), default='bggr')
    p.add_argument('--brightness', type=float, default=1.0)
    p.add_argument('--contrast', type=float, default=1.0)
    p.add_argument('--gamma', type=float, default=1.7)
    p.add_argument('--stay-open', action='store_true')
    a = p.parse_args()
    if not Path(a.adb).is_file() or not re.fullmatch(r'[A-Za-z0-9_-]+', a.serial) or not 1 <= a.seconds <= 120:
        raise ValueError('明确的可信ADB/目标USB序列号/有界时长必需（1…120s）')
    if not 0 <= a.forward_port <= 65535:
        raise ValueError('ADB转发端口必须为本机有效端口，或0以使用指定设备exec-out')
    for name, lo, hi in (('brightness', 0.5, 2.0), ('contrast', 0.5, 2.0), ('gamma', 0.5, 3.0)):
        if not lo <= getattr(a, name) <= hi:
            raise ValueError('软件显示参数%s必须在%s…%s内' % (name, lo, hi))
    if a.report.exists():
        raise FileExistsError('不要覆盖既有帧率证据')
    a.report.parent.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    Viewer(root, a)
    root.mainloop()


if __name__ == '__main__':
    main()
