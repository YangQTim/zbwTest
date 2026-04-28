# -*- coding: utf-8 -*-
"""
ADB智能工具箱 v14.0.1
作者: 周博文 | zbw52001@126.com
"""
from tkinter import Tk, Label, Button, Frame, Entry, BOTH, messagebox, simpledialog, filedialog
from tkinter import ttk
import logging
from datetime import datetime
from tkinter import PhotoImage
import subprocess
from tkinter import scrolledtext
import threading
import multiprocessing
import multiprocessing.dummy
import time
import tkinter as tk
import sys
import uuid
import signal
from tkinter import END
import os
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import re
import json
import signal
import webbrowser
import ollama
import requests
from queue import Queue
# datetime 已在文件开头通过 from datetime import datetime 导入

# API配置
API_KEY = "fb79d0bf7ffe448b99cf5430c3a43717.omDqgdFqIb2PDyXe"
API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"

# ============ 配色方案 ============
COLORS = {
    'primary':      '#2B5797',
    'primary_dark': '#1E3F6F',
    'accent':       '#E74C3C',
    'success':      '#27AE60',
    'warning':      '#F39C12',
    'info':         '#3498DB',
    'gray':         '#95A5A6',
    'bg':           '#F5F6FA',
    'white':        '#FFFFFF',
    'text_light':   '#FFFFFF',
}

# ============ 美化按钮组件 ============
class StyledButton(tk.Button):
    def __init__(self, parent, bg_color=None, hover_color=None, **kwargs):
        self._bg = bg_color or COLORS['primary']
        self._hov = hover_color or COLORS['primary_dark']
        super().__init__(
            parent,
            bg=self._bg, fg=COLORS['text_light'],
            activebackground=self._hov, activeforeground=COLORS['text_light'],
            font=('Microsoft YaHei UI', 10), relief='flat',
            cursor='hand2', bd=0, padx=12, pady=6,
            **kwargs
        )
        self.bind('<Enter>', lambda e: self.config(bg=self._hov))
        self.bind('<Leave>', lambda e: self.config(bg=self._bg))


# ============ 性能监控独立线程 ============
class _PerfMonitorThread(threading.Thread):
    """独立性能监控线程基类"""
    def __init__(self, interval, callback, collect_fn=None):
        super().__init__(daemon=True)
        self.interval = interval
        self.callback = callback  # 回调函数，用于传递数据
        self.collect_fn = collect_fn  # 可注入的采集函数，默认用子类 _collect
        self.stop_event = threading.Event()
        self._last_run = 0

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            now = time.time()
            if now - self._last_run >= self.interval:
                if self.collect_fn:
                    value = self.collect_fn()
                else:
                    value = self._collect()
                if value is not None:
                    self.callback(value)
                self._last_run = now
            time.sleep(0.05)  # 小间隔检查停止事件

    def _collect(self):
        """子类实现具体的采集逻辑"""
        raise NotImplementedError


class FPSMonitorThread(_PerfMonitorThread):
    """FPS 独立监控线程"""
    def __init__(self, interval, callback, collect_fn=None):
        super().__init__(interval, callback, collect_fn)

    def _collect(self):
        return _get_fps()


class CPUMonitorThread(_PerfMonitorThread):
    """CPU 独立监控线程"""
    def __init__(self, interval, callback, collect_fn=None):
        super().__init__(interval, callback, collect_fn)

    def _collect(self):
        return _get_cpu()


class MemMonitorThread(_PerfMonitorThread):
    """内存独立监控线程"""
    def __init__(self, interval, callback, collect_fn=None):
        super().__init__(interval, callback, collect_fn)

    def _collect(self):
        return _get_mem()


class GPUMonitorThread(_PerfMonitorThread):
    """GPU 独立监控线程"""
    def __init__(self, interval, callback, collect_fn=None):
        super().__init__(interval, callback, collect_fn)

    def _collect(self):
        return _get_gpu()


class _AppMonitorThread(threading.Thread):
    """应用进程监控线程（定时轮询，触发回调）"""
    def __init__(self, interval, callback):
        super().__init__(daemon=True)
        self.interval = interval
        self.callback = callback
        self.stop_event = threading.Event()
        self._last_run = 0

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            now = time.time()
            if now - self._last_run >= self.interval:
                self.callback(None)  # 应用采集逻辑在回调里，不在此线程
                self._last_run = now
            time.sleep(0.5)


# ============ 性能监控全局状态 ============
_perf_state = {
    'cpu': {'last_total': 0, 'last_idle': 0, 'initialized': False, 'value': None},
    'mem': {'value': None},
    'gpu': {'last_busy': 0, 'last_total': 0, 'initialized': False, 'value': None},
    'app': {'value': None}
}
DEVICE_ID = None

def _get_device_id():
    """获取已连接的设备 ID"""
    try:
        r = subprocess.run(['adb', 'devices'], capture_output=True, text=True, timeout=5)
        for line in r.stdout.split('\n')[1:]:
            if '\tdevice' in line:
                return line.split('\t')[0].strip()
    except:
        pass
    return None

def _adb_shell(cmd, timeout=5):
    """执行 adb 命令"""
    global DEVICE_ID
    try:
        args = ['adb']
        if DEVICE_ID and not cmd.startswith('devices') and not cmd.startswith('-s'):
            args.extend(['-s', DEVICE_ID])
        args.extend(cmd.split())
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, encoding='utf-8')
        return r.stdout.strip(), r.stderr.strip()
    except subprocess.TimeoutExpired:
        return None, "超时"
    except Exception as e:
        return None, str(e)

def _get_fps():
    """获取实时 FPS"""
    global _perf_state
    out, _ = _adb_shell('shell dumpsys SurfaceFlinger')
    if not out:
        return None
    vsync = 0
    for line in out.split('\n'):
        if 'VSyncState' in line and 'count=' in line:
            m = re.search(r'count=(\d+)', line)
            if m:
                vsync = int(m.group(1))
                break
    current_time = time.time()
    st = _perf_state['fps']
    if not st['initialized']:
        st['last_vsync'] = vsync
        st['last_time'] = current_time
        st['initialized'] = True
        return 0.0
    interval = current_time - st['last_time']
    if interval <= 0:
        interval = 0.5
    fps = (vsync - st['last_vsync']) / interval
    st['last_vsync'] = vsync
    st['last_time'] = current_time
    return max(0.0, fps)

def _get_cpu():
    """获取 CPU 使用率（top 汇总行 idle 字段）"""
    global _perf_state
    out, _ = _adb_shell('shell top -n 1 -b')
    if out:
        for line in out.split('\n'):
            # 匹配 "700%cpu  62%user ... 565%idle ..." 格式
            m = re.match(r'^(\d+)%cpu\s+.*?(\d+(?:\.\d+)?)%idle', line)
            if m:
                total = float(m.group(1))
                idle = float(m.group(2))
                return round((1 - idle / total) * 100, 1)
    return None

def _get_mem():
    """获取已使用内存（MB）= 总内存 - 可用内存"""
    out, _ = _adb_shell('shell cat /proc/meminfo')
    if out:
        mem_total = 0
        mem_avail = 0
        for line in out.split('\n'):
            if line.startswith('MemTotal:'):
                m = re.search(r'(\d+)', line)
                if m:
                    mem_total = int(m.group(1)) // 1024
            elif line.startswith('MemAvailable:'):
                m = re.search(r'(\d+)', line)
                if m:
                    mem_avail = int(m.group(1)) // 1024
        if mem_total > 0:
            used = mem_total - mem_avail
            return max(0, used)
    return None

def _get_total_mem():
    """获取设备总内存（MB）"""
    out, _ = _adb_shell('shell cat /proc/meminfo')
    if out:
        for line in out.split('\n'):
            if line.startswith('MemTotal:'):
                m = re.search(r'(\d+)', line)
                if m:
                    return int(m.group(1)) // 1024  # KB -> MB
    return None

def _get_gpu():
    """
    获取 GPU 使用率
    
    支持多种 GPU 类型：Qualcomm KGSL, Mali, PowerVR, QNX slog2 等
    
    返回：gpu_percent 或 None
    """
    global _perf_state, DEVICE_ID
    
    # 方法0: 从 slog2.log 读取 utilization 数据（最高优先级）
    # 需要先在 QNX调试 标签页点击 [GPU使能]
    try:
        dev_arg = ['-s', DEVICE_ID] if DEVICE_ID else []
        p = subprocess.Popen(
            ['adb'] + dev_arg + ['shell', 'tail', '-c', '16384',
             '/share/log/slog2/slog2.log'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        out_bytes, _ = p.communicate(timeout=10)
        text = out_bytes.decode('utf-8', errors='replace')
        matches = re.findall(r'utilization\s*=\s*(\d+(?:\.\d+)?)', text)
        if matches:
            return round(float(matches[-1]), 1)
    except Exception:
        pass
    
    # 方法1: Qualcomm KGSL gpubusy
    out, _ = _adb_shell('shell cat /sys/class/kgsl/kgsl-3d0/gpubusy')
    if out:
        parts = out.strip().split()
        if len(parts) >= 2:
            try:
                busy = int(parts[0])
                total = int(parts[1])
                if total > 0:
                    if _perf_state['gpu']['initialized'] and _perf_state['gpu']['last_total'] > 0:
                        busy_diff = busy - _perf_state['gpu']['last_busy']
                        total_diff = total - _perf_state['gpu']['last_total']
                        if total_diff > 0:
                            gpu = (busy_diff * 100.0) / total_diff
                        else:
                            gpu = (busy * 100.0) / total
                    else:
                        gpu = (busy * 100.0) / total
                    _perf_state['gpu']['last_busy'] = busy
                    _perf_state['gpu']['last_total'] = total
                    _perf_state['gpu']['initialized'] = True
                    return round(gpu, 1)
            except:
                pass
    
    # 方法2: Qualcomm KGSL devfreq
    out_cur, _ = _adb_shell('shell cat /sys/class/kgsl/kgsl-3d0/devfreq/cur_freq')
    out_max, _ = _adb_shell('shell cat /sys/class/kgsl/kgsl-3d0/devfreq/max_freq')
    if out_cur and out_max:
        try:
            cur = int(out_cur.strip())
            max_freq = int(out_max.strip())
            if max_freq > 0:
                return round((cur * 100.0) / max_freq, 1)
        except:
            pass
    
    # 方法3: Mali GPU utilisation
    out, _ = _adb_shell('shell cat /sys/class/mali/mali0/utilisation')
    if out:
        try:
            val = out.strip().replace('%', '')
            return float(val)
        except:
            pass
    
    # 方法4: Mali GPU frequency
    out_cur, _ = _adb_shell('shell cat /sys/class/mali/mali0/devfreq/cur_freq')
    out_max, _ = _adb_shell('shell cat /sys/class/mali/mali0/devfreq/max_freq')
    if out_cur and out_max:
        try:
            cur = int(out_cur.strip())
            max_freq = int(out_max.strip())
            if max_freq > 0:
                return round((cur * 100.0) / max_freq, 1)
        except:
            pass
    
    # 方法5: dumpsys gpu
    out, _ = _adb_shell('shell dumpsys gpu')
    if out:
        for line in out.split('\n'):
            line = line.strip().lower()
            if 'gpu_busy' in line or 'load' in line or 'usage' in line:
                m = re.search(r'(\d+(?:\.\d+)?)\s*%', line)
                if m:
                    return float(m.group(1))
            if 'total' in line:
                m = re.search(r'(\d+(?:\.\d+)?)\s*%', line)
                if m:
                    return float(m.group(1))
    
    # 方法6: dumpsys SurfaceFlinger
    out, _ = _adb_shell('shell dumpsys SurfaceFlinger')
    if out:
        for line in out.split('\n'):
            if 'gpu' in line.lower() and '%' in line:
                m = re.search(r'(\d+(?:\.\d+)?)\s*%', line)
                if m:
                    return float(m.group(1))
    
    # 方法7: QNX slog2 GPU utilization (车载 QNX SoC / Qualcomm Adreno)
    # 使用 busybox tail 读取最新 slog2 日志
    try:
        dev_arg = ['-s', DEVICE_ID] if DEVICE_ID else []
        # 尝试使用 busybox tail（设备上可能没有标准 tail）
        p = subprocess.Popen(
            ['adb'] + dev_arg + ['shell', '/vendor/bin/busybox', 'tail', '-c', '8192',
             '/share/log/slog2/slog2.log'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        out_bytes, _ = p.communicate(timeout=10)
        text = out_bytes.decode('utf-8', errors='replace')
        # 过滤空字节 & 取最后一条 utilization 记录
        lines = [l for l in text.split('\n') 
                 if 'utilization' in l and '\x00' not in l]
        if lines:
            m = re.search(r'utilization\s*=\s*(\d+(?:\.\d+)?)', lines[-1])
            if m:
                return round(float(m.group(1)), 1)
    except:
        pass
    
    # 方法8: 使用 dd 读取 slog2（备用方案）
    try:
        dev_arg = ['-s', DEVICE_ID] if DEVICE_ID else []
        p = subprocess.Popen(
            ['adb'] + dev_arg + ['shell', 'dd', 'if=/share/log/slog2/slog2.log', 
             'bs=16384', 'count=1'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        out_bytes, _ = p.communicate(timeout=10)
        text = out_bytes.decode('utf-8', errors='replace')
        matches = re.findall(r'utilization\s*=\s*(\d+(?:\.\d+)?)', text)
        if matches:
            return round(float(matches[-1]), 1)
    except:
        pass
    
    return None

class PerfChart:
    """性能图表类"""
    def __init__(self, parent, title, ylabel, color, max_points=60, fmt='.1f', ylim=(0, 100)):
        self.max_points = max_points
        self.fmt = fmt  # 格式化字符串，FPS用'.0f'，其他用'.1f'
        self.ylim = ylim
        self.data = []        # [(timestamp, value), ...]
        self.start_time = None  # 首次更新的真实时间戳
        self.fig = Figure(figsize=(5, 2.5), dpi=80)
        self.ax = self.fig.add_subplot(111)
        self.ax.set_title(title, fontsize=11, fontweight='bold')
        self.ax.set_ylabel(ylabel, fontsize=10)
        self.ax.set_xlim(0, max_points)
        self.ax.set_ylim(*ylim)  # 固定纵坐标范围
        self.ax.grid(True, alpha=0.3)
        self.ax.set_facecolor('#f8f9fa')
        self.line, = self.ax.plot([], [], color=color, linewidth=2.0)
        self.txt = self.ax.text(0.02, 0.95, '--', transform=self.ax.transAxes,
                                fontsize=14, va='top', color=color, fontweight='bold')
        self.fig.tight_layout(pad=1.0)
        self.canvas = FigureCanvasTkAgg(self.fig, parent)
        self.canvas.get_tk_widget().pack(fill='both', expand=True)

    def update(self, v):
        ts = time.time()
        if self.start_time is None:
            self.start_time = ts
        self.data.append((ts, v if v is not None else 0))
        # 保留最近 max_points 条
        if len(self.data) > self.max_points:
            self.data.pop(0)
        # 计算相对时间（秒）
        x = [t - self.start_time for t, _ in self.data]
        y = [val for _, val in self.data]
        self.line.set_data(x, y)
        self.txt.set_text(('{:' + self.fmt + '}').format(v) if v is not None else '--')
        try:
            self.canvas.draw_idle()
        except:
            pass

    def reset(self):
        self.data.clear()
        self.start_time = None
        self.line.set_data([], [])
        self.txt.set_text('--')
        try:
            self.canvas.draw_idle()
        except:
            pass

    def set_ylim(self, low, high):
        """运行时更新纵坐标范围"""
        self.ylim = (low, high)
        self.ax.set_ylim(low, high)
        try:
            self.canvas.draw_idle()
        except:
            pass


# ==================== QNX Shell 交互器 ====================

# QNX 连接凭证预设
QNX_CREDS = {
    'default': {'name': '默认配置',    'pwd': 'qR9@Tz#mX6&Lp', 'su_pwd': 'K3$fV8dW^nQ!'},
    'profile2': {'name': '备用配置', 'pwd': 'sv2970188',      'su_pwd': 'Sv@2655888'},
}

class QNXShell:
    """通过 adb shell 控制 busybox telnet 连接 QNX"""
    CONFIG_FILE = 'qnx_config.json'

    def __init__(self, on_output=None):
        self.on_output = on_output
        self.p = None
        self.buf = bytearray()
        self.lock = threading.Lock()
        self.running = False
        self.reader = None

    def _emit(self, text):
        if self.on_output:
            self.on_output(text)

    def start(self):
        global DEVICE_ID
        dev_arg = ['-s', DEVICE_ID] if DEVICE_ID else []
        self.p = subprocess.Popen(
            ['adb'] + dev_arg + ['shell'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        self.running = True
        self.buf = bytearray()
        self.reader = threading.Thread(target=self._read_loop, daemon=True)
        self.reader.start()
        time.sleep(0.5)

    def _read_loop(self):
        while self.running and self.p is not None:
            try:
                d = self.p.stdout.read1(4096)
                if d:
                    with self.lock:
                        self.buf.extend(d)
                    self._emit(d.decode('utf-8', errors='replace'))
                else:
                    time.sleep(0.1)
            except:
                time.sleep(0.2)
            if self.p and self.p.poll() is not None:
                break

    def _get_buf(self):
        with self.lock:
            return bytes(self.buf).decode('utf-8', errors='replace')

    def _wait_for(self, pattern, timeout=30):
        start = time.time()
        while time.time() - start < timeout:
            time.sleep(0.3)
            with self.lock:
                text = bytes(self.buf).decode('utf-8', errors='replace')
            if pattern.lower() in text.lower():
                return True
            if self.p is None or self.p.poll() is not None:
                return False
        return False

    def connect(self, ip, user, pwd, su_pwd):
        self._emit('\n' + '=' * 50 + '\n')
        self._emit('  QNX 自动化登录\n')
        self._emit('=' * 50 + '\n\n')
        self._emit(f'目标: {ip}  用户: {user}\n\n')

        try:
            self.start()
            self._emit('[Step1] adb shell 已启动\n')

            self._emit('[Step2] 发送: busybox telnet ' + ip + '\n')
            self.p.stdin.write(('busybox telnet ' + ip + '\n').encode())
            self.p.stdin.flush()

            ok = self._wait_for('login:', timeout=30)
            if not ok:
                self._emit('[错误] 未收到 login: 提示\n')
                self.close()
                return False
            self._emit('[收到 login: 提示]\n')

            self._emit(f'\n[Step3] 发送账号: {user}\n')
            self.p.stdin.write((user + '\n').encode())
            self.p.stdin.flush()

            ok = self._wait_for('password:', timeout=15)
            if not ok:
                self._emit('[错误] 未收到 Password: 提示\n')
                self.close()
                return False
            self._emit('[收到 Password: 提示]\n')

            self._emit('\n[Step4] 发送 QNX 密码\n')
            self.p.stdin.write((pwd + '\n').encode())
            self.p.stdin.flush()

            ok = self._wait_for('$', timeout=15)
            if not ok:
                self._emit('[错误] 未收到 shell 提示符\n')
                self.close()
                return False
            self._emit('[进入 QNX shell]\n')

            self._emit('\n[Step5] 发送: su root\n')
            self.p.stdin.write(b'su root\n')
            self.p.stdin.flush()

            ok = self._wait_for('password:', timeout=15)
            if not ok:
                self._emit('[错误] 未收到 su Password: 提示\n')
                self.close()
                return False
            self._emit('[收到 su Password: 提示]\n')

            self._emit('\n[Step6] 发送 su 授权密码\n')
            self.p.stdin.write((su_pwd + '\n').encode())
            self.p.stdin.flush()

            ok = self._wait_for('#', timeout=15)
            if not ok:
                self._emit('[错误] 未收到 root # 提示符\n')
                self.close()
                return False

            self._emit('\n' + '=' * 50 + '\n')
            self._emit('  登录成功！已进入 QNX root 模式\n')
            self._emit('=' * 50 + '\n\n')
            return True

        except Exception as e:
            self._emit(f'\n[错误] {e}\n')
            self.close()
            return False

    def send(self, cmd):
        if self.p and self.running:
            self.p.stdin.write((cmd + '\n').encode())
            self.p.stdin.flush()
        else:
            self._emit('[未连接]\n')

    def close(self):
        self.running = False
        if self.p:
            try:
                self.p.stdin.close()
            except: pass
            try:
                self.p.terminate()
            except: pass
            self.p = None

    @classmethod
    def load_config(cls):
        """加载配置"""
        try:
            if os.path.exists(cls.CONFIG_FILE):
                with open(cls.CONFIG_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except:
            pass
        return {'ip': '192.168.8.1', 'user': 'dsv2022', 'pwd': 'qR9@Tz#mX6&Lp', 'su_pwd': 'K3$fV8dW^nQ!', 'profile': 'default'}

    @classmethod
    def save_config(cls, config):
        """保存配置"""
        try:
            with open(cls.CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(config, f, indent=2)
        except:
            pass

# ============ 主程序 ============
class ADBTool:
    def __init__(self):
        self.root = tk.Tk()
        self.root.geometry("1400x850")
        self.root.title("ADB智能工具箱 v14.0.1")
        self.root.configure(bg=COLORS['bg'])

        # 初始化属性
        self.commands = []
        self.favorite_commands = {}
        self.favorite_buttons = {}
        self.threads = []
        self.stop_event = threading.Event()
        self.recording = False
        self.record_process = None
        self.process = None

        # FPS相关
        self.fps = 0.0
        self.fps_counter = 0
        self.fps_stop = False
        self.fps_x, self.fps_y = [0], [0]
        self.last_timestamp = 0
        self.last_VSync = 0
        self.last_janky_count = 0
        self.last_frame_stats_timer = None
        self.fps_thread = None

        # Shell相关
        self.shell_process = None
        self.shell_running = False
        self.stop_generation = False

        # 加载背景图片
        try:
            self.background_image = PhotoImage(file="background_image.png")
        except Exception:
            self.background_image = None

        # 构建UI
        self._build_header()
        self._build_tabs()
        self._build_tab_home()
        self._build_tab_basic()
        self._build_tab_wireless()
        self._build_tab_executor()
        self._build_tab_monkey()
        self._build_tab_fps()
        self._build_tab_qnx()
        self._build_tab_ai()
        self._build_tab_doc()

        self.load_favorites()
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)

    # ─────────────────────────────────────────────
    # 顶部标题栏
    # ─────────────────────────────────────────────
    def _build_header(self):
        bar = tk.Frame(self.root, bg=COLORS['primary'], height=46)
        bar.pack(fill='x', side='top')
        bar.pack_propagate(False)
        tk.Label(bar, text="ADB 智能工具箱", font=('Microsoft YaHei UI', 15, 'bold'),
                 fg=COLORS['text_light'], bg=COLORS['primary']).pack(side='left', padx=20)
        tk.Label(bar, text="v13.2.4  |  作者: 周博文  zbw52001@126.com",
                 font=('Microsoft YaHei UI', 9), fg='#BDC3C7',
                 bg=COLORS['primary']).pack(side='right', padx=20)

    # ─────────────────────────────────────────────
    # 标签页框架
    # ─────────────────────────────────────────────
    def _build_tabs(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill='both', expand=True, padx=8, pady=8)
        for attr, title in [
            ('tab1', '首页'), ('tab2', '基础指令'), ('tab3', '无线&推送'),
            ('tab4', 'ADB执行器'), ('tab5', 'Monkey测试'),
            ('tab6', '性能监控'), ('tab7', 'QNX调试'), ('tab8', '在线AI'),
            ('tab9', '文档转换'),
        ]:
            frame = ttk.Frame(self.notebook, padding="4 4 4 4")
            setattr(self, attr, frame)
            self.notebook.add(frame, text=title)

    # ─────────────────────────────────────────────
    # 首页
    # ─────────────────────────────────────────────
    def _build_tab_home(self):
        tab = self.tab1
        if self.background_image:
            Label(tab, image=self.background_image).place(x=0, y=0, relwidth=1, relheight=1)

        main = tk.Frame(tab)
        main.pack(fill='both', expand=True, padx=12, pady=10)

        # 左侧快捷按钮
        left = tk.LabelFrame(main, text=" 快捷功能 ", font=('Microsoft YaHei UI', 10, 'bold'),
                              fg=COLORS['primary'], bg=COLORS['white'], padx=8, pady=8)
        left.pack(side='left', fill='y', padx=(0, 12))

        btn_defs = [
            ("adb设备",     self.adb),
            ("设备信息",    self.activity),
            ("一键截图",    self.screenShot),
            ("吸顶屏截图",  self.Ceiling_screen),
            ("一键安装",    self.install),
            ("一键授权",    self.empower),
            ("车机重启",    self.adb_reboot),
            ("tcpdump抓包", self.tcpdump),
            ("logcat抓取",  self.locat_capture),
            ("抓取全部日志",self.Android_logs),
            ("清理日志",    self.Clear_log),
            ("切TSP后台",   self.TSP),
        ]
        grid = tk.Frame(left, bg=COLORS['white'])
        grid.pack()
        for i, (txt, cmd) in enumerate(btn_defs):
            r, c = divmod(i, 2)
            StyledButton(grid, text=txt, bg_color=COLORS['primary'],
                         command=cmd, width=12).grid(row=r, column=c, padx=4, pady=4)

        # 右侧命令行
        right = tk.LabelFrame(main, text=" ADB 命令行 ", font=('Microsoft YaHei UI', 10, 'bold'),
                               fg=COLORS['primary'], bg=COLORS['white'], padx=8, pady=8)
        right.pack(side='right', fill='both', expand=True)

        self.command_entry = tk.Entry(right, font=('Consolas', 11), relief='solid', bd=1)
        self.command_entry.pack(fill='x', pady=(0, 6))

        btn_row = tk.Frame(right, bg=COLORS['white'])
        btn_row.pack(fill='x', pady=(0, 6))
        StyledButton(btn_row, text="执行", bg_color=COLORS['success'],
                     command=self.run_adb_command, width=8).pack(side='left', padx=4)
        StyledButton(btn_row, text="停止", bg_color=COLORS['accent'],
                     command=self.stop_adb, width=8).pack(side='left', padx=4)

        self.text_output2 = scrolledtext.ScrolledText(right, font=('Consolas', 10),
                                                       relief='solid', bd=1, height=22)
        self.text_output2.pack(fill='both', expand=True)
        self.command_entry.bind('<Return>', self.handle_return_key)

        # 署名
        sig = ("作者: 周博文\n版本: 13.2.4\n联系: zbw52001@126.com\n"
               "版权所有 (c) 2023 周博文。保留所有权利。")
        tk.Label(right, text=sig, fg='gray', bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 8)).pack(side='bottom', pady=4)

    # ─────────────────────────────────────────────
    # 基础指令页
    # ─────────────────────────────────────────────
    def _build_tab_basic(self):
        tab = self.tab2
        if self.background_image:
            Label(tab, image=self.background_image).place(x=0, y=0, relwidth=1, relheight=1)

        main = tk.Frame(tab)
        main.pack(fill='both', expand=True, padx=12, pady=10)

        # 媒体控制
        f1 = tk.LabelFrame(main, text=" 媒体控制 & 系统功能 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=8, pady=8)
        f1.pack(fill='x', pady=(0, 10))

        media_btns = [
            ("一键投屏",  self.start_scrcpy,       COLORS['primary']),
            ("QFIL",      self.start_QFIL,          COLORS['info']),
            ("下一曲",    self.Next_song,            COLORS['success']),
            ("上一曲",    self.Previous_song,        COLORS['success']),
            ("暂停/播放", self.Pause_playback,       COLORS['warning']),
            ("语音助手",  self.Language_assistance,  COLORS['info']),
            ("工程模式",  self.Engineering_mode,     COLORS['primary_dark']),
            ("车机信息",  self.vin,                  COLORS['primary']),
            ("打开坐标",  self.coordinate,           COLORS['success']),
            ("关闭坐标",  self.coordinate2,          COLORS['accent']),
        ]
        for i, (txt, cmd, clr) in enumerate(media_btns):
            r, c = divmod(i, 5)
            StyledButton(f1, text=txt, bg_color=clr, command=cmd, width=10).grid(
                row=r, column=c, padx=5, pady=5)

        # 录屏
        f2 = tk.LabelFrame(main, text=" 屏幕录制 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['accent'], bg=COLORS['white'], padx=8, pady=8)
        f2.pack(fill='x', pady=(0, 10))

        rec_row = tk.Frame(f2, bg=COLORS['white'])
        rec_row.pack()
        StyledButton(rec_row, text="开始录制", bg_color=COLORS['accent'],
                     command=self.start_record, width=12).pack(side='left', padx=8)
        StyledButton(rec_row, text="停止录制", bg_color=COLORS['gray'],
                     command=self.stop_record, width=12).pack(side='left', padx=8)
        StyledButton(rec_row, text="拉取视频", bg_color=COLORS['info'],
                     command=self.pull_video_file, width=12).pack(side='left', padx=8)

        # 日志输出
        f3 = tk.LabelFrame(main, text=" 执行日志 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=8, pady=8)
        f3.pack(fill='both', expand=True)

        self.output_text_luzhi = scrolledtext.ScrolledText(f3, font=('Consolas', 9),
                                                            relief='solid', bd=1, height=14)
        self.output_text_luzhi.pack(fill='both', expand=True)

    # ─────────────────────────────────────────────
    # 无线&推送页
    # ─────────────────────────────────────────────
    def _build_tab_wireless(self):
        tab = self.tab3
        if self.background_image:
            Label(tab, image=self.background_image).place(x=0, y=0, relwidth=1, relheight=1)

        main = tk.Frame(tab)
        main.pack(fill='both', expand=True, padx=30, pady=20)

        # 无线连接
        f1 = tk.LabelFrame(main, text=" 无线连接 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=12, pady=12)
        f1.pack(fill='x', pady=(0, 16))

        r1 = tk.Frame(f1, bg=COLORS['white'])
        r1.pack(fill='x', pady=4)
        tk.Label(r1, text="设备IP地址:", font=('Microsoft YaHei UI', 10),
                 bg=COLORS['white']).pack(side='left')
        self.ip_entry = tk.Entry(r1, font=('Consolas', 10), width=28, relief='solid', bd=1)
        self.ip_entry.pack(side='left', padx=10)

        r2 = tk.Frame(f1, bg=COLORS['white'])
        r2.pack(fill='x', pady=8)
        StyledButton(r2, text="连接设备", bg_color=COLORS['success'],
                     command=self.connect_to_device, width=12).pack(side='left', padx=6)
        StyledButton(r2, text="断开设备", bg_color=COLORS['accent'],
                     command=self.disconnect_from_device, width=12).pack(side='left', padx=6)

        self.output_text_IP = tk.Text(f1, font=('Consolas', 9), height=3, relief='solid', bd=1)
        self.output_text_IP.pack(fill='x', pady=(6, 0))

        # 文件推送
        f2 = tk.LabelFrame(main, text=" 文件推送 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=12, pady=12)
        f2.pack(fill='x')

        for lbl, attr, default in [
            ("源路径:",  'source_entry',      'C:/adb_push_input/'),
            ("目标路径:", 'destination_entry', '/sdcard/Download/'),
        ]:
            row = tk.Frame(f2, bg=COLORS['white'])
            row.pack(fill='x', pady=4)
            tk.Label(row, text=lbl, font=('Microsoft YaHei UI', 10),
                     bg=COLORS['white'], width=8, anchor='w').pack(side='left')
            e = tk.Entry(row, font=('Consolas', 10), relief='solid', bd=1)
            e.pack(side='left', fill='x', expand=True)
            e.insert(0, default)
            setattr(self, attr, e)

        StyledButton(f2, text="执行 adb push", bg_color=COLORS['primary'],
                     command=self.execute_adb_push, width=16).pack(pady=8)

    # ─────────────────────────────────────────────
    # ADB执行器页
    # ─────────────────────────────────────────────
    def _build_tab_executor(self):
        tab = self.tab4
        if self.background_image:
            Label(tab, image=self.background_image).place(x=0, y=0, relwidth=1, relheight=1)

        main = tk.Frame(tab)
        main.pack(fill='both', expand=True, padx=12, pady=10)

        f1 = tk.LabelFrame(main, text=" ADB 指令配置 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=10, pady=10)
        f1.pack(fill='x', pady=(0, 10))

        # 指令输入
        r1 = tk.Frame(f1, bg=COLORS['white'])
        r1.pack(fill='x', pady=3)
        tk.Label(r1, text="ADB指令:", font=('Microsoft YaHei UI', 10),
                 bg=COLORS['white']).pack(side='left')
        self.entry_command = tk.Entry(r1, font=('Consolas', 10), relief='solid', bd=1)
        self.entry_command.pack(side='left', fill='x', expand=True, padx=8)

        # 参数
        r2 = tk.Frame(f1, bg=COLORS['white'])
        r2.pack(fill='x', pady=3)
        for lbl, attr, default, w in [
            ("循环次数:", 'entry_times', '1', 8),
            ("延时(秒):", 'entry_delay', '1', 8),
        ]:
            tk.Label(r2, text=lbl, font=('Microsoft YaHei UI', 10),
                     bg=COLORS['white']).pack(side='left', padx=(10, 2))
            e = tk.Entry(r2, font=('Consolas', 10), width=w, relief='solid', bd=1)
            e.pack(side='left')
            e.insert(0, default)
            setattr(self, attr, e)

        # 操作按钮
        r3 = tk.Frame(f1, bg=COLORS['white'])
        r3.pack(fill='x', pady=8)
        for txt, cmd, clr in [
            ("添加指令", self.add_command,         COLORS['primary']),
            ("执行全部", self.execute_commands,     COLORS['success']),
            ("保存收藏", self.save_to_favorite,     COLORS['warning']),
            ("取消收藏", self.remove_favorite,      COLORS['accent']),
            ("删除最近", self.delete_last_command,  COLORS['gray']),
            ("清空输出", self.clear_output,         COLORS['gray']),
        ]:
            StyledButton(r3, text=txt, bg_color=clr, command=cmd, width=9).pack(side='left', padx=3)

        # 收藏按钮区
        tk.Label(f1, text="收藏指令:", font=('Microsoft YaHei UI', 9, 'bold'),
                 fg=COLORS['primary'], bg=COLORS['white']).pack(anchor='w', pady=(6, 2))
        self.favorite_buttons_frame = tk.Frame(f1, bg=COLORS['white'])
        self.favorite_buttons_frame.pack(fill='x')

        # 输出
        self.text_output = scrolledtext.ScrolledText(main, font=('Consolas', 9),
                                                      relief='solid', bd=1)
        self.text_output.pack(fill='both', expand=True)

    # ─────────────────────────────────────────────
    # Monkey测试页
    # ─────────────────────────────────────────────
    def _build_tab_monkey(self):
        tab = self.tab5
        main = tk.Frame(tab)
        main.pack(fill='both', expand=True, padx=12, pady=10)

        # 左侧配置
        left = tk.Frame(main)
        left.pack(side='left', fill='y', padx=(0, 10))

        f1 = tk.LabelFrame(left, text=" 测试配置 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=10, pady=10)
        f1.pack(fill='x', pady=(0, 10))

        for lbl, attr, default in [
            ("事件数量:",    'entry_events',            '15000'),
            ("间隔时间(ms):", 'entry_throttle',          '1000'),
            ("指定包名:",    'entry_specified_package',  ''),
            ("关键字搜索:",  'search_entry',             ''),
        ]:
            tk.Label(f1, text=lbl, font=('Microsoft YaHei UI', 9),
                     bg=COLORS['white']).pack(anchor='w')
            e = tk.Entry(f1, font=('Consolas', 9), relief='solid', bd=1)
            e.pack(fill='x', pady=(0, 6))
            e.insert(0, default)
            setattr(self, attr, e)

        for txt, cmd, clr in [
            ("启动 Monkey 测试", self.start_monkey_test, COLORS['success']),
            ("停止 Monkey 测试", self.kill_monkey_test,  COLORS['accent']),
            ("显示所有应用",     self.list_apps,          COLORS['primary']),
            ("搜索应用",         self.list_apps,          COLORS['info']),
        ]:
            StyledButton(f1, text=txt, bg_color=clr, command=cmd, width=16).pack(pady=3)

        # 黑名单
        f2 = tk.LabelFrame(left, text=" 黑名单配置 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['accent'], bg=COLORS['white'], padx=10, pady=10)
        f2.pack(fill='x')

        tk.Label(f2, text="黑名单文件路径:", font=('Microsoft YaHei UI', 9),
                 bg=COLORS['white']).pack(anchor='w')
        self.entry_blacklist = tk.Entry(f2, font=('Consolas', 9), relief='solid', bd=1)
        self.entry_blacklist.pack(fill='x', pady=(0, 6))
        self.entry_blacklist.insert(0, "/data/blacklist.txt")

        tk.Label(f2, text="包名:", font=('Microsoft YaHei UI', 9),
                 bg=COLORS['white']).pack(anchor='w')
        self.entry_blacklist_package = tk.Entry(f2, font=('Consolas', 9), relief='solid', bd=1)
        self.entry_blacklist_package.pack(fill='x', pady=(0, 6))

        bl_row = tk.Frame(f2, bg=COLORS['white'])
        bl_row.pack()
        for txt, cmd, clr in [
            ("添加", self.add_to_blacklist,      COLORS['primary']),
            ("删除", self.remove_from_blacklist, COLORS['accent']),
            ("创建", self.create_blacklist_file, COLORS['info']),
            ("导出", self.export_files,          COLORS['warning']),
        ]:
            StyledButton(bl_row, text=txt, bg_color=clr, command=cmd, width=8).pack(side='left', padx=3)

        # 右侧输出
        right = tk.Frame(main)
        right.pack(side='right', fill='both', expand=True)

        f3 = tk.LabelFrame(right, text=" 输出 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=5, pady=5)
        f3.pack(fill='both', expand=True, pady=(0, 10))
        self.text_monkey_output = scrolledtext.ScrolledText(f3, font=('Consolas', 9), relief='flat')
        self.text_monkey_output.pack(fill='both', expand=True)

        f4 = tk.LabelFrame(right, text=" 黑名单输出 ",
                           font=('Microsoft YaHei UI', 10, 'bold'),
                           fg=COLORS['accent'], bg=COLORS['white'], padx=5, pady=5)
        f4.pack(fill='both', expand=True)
        self.text_blacklist_output = scrolledtext.ScrolledText(f4, font=('Consolas', 9), relief='flat')
        self.text_blacklist_output.pack(fill='both', expand=True)

    # ─────────────────────────────────────────────
    # 帧率测试页
    # ─────────────────────────────────────────────
    # 性能监控页 - FPS/CPU/内存/GPU 2x2 布局
    # ─────────────────────────────────────────────
    def _build_tab_fps(self):
        tab = self.tab6
        main = tk.Frame(tab, bg=COLORS['bg'])
        main.pack(fill='both', expand=True, padx=8, pady=8)

        # 顶部控制栏
        ctrl = tk.Frame(main, bg=COLORS['white'], relief='solid', bd=1)
        ctrl.pack(fill='x', pady=(0, 8))

        tk.Label(ctrl, text="性能监控台", font=('Microsoft YaHei UI', 13, 'bold'),
                 fg=COLORS['primary'], bg=COLORS['white'], pady=8).pack()

        # 平台选择
        plat_row = tk.Frame(ctrl, bg=COLORS['white'])
        plat_row.pack(pady=(4, 0))
        tk.Label(plat_row, text="车辆平台:", font=('Microsoft YaHei UI', 9),
                 bg=COLORS['white']).pack(side='left', padx=(10, 4))
        self.perf_platform = tk.StringVar(value='SA8295')
        plat_combo = ttk.Combobox(plat_row, textvariable=self.perf_platform,
                                   values=['SA8295', 'SA8155', 'RK3588', 'S8838'],
                                   width=10, state='readonly', font=('Microsoft YaHei UI', 9))
        plat_combo.pack(side='left')
        tk.Label(plat_row, text="（当前仅 SA8295 完整支持，其余平台待补充）",
                 font=('Microsoft YaHei UI', 8), fg='#999',
                 bg=COLORS['white']).pack(side='left', padx=6)

        # 应用过滤
        app_row = tk.Frame(ctrl, bg=COLORS['white'])
        app_row.pack(pady=(4, 0))
        self.perf_app_enabled = tk.BooleanVar(value=False)
        self.perf_app_filter = tk.StringVar(value='')

        def _on_app_toggle():
            if self.perf_app_enabled.get():
                self.perf_app_combo.pack(side='left', padx=4)
                # 显示右列（应用监控面板）
                self.app_col.grid(row=0, column=1, sticky='nsew', padx=4, pady=4)
                self.app_col.master.columnconfigure(1, weight=1)
                # 通过 adb shell top 获取前 10 进程名
                threading.Thread(target=self._load_top_processes, daemon=True).start()
            else:
                self.perf_app_combo.pack_forget()
                self.perf_app_filter.set('')
                # 隐藏右列
                self.app_col.grid_forget()
                self.app_col.master.columnconfigure(1, weight=0)

        tk.Checkbutton(app_row, text="应用过滤", variable=self.perf_app_enabled,
                       command=_on_app_toggle, font=('Microsoft YaHei UI', 9),
                       bg=COLORS['white']).pack(side='left', padx=(10, 4))
        self.perf_app_combo = ttk.Combobox(
            app_row, textvariable=self.perf_app_filter,
            values=[], width=50, font=('Microsoft YaHei UI', 9))
        self.perf_app_combo.pack(side='left', padx=4)
        self.perf_app_combo.pack_forget()  # 默认隐藏

        btn_row = tk.Frame(ctrl, bg=COLORS['white'])
        btn_row.pack(pady=8)
        StyledButton(btn_row, text="开始监控", bg_color=COLORS['success'],
                     command=self.start_perf_monitor, width=12).pack(side='left', padx=8)
        StyledButton(btn_row, text="停止监控", bg_color=COLORS['accent'],
                     command=self.stop_perf_monitor, width=12).pack(side='left', padx=8)
        StyledButton(btn_row, text="导出数据", bg_color=COLORS['info'],
                     command=self.export_perf_data, width=12).pack(side='left', padx=8)

        # 状态栏
        status_row = tk.Frame(ctrl, bg=COLORS['white'])
        status_row.pack(pady=4)
        self.lbl_perf_status = tk.Label(status_row, text="状态: 就绪",
                                        font=('Microsoft YaHei UI', 9), bg=COLORS['white'])
        self.lbl_perf_status.pack(side='left', padx=10)
        self.lbl_perf_cnt = tk.Label(status_row, text="采样: 0",
                                     font=('Microsoft YaHei UI', 9), bg=COLORS['white'])
        self.lbl_perf_cnt.pack(side='left', padx=10)
        self.lbl_perf_dur = tk.Label(status_row, text="时长: 00:00:00",
                                     font=('Microsoft YaHei UI', 9), bg=COLORS['white'])
        self.lbl_perf_dur.pack(side='left', padx=10)

        # ── 图表区域（grid 布局，支持动态列）───────────────────────────────
        charts_frame = tk.Frame(main, bg=COLORS['bg'])
        charts_frame.pack(fill='both', expand=True)
        charts_frame.columnconfigure(0, weight=1)  # 左列（CPU/内存/GPU）
        charts_frame.columnconfigure(1, weight=0)  # 右列（应用监控，默认隐藏）
        charts_frame.rowconfigure(0, weight=1)

        # 左列：CPU / 内存 / GPU 竖排
        left_col = tk.Frame(charts_frame, bg=COLORS['bg'])
        left_col.grid(row=0, column=0, sticky='nsew', padx=4, pady=4)

        cpu_frame = tk.LabelFrame(left_col, text=" CPU ", font=('Microsoft YaHei UI', 9, 'bold'),
                                   fg=COLORS['info'], bg=COLORS['white'])
        cpu_frame.pack(fill='both', expand=True, pady=(0, 4))

        mem_frame = tk.LabelFrame(left_col, text=" 可用内存 ", font=('Microsoft YaHei UI', 9, 'bold'),
                                   fg=COLORS['success'], bg=COLORS['white'])
        mem_frame.pack(fill='both', expand=True, pady=4)

        gpu_frame = tk.LabelFrame(left_col, text=" GPU ", font=('Microsoft YaHei UI', 9, 'bold'),
                                   fg=COLORS['primary'], bg=COLORS['white'])
        gpu_frame.pack(fill='both', expand=True, pady=(4, 0))

        # 右列：应用监控面板（初始隐藏）
        self.app_col = tk.Frame(charts_frame, bg=COLORS['bg'])
        # 不 grid，初始隐藏

        app_cpu_frame = tk.LabelFrame(self.app_col, text=" 应用CPU ", font=('Microsoft YaHei UI', 9, 'bold'),
                                        fg=COLORS['accent'], bg=COLORS['white'])
        app_cpu_frame.pack(fill='both', expand=True, pady=(0, 4))

        app_mem_frame = tk.LabelFrame(self.app_col, text=" 应用内存 ", font=('Microsoft YaHei UI', 9, 'bold'),
                                        fg=COLORS['accent'], bg=COLORS['white'])
        app_mem_frame.pack(fill='both', expand=True, pady=4)

        app_gpu_frame = tk.LabelFrame(self.app_col, text=" 应用GPU ", font=('Microsoft YaHei UI', 9, 'bold'),
                                        fg=COLORS['accent'], bg=COLORS['white'])
        app_gpu_frame.pack(fill='both', expand=True, pady=(4, 0))

        # 创建图表（统一创建）
        self.charts = {}
        # 系统监控图表
        self.charts['cpu'] = PerfChart(cpu_frame, 'CPU Usage', 'CPU %', '#3498DB', ylim=(0, 100))
        self.charts['mem'] = PerfChart(mem_frame, 'Available Memory', 'MB', '#27AE60', ylim=(0, 8192))
        self.charts['gpu'] = PerfChart(gpu_frame, 'GPU Usage', 'GPU %', '#2B5797', ylim=(0, 100))
        # 应用监控图表
        self.charts['app_cpu'] = PerfChart(app_cpu_frame, 'App CPU', 'CPU %', '#E74C3C', ylim=(0, 100))
        self.charts['app_mem'] = PerfChart(app_mem_frame, 'App Memory', 'MB', '#9B59B6', ylim=(0, 1000))
        self.charts['app_gpu'] = PerfChart(app_gpu_frame, 'App GPU', 'GPU %', '#F39C12', ylim=(0, 100))
        # 保存应用监控的LabelFrame引用用于更新标题
        self.app_cpu_frame = app_cpu_frame

        # 初始化监控状态
        self.perf_running = False
        self.perf_session = {'samples': [], 'start': None}
        self.perf_queue = Queue()

    # ─────────────────────────────────────────────
    # QNX调试页
    # ─────────────────────────────────────────────
    def _build_tab_qnx(self):
        """QNX 调试页面"""
        tab = self.tab7
        main = tk.Frame(tab, bg=COLORS['bg'])
        main.pack(fill='both', expand=True, padx=8, pady=8)

        # 配置区
        cfg_frame = tk.LabelFrame(main, text=" QNX 连接配置 ",
                                  font=('Microsoft YaHei UI', 10, 'bold'),
                                  fg=COLORS['primary'], bg=COLORS['white'], padx=10, pady=8)
        cfg_frame.pack(fill='x', pady=(0, 8))

        # 加载保存的配置
        qnx_cfg = QNXShell.load_config()

        # 凭证预设选择行
        preset_row = tk.Frame(cfg_frame, bg=COLORS['white'])
        preset_row.pack(fill='x', pady=2)
        tk.Label(preset_row, text="凭证预设:", width=8, bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9)).pack(side='left')
        self.qnx_profile = tk.StringVar(value=qnx_cfg.get('profile', 'default'))
        profile_combo = ttk.Combobox(preset_row, textvariable=self.qnx_profile,
                                      values=list(QNX_CREDS.keys()),
                                      width=10, state='readonly')
        profile_combo.pack(side='left', padx=5)
        profile_combo.bind('<<ComboboxSelected>>', self._on_qnx_profile_change)

        def _apply_profile(profile_key):
            cred = QNX_CREDS.get(profile_key, QNX_CREDS['default'])
            self.qnx_pass.set(cred['pwd'])
            self.qnx_su_pass.set(cred['su_pwd'])

        self._apply_profile = _apply_profile  # 供回调使用

        # 初始化密码字段（优先用配置文件值，否则用预设）
        saved_pwd = qnx_cfg.get('pwd', '')
        saved_su   = qnx_cfg.get('su_pwd', '')
        profile_key = qnx_cfg.get('profile', 'default')
        if saved_pwd and saved_su:
            # 有完整保存，用文件值（用户可能手动改过）
            pass
        else:
            # 用预设填充
            cred = QNX_CREDS.get(profile_key, QNX_CREDS['default'])
            if not saved_pwd: self.qnx_pass.set(cred['pwd'])
            if not saved_su:  self.qnx_su_pass.set(cred['su_pwd'])

        row1 = tk.Frame(cfg_frame, bg=COLORS['white'])
        row1.pack(fill='x', pady=2)
        tk.Label(row1, text="IP地址:", width=8, bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9)).pack(side='left')
        self.qnx_ip = tk.StringVar(value=qnx_cfg.get('ip', '192.168.8.1'))
        tk.Entry(row1, textvariable=self.qnx_ip, width=15,
                 font=('Consolas', 10)).pack(side='left', padx=5)

        tk.Label(row1, text="账号:", width=6, bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9)).pack(side='left')
        self.qnx_user = tk.StringVar(value=qnx_cfg.get('user', 'dsv2022'))
        tk.Entry(row1, textvariable=self.qnx_user, width=12,
                 font=('Consolas', 10)).pack(side='left', padx=5)

        tk.Label(row1, text="密码:", width=6, bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9)).pack(side='left')
        self.qnx_pass = tk.StringVar(value=qnx_cfg.get('pwd', ''))
        tk.Entry(row1, textvariable=self.qnx_pass, width=16, show='*',
                 font=('Consolas', 10)).pack(side='left', padx=5)

        tk.Label(row1, text="su密码:", width=6, bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9)).pack(side='left')
        self.qnx_su_pass = tk.StringVar(value=qnx_cfg.get('su_pwd', ''))
        tk.Entry(row1, textvariable=self.qnx_su_pass, width=16, show='*',
                 font=('Consolas', 10)).pack(side='left', padx=5)

        # 按钮行
        btn_row = tk.Frame(cfg_frame, bg=COLORS['white'])
        btn_row.pack(pady=8)
        StyledButton(btn_row, text="连接QNX", bg_color=COLORS['success'],
                     command=self._qnx_connect, width=12).pack(side='left', padx=6)
        StyledButton(btn_row, text="断开", bg_color=COLORS['accent'],
                     command=self._qnx_disconnect, width=10).pack(side='left', padx=6)
        StyledButton(btn_row, text="保存配置", bg_color=COLORS['info'],
                     command=self._qnx_save_config, width=10).pack(side='left', padx=6)

        self.lbl_qnx_status = tk.Label(btn_row, text="状态: 未连接",
                                       font=('Microsoft YaHei UI', 9), bg=COLORS['white'], fg='#999')
        self.lbl_qnx_status.pack(side='left', padx=15)

        # 提示信息
        info_frame = tk.Frame(main, bg='#e3f2fd', height=24)
        info_frame.pack(fill='x', pady=(0, 6))
        info_frame.pack_propagate(False)
        tk.Label(info_frame, text='通过 adb shell + busybox telnet 连接 QNX，逐条等待式登录',
                 bg='#e3f2fd', fg='#1565c0', font=('Microsoft YaHei UI', 9)).pack(pady=3)

        # 命令输入区
        cmd_frame = tk.Frame(main)
        cmd_frame.pack(fill='x', pady=(0, 6))
        tk.Label(cmd_frame, text="QNX指令:").pack(side='left')
        self.qnx_cmd = tk.StringVar()
        qnx_entry = tk.Entry(cmd_frame, textvariable=self.qnx_cmd,
                             font=('Consolas', 10))
        qnx_entry.pack(side='left', fill='x', expand=True, padx=5)
        qnx_entry.bind('<Return>', lambda e: self._qnx_send())
        tk.Button(cmd_frame, text="发送", bg='#2196F3', fg='white',
                  command=self._qnx_send, width=8, cursor='hand2').pack(side='left', padx=5)

        # 快捷命令按钮
        quick_frame = tk.Frame(main, bg=COLORS['bg'])
        quick_frame.pack(fill='x', pady=(0, 6))
        quick_cmds = [
            ('ls /share', 'ls /share'),
            ('slog2日志', 'cat /share/log/slog2/slog2.log | tail -100'),
            ('GPU利用率', 'cat /sys/class/kgsl/kgsl-3d0/gpubusy'),
            ('进程列表', 'ps -A'),
            ('内存信息', 'cat /proc/meminfo'),
            ('CPU信息', 'cat /proc/cpuinfo'),
        ]
        for txt, cmd in quick_cmds:
            tk.Button(quick_frame, text=txt, bg='#607D8B', fg='white',
                      command=lambda c=cmd: self._qnx_quick_cmd(c),
                      font=('Microsoft YaHei UI', 8), width=10,
                      cursor='hand2').pack(side='left', padx=2)

        # ========== GPU 采集控制按钮 ==========
        gpu_frame = tk.LabelFrame(main, text=" GPU 采集控制 ",
                                  font=('Microsoft YaHei UI', 10, 'bold'),
                                  fg='#e65100', bg='#fff3e0', padx=8, pady=6)
        gpu_frame.pack(fill='x', pady=(0, 6))

        gpu_btn_row = tk.Frame(gpu_frame, bg='#fff3e0')
        gpu_btn_row.pack(fill='x')

        # GPU 使能按钮
        StyledButton(gpu_btn_row, text="GPU使能", bg_color='#FF9800',
                     command=self._gpu_enable, width=10).pack(side='left', padx=4)
        self.lbl_gpu_enable = tk.Label(gpu_btn_row, text="未启用", bg='#fff3e0',
                                       fg='#999', font=('Microsoft YaHei UI', 9))
        self.lbl_gpu_enable.pack(side='left', padx=4)
        # ========== GPU 控制结束 ==========

        # 输出区
        out_frame = tk.Frame(main)
        out_frame.pack(fill='both', expand=True)

        tb = tk.Frame(out_frame, bg='#f0f0f0')
        tb.pack(fill='x', pady=(0, 3))
        tk.Button(tb, text="清空", width=8, command=self._qnx_clear_output).pack(side='left', padx=2)
        tk.Label(tb, text='  QNX Shell 输出', bg='#f0f0f0', fg='#666',
                 font=('Microsoft YaHei UI', 9)).pack(side='left')

        self.qnx_output = scrolledtext.ScrolledText(out_frame, font=('Consolas', 10),
                                                     bg='#1e1e1e', fg='#00ff00',
                                                     insertbackground='white')
        self.qnx_output.pack(fill='both', expand=True)
        self.qnx_output.config(state='disabled')

        # 初始化状态
        self._qnx_shell = None
        self._qnx_connected = False

    def _on_qnx_profile_change(self, event=None):
        """凭证预设切换，自动填充密码"""
        key = self.qnx_profile.get()
        self._apply_profile(key)

    def _qnx_connect(self):
        """连接 QNX"""
        global DEVICE_ID
        DEVICE_ID = _get_device_id()
        if not DEVICE_ID:
            messagebox.showerror('错误', '未检测到设备，请检查 USB 连接')
            return
        self._qnx_output_append('\n正在连接 QNX...\n')
        threading.Thread(target=self._qnx_do_connect, daemon=True).start()

    def _qnx_do_connect(self):
        """执行 QNX 连接"""
        shell = QNXShell(on_output=self._qnx_output_append)
        ok = shell.connect(
            ip=self.qnx_ip.get().strip(),
            user=self.qnx_user.get().strip(),
            pwd=self.qnx_pass.get().strip(),
            su_pwd=self.qnx_su_pass.get().strip()
        )
        self.root.after(0, lambda: self._qnx_done(ok, shell))

    def _qnx_done(self, ok, shell):
        """QNX 连接完成回调"""
        if ok:
            self._qnx_connected = True
            self._qnx_shell = shell
            self.lbl_qnx_status.config(text='状态: 已连接 (root)', fg='#4CAF50')
        else:
            self._qnx_connected = False
            self._qnx_shell = None
            self.lbl_qnx_status.config(text='状态: 连接失败', fg='#e74c3c')
            shell.close()

    def _qnx_disconnect(self):
        """断开 QNX 连接"""
        if self._qnx_shell:
            self._qnx_shell.close()
        self._qnx_connected = False
        self._qnx_shell = None
        self.lbl_qnx_status.config(text='状态: 已断开', fg='#999')
        self._qnx_output_append('\n[已断开连接]\n')

    def _qnx_send(self):
        """发送 QNX 命令"""
        cmd = self.qnx_cmd.get().strip()
        if cmd and self._qnx_connected and self._qnx_shell:
            self._qnx_shell.send(cmd)
            self.qnx_cmd.set('')

    def _qnx_quick_cmd(self, cmd):
        """执行快捷命令"""
        if self._qnx_connected and self._qnx_shell:
            self._qnx_output_append(f'\n> {cmd}\n')
            self._qnx_shell.send(cmd)
        else:
            messagebox.showwarning('提示', '请先连接 QNX')

    def _qnx_clear_output(self):
        """清空输出"""
        self.qnx_output.config(state='normal')
        self.qnx_output.delete('1.0', 'end')
        self.qnx_output.config(state='disabled')

    # ── GPU 采集控制方法 ──
    def _gpu_enable(self):
        """启用 GPU 统计（发送3条QNX指令）"""
        if not self._qnx_connected or not self._qnx_shell:
            messagebox.showwarning('提示', '请先连接 QNX')
            return
        self._qnx_output_append('\n[GPU] 正在启用 GPU 统计...\n')
        cmds = [
            'echo gpu_set_log_level 4 > /dev/kgsl-control',
            'echo gpubusystats 500 > /dev/kgsl-control',
            'echo gpu_per_process_busy 500 > /dev/kgsl-control',
        ]
        for cmd in cmds:
            self._qnx_shell.send(cmd)
            time.sleep(0.3)
        self._gpu_enabled = True
        self.lbl_gpu_enable.config(text='已启用', fg='#4CAF50')
        self._qnx_output_append('[GPU] 3条使能指令已发送\n')

    def _qnx_output_append(self, text):
        """追加输出"""
        def _append():
            self.qnx_output.config(state='normal')
            self.qnx_output.insert('end', text)
            self.qnx_output.see('end')
            self.qnx_output.config(state='disabled')
        try:
            self.root.after(0, _append)
        except:
            pass

    def _qnx_save_config(self):
        """保存 QNX 配置"""
        config = {
            'ip': self.qnx_ip.get().strip(),
            'user': self.qnx_user.get().strip(),
            'pwd': self.qnx_pass.get().strip(),
            'su_pwd': self.qnx_su_pass.get().strip(),
            'profile': self.qnx_profile.get(),
        }
        QNXShell.save_config(config)
        messagebox.showinfo('成功', '配置已保存')

    # ─────────────────────────────────────────────
    # 在线AI页
    # ─────────────────────────────────────────────
    def _build_tab_ai(self):
        tab = self.tab8
        if self.background_image:
            Label(tab, image=self.background_image).place(x=0, y=0, relwidth=1, relheight=1)

        main = tk.Frame(tab)
        main.pack(fill='both', expand=True, padx=20, pady=14)

        f1 = tk.LabelFrame(main, text=" 智谱AI助手 (GLM-4-Flash) ",
                           font=('Microsoft YaHei UI', 11, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=14, pady=14)
        f1.pack(fill='x', pady=(0, 14))

        tk.Label(f1, text="请输入问题：", font=('Microsoft YaHei UI', 10),
                 bg=COLORS['white']).pack(anchor='w')
        self.input_text = tk.Entry(f1, font=('Microsoft YaHei UI', 11), relief='solid', bd=1)
        self.input_text.pack(fill='x', pady=(4, 10))

        btn_row = tk.Frame(f1, bg=COLORS['white'])
        btn_row.pack()
        StyledButton(btn_row, text="生成文本", bg_color=COLORS['success'],
                     command=self.generate_response, width=12).pack(side='left', padx=6)
        StyledButton(btn_row, text="停止生成", bg_color=COLORS['accent'],
                     command=self.stop_generation_process, width=12).pack(side='left', padx=6)
        StyledButton(btn_row, text="清空内容", bg_color=COLORS['gray'],
                     command=self.clear_input2, width=12).pack(side='left', padx=6)

        f2 = tk.LabelFrame(main, text=" AI 回答 ",
                           font=('Microsoft YaHei UI', 11, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=10, pady=10)
        f2.pack(fill='both', expand=True)

        self.output_text = tk.Text(f2, font=('Microsoft YaHei UI', 10),
                                   relief='flat', height=18, wrap=tk.WORD)
        self.output_text.pack(side='left', fill='both', expand=True)
        self.output_text.tag_configure("blue", foreground="blue")
        self.output_text.tag_configure("bold", font=('Microsoft YaHei UI', 10, 'bold'))

        sb = tk.Scrollbar(f2, command=self.output_text.yview)
        sb.pack(side='right', fill='y')
        self.output_text.config(yscrollcommand=sb.set)

        self.input_text.bind("<Return>", self.on_enter_pressed)

    # ─────────────────────────────────────────────
    # 文档转换页
    # ─────────────────────────────────────────────
    def _build_tab_doc(self):
        """文档转换页面：PDF转Word / Word转PDF"""
        tab = self.tab9
        if self.background_image:
            Label(tab, image=self.background_image).place(x=0, y=0, relwidth=1, relheight=1)

        nb = ttk.Notebook(tab)
        nb.pack(fill='both', expand=True, padx=10, pady=10)
        self.sel_imgs = []  # 图片转PDF 图片列表

        # PDF转Word 标签页
        t_pdf = tk.Frame(nb, bg=COLORS['bg'])
        nb.add(t_pdf, text="PDF转Word")
        self._build_pdf2word_tab(t_pdf)

        # Word转PDF 标签页
        t_word = tk.Frame(nb, bg=COLORS['bg'])
        nb.add(t_word, text="Word转PDF")
        self._build_word2pdf_tab(t_word)

        # 图片转PDF 标签页
        t_img = tk.Frame(nb, bg=COLORS['bg'])
        nb.add(t_img, text="图片转PDF")
        self._build_img2pdf_tab(t_img)

    def _build_pdf2word_tab(self, parent):
        """PDF转Word 子页面"""
        main = tk.Frame(parent, bg=COLORS['bg'])
        main.pack(fill='both', expand=True, padx=20, pady=15)
        
        c = tk.LabelFrame(main, text=" PDF转Word ",
                          font=('Microsoft YaHei UI', 10, 'bold'),
                          fg=COLORS['primary'], bg=COLORS['white'], padx=15, pady=12)
        c.pack(fill='both', expand=True)
        
        # 输入文件
        tk.Label(c, text="选择PDF文件：", bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9), anchor='w').pack(fill='x')
        r = tk.Frame(c, bg=COLORS['white'])
        r.pack(fill='x', pady=6)
        self.e_pdf_in = tk.Entry(r, font=('Consolas', 10), relief='solid', bd=1)
        self.e_pdf_in.pack(side='left', fill='x', expand=True, padx=(0, 10))
        StyledButton(r, text="浏览...", bg_color=COLORS['info'],
                     command=self._sel_pdf_file, width=10).pack(side='right')
        
        # 输出位置
        tk.Label(c, text="输出位置：", bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9), anchor='w').pack(fill='x')
        r2 = tk.Frame(c, bg=COLORS['white'])
        r2.pack(fill='x', pady=6)
        self.e_pdf_out = tk.Entry(r2, font=('Consolas', 10), relief='solid', bd=1)
        self.e_pdf_out.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.e_pdf_out.insert(0, os.path.expanduser("~\\Desktop\\output.docx"))
        StyledButton(r2, text="浏览...", bg_color=COLORS['info'],
                     command=self._sel_pdf_out, width=10).pack(side='right')
        
        # 按钮
        bf = tk.Frame(c, bg=COLORS['white'])
        bf.pack(pady=15)
        StyledButton(bf, text="开始转换", bg_color=COLORS['success'],
                     command=self._cv_pdf, width=16).pack(side='left', padx=12)
        StyledButton(bf, text="清空", bg_color=COLORS['gray'],
                     command=self._clr_pdf, width=16).pack(side='left', padx=12)
        
        # 日志
        lf = tk.LabelFrame(c, text=" 日志 ",
                           font=('Microsoft YaHei UI', 9, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=10, pady=8)
        lf.pack(fill='both', expand=True, pady=(12, 0))
        self.l_pdf = scrolledtext.ScrolledText(lf, font=('Consolas', 9),
                                               relief='flat', height=12)
        self.l_pdf.pack(fill='both', expand=True)

    def _build_word2pdf_tab(self, parent):
        """Word转PDF 子页面"""
        main = tk.Frame(parent, bg=COLORS['bg'])
        main.pack(fill='both', expand=True, padx=20, pady=15)
        
        c = tk.LabelFrame(main, text=" Word转PDF ",
                          font=('Microsoft YaHei UI', 10, 'bold'),
                          fg=COLORS['primary'], bg=COLORS['white'], padx=15, pady=12)
        c.pack(fill='both', expand=True)
        
        # 输入文件
        tk.Label(c, text="选择Word文件：", bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9), anchor='w').pack(fill='x')
        r = tk.Frame(c, bg=COLORS['white'])
        r.pack(fill='x', pady=6)
        self.e_word_in = tk.Entry(r, font=('Consolas', 10), relief='solid', bd=1)
        self.e_word_in.pack(side='left', fill='x', expand=True, padx=(0, 10))
        StyledButton(r, text="浏览...", bg_color=COLORS['info'],
                     command=self._sel_word_file, width=10).pack(side='right')
        
        # 输出位置
        tk.Label(c, text="输出位置：", bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9), anchor='w').pack(fill='x')
        r2 = tk.Frame(c, bg=COLORS['white'])
        r2.pack(fill='x', pady=6)
        self.e_word_out = tk.Entry(r2, font=('Consolas', 10), relief='solid', bd=1)
        self.e_word_out.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.e_word_out.insert(0, os.path.expanduser("~\\Desktop\\output.pdf"))
        StyledButton(r2, text="浏览...", bg_color=COLORS['info'],
                     command=self._sel_word_out, width=10).pack(side='right')
        
        # 按钮
        bf = tk.Frame(c, bg=COLORS['white'])
        bf.pack(pady=15)
        StyledButton(bf, text="开始转换", bg_color=COLORS['success'],
                     command=self._cv_word, width=16).pack(side='left', padx=12)
        StyledButton(bf, text="清空", bg_color=COLORS['gray'],
                     command=self._clr_word, width=16).pack(side='left', padx=12)
        
        # 日志
        lf = tk.LabelFrame(c, text=" 日志 ",
                           font=('Microsoft YaHei UI', 9, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=10, pady=8)
        lf.pack(fill='both', expand=True, pady=(12, 0))
        self.l_word = scrolledtext.ScrolledText(lf, font=('Consolas', 9),
                                                relief='flat', height=12)
        self.l_word.pack(fill='both', expand=True)

    # ── PDF转Word 方法 ──
    def _sel_pdf_file(self):
        p = filedialog.askopenfilename(title="选择PDF文件",
                                       filetypes=[("PDF文件", "*.pdf")])
        if p:
            self.e_pdf_in.delete(0, tk.END)
            self.e_pdf_in.insert(0, p)
            self.e_pdf_out.delete(0, tk.END)
            self.e_pdf_out.insert(0, os.path.splitext(p)[0] + ".docx")

    def _sel_pdf_out(self):
        p = filedialog.asksaveasfilename(title="保存Word文件",
                                          defaultextension=".docx",
                                          filetypes=[("Word文档", "*.docx")])
        if p:
            self.e_pdf_out.delete(0, tk.END)
            self.e_pdf_out.insert(0, p)

    def _clr_pdf(self):
        self.e_pdf_in.delete(0, tk.END)
        self.e_pdf_out.delete(0, tk.END)
        self.e_pdf_out.insert(0, os.path.expanduser("~\\Desktop\\output.docx"))
        self.l_pdf.delete('1.0', tk.END)

    def _cv_pdf(self):
        p, o = self.e_pdf_in.get().strip(), self.e_pdf_out.get().strip()
        if not p:
            messagebox.showerror("错误", "请选择PDF文件！")
            return
        if not os.path.exists(p):
            messagebox.showerror("错误", "PDF文件不存在！")
            return
        if not o:
            o = os.path.splitext(p)[0] + ".docx"
        self.l_pdf.delete('1.0', tk.END)
        self.l_pdf.insert(tk.END, "[INFO] 开始转换...\n")
        threading.Thread(target=self._t_pdf, args=(p, o)).start()

    def _t_pdf(self, p, o):
        try:
            from docx import Document
            import fitz
            doc = Document()
            pdf = fitz.open(p)
            page_count = len(pdf)
            self._doc_log("[INFO] 共 " + str(page_count) + " 页，开始提取文本...\n")
            self.root.update()
            for i in range(page_count):
                text = pdf[i].get_text()
                if text.strip():
                    if i > 0:
                        doc.add_page_break()
                    for line in text.split('\n'):
                        if line.strip():
                            doc.add_paragraph(line.strip())
                if (i + 1) % 5 == 0:
                    self._doc_log("[INFO] 已处理 " + str(i + 1) + " 页\n")
                    self.root.update()
            pdf.close()
            doc.save(o)
            self._doc_log("[OK] 转换完成！\n")
            self._doc_log("[OK] 保存位置：" + o + "\n")
            messagebox.showinfo("成功", "PDF已成功转换为Word！\n\n保存位置：" + o)
        except ImportError:
            self._doc_log("[ERROR] 缺少必要的库\n")
            self._doc_log("请运行：pip install python-docx PyMuPDF\n")
            messagebox.showerror("错误", "请安装必要的库：\n\npip install python-docx PyMuPDF")
        except Exception as e:
            err = str(e)
            self._doc_log("[ERROR] " + err + "\n")
            messagebox.showerror("错误", "转换失败：" + err)

    def _doc_log(self, msg):
        """线程安全追加日志到PDF转Word日志区"""
        def _append():
            self.l_pdf.insert(tk.END, msg)
            self.l_pdf.see(tk.END)
        self.root.after(0, _append)

    # ── Word转PDF 方法 ──
    def _sel_word_file(self):
        p = filedialog.askopenfilename(title="选择Word文件",
                                        filetypes=[("Word文件", "*.docx *.doc")])
        if p:
            self.e_word_in.delete(0, tk.END)
            self.e_word_in.insert(0, p)
            self.e_word_out.delete(0, tk.END)
            self.e_word_out.insert(0, os.path.splitext(p)[0] + ".pdf")

    def _sel_word_out(self):
        p = filedialog.asksaveasfilename(title="保存PDF文件",
                                          defaultextension=".pdf",
                                          filetypes=[("PDF文件", "*.pdf")])
        if p:
            self.e_word_out.delete(0, tk.END)
            self.e_word_out.insert(0, p)

    def _clr_word(self):
        self.e_word_in.delete(0, tk.END)
        self.e_word_out.delete(0, tk.END)
        self.e_word_out.insert(0, os.path.expanduser("~\\Desktop\\output.pdf"))
        self.l_word.delete('1.0', tk.END)

    def _cv_word(self):
        p, o = self.e_word_in.get().strip(), self.e_word_out.get().strip()
        if not p:
            messagebox.showerror("错误", "请选择Word文件！")
            return
        if not os.path.exists(p):
            messagebox.showerror("错误", "Word文件不存在！")
            return
        if not o:
            o = os.path.splitext(p)[0] + ".pdf"
        self.l_word.delete('1.0', tk.END)
        self.l_word.insert(tk.END, "[INFO] 开始转换...\n")
        threading.Thread(target=self._t_word, args=(p, o)).start()

    def _t_word(self, p, o):
        try:
            # 方式1: docx2pdf
            try:
                from docx2pdf import convert
                self.l_word.insert(tk.END, "[INFO] 正在转换(docx2pdf)...\n")
                self.root.update()
                convert(p, o)
                self.l_word.insert(tk.END, "[OK] 转换完成！\n[OK] 保存位置：" + o + "\n")
                messagebox.showinfo("成功", "Word已成功转换为PDF！\n\n保存位置：" + o)
                return
            except ImportError:
                pass
            # 方式2: comtypes/pywin32 回退
            try:
                import pythoncom
                pythoncom.CoInitialize()
                from comtypes.client import CreateObject
                self.l_word.insert(tk.END, "[INFO] docx2pdf不可用，尝试comtypes...\n")
                self.root.update()
                w = CreateObject('Word.Application')
                w.Visible = False
                w.DisplayAlerts = False
                d = w.Documents.Open(os.path.abspath(p))
                d.ExportAsFixedFormat(17, os.path.abspath(o))
                d.Close()
                w.Quit()
                pythoncom.CoUninitialize()
                self.l_word.insert(tk.END, "[OK] 转换完成！\n[OK] 保存位置：" + o + "\n")
                messagebox.showinfo("成功", "Word已成功转换为PDF！\n\n保存位置：" + o)
                return
            except ImportError:
                pass
            self.l_word.insert(tk.END, "[ERROR] 请安装：pip install docx2pdf\n")
            messagebox.showerror("错误", "请安装 docx2pdf：\n\npip install docx2pdf")
        except Exception as e:
            err = str(e)
            self.l_word.insert(tk.END, "[ERROR] " + err + "\n")
            messagebox.showerror("错误", "转换失败：" + err)

    # ── 图片转PDF UI ──
    def _build_img2pdf_tab(self, parent):
        """图片转PDF 子页面"""
        main = tk.Frame(parent, bg=COLORS['bg'])
        main.pack(fill='both', expand=True, padx=20, pady=15)

        c = tk.LabelFrame(main, text=" 图片转PDF ",
                          font=('Microsoft YaHei UI', 10, 'bold'),
                          fg=COLORS['primary'], bg=COLORS['white'], padx=15, pady=12)
        c.pack(fill='both', expand=True)

        tk.Label(c, text="已选图片（按顺序合并为PDF）：", bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9, 'bold'), anchor='w').pack(fill='x')

        # 图片列表
        list_frame = tk.Frame(c, bg=COLORS['white'])
        list_frame.pack(fill='both', expand=True, pady=6)
        scroll_y = tk.Scrollbar(list_frame)
        scroll_y.pack(side='right', fill='y')
        self.img_listbox = tk.Listbox(list_frame, font=('Consolas', 9), height=8,
                                       yscrollcommand=scroll_y.set, relief='solid', bd=1)
        self.img_listbox.pack(side='left', fill='both', expand=True)
        scroll_y.config(command=self.img_listbox.yview)

        # 图片操作按钮
        btn_row = tk.Frame(c, bg=COLORS['white'])
        btn_row.pack(fill='x', pady=6)
        StyledButton(btn_row, text="添加图片", bg_color=COLORS['primary'],
                     command=self._add_imgs, width=12).pack(side='left', padx=5)
        StyledButton(btn_row, text="移除选中", bg_color=COLORS['accent'],
                     command=self._rem_img, width=12).pack(side='left', padx=5)
        StyledButton(btn_row, text="清空列表", bg_color=COLORS['gray'],
                     command=self._clr_imgs, width=12).pack(side='left', padx=5)
        StyledButton(btn_row, text="上移", bg_color=COLORS['info'],
                     command=lambda: self._mov_img(-1), width=10).pack(side='left', padx=5)
        StyledButton(btn_row, text="下移", bg_color=COLORS['info'],
                     command=lambda: self._mov_img(1), width=10).pack(side='left', padx=5)

        # 输出位置
        tk.Label(c, text="输出PDF位置：", bg=COLORS['white'],
                 font=('Microsoft YaHei UI', 9), anchor='w').pack(fill='x', pady=(6, 0))
        r2 = tk.Frame(c, bg=COLORS['white'])
        r2.pack(fill='x', pady=5)
        self.e_img_out = tk.Entry(r2, font=('Consolas', 10), relief='solid', bd=1)
        self.e_img_out.pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.e_img_out.insert(0, os.path.expanduser("~\\Desktop\\images.pdf"))
        StyledButton(r2, text="浏览...", bg_color=COLORS['info'],
                     command=self._sel_img_out, width=10).pack(side='right')

        # 转换按钮
        bf = tk.Frame(c, bg=COLORS['white'])
        bf.pack(pady=12)
        StyledButton(bf, text="开始转换", bg_color=COLORS['success'],
                     command=self._cv_imgs, width=14).pack(side='left', padx=10)
        StyledButton(bf, text="清空", bg_color=COLORS['gray'],
                     command=self._clr_img_tab, width=14).pack(side='left', padx=10)

        # 日志
        lf = tk.LabelFrame(c, text=" 日志 ",
                           font=('Microsoft YaHei UI', 9, 'bold'),
                           fg=COLORS['primary'], bg=COLORS['white'], padx=10, pady=8)
        lf.pack(fill='both', expand=True, pady=(10, 0))
        self.l_img = scrolledtext.ScrolledText(lf, font=('Consolas', 9),
                                               relief='flat', height=8)
        self.l_img.pack(fill='both', expand=True)

    # ── 图片转PDF 方法 ──
    def _add_imgs(self):
        paths = filedialog.askopenfilenames(
            title="选择图片",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.tiff *.gif")])
        if paths:
            for p in paths:
                if p not in self.sel_imgs:
                    self.sel_imgs.append(p)
                    self.img_listbox.insert(tk.END, os.path.basename(p))
            self.l_img.delete('1.0', tk.END)
            self.l_img.insert(tk.END, "[INFO] 已添加 " + str(len(self.sel_imgs)) + " 张图片\n")

    def _rem_img(self):
        sel = self.img_listbox.curselection()
        if sel:
            idx = sel[0]
            self.img_listbox.delete(idx)
            self.sel_imgs.pop(idx)
            self.l_img.delete('1.0', tk.END)
            self.l_img.insert(tk.END, "[INFO] 已移除，当前 " + str(len(self.sel_imgs)) + " 张\n")

    def _clr_imgs(self):
        self.sel_imgs = []
        self.img_listbox.delete(0, tk.END)
        self.l_img.delete('1.0', tk.END)
        self.l_img.insert(tk.END, "[INFO] 已清空图片列表\n")

    def _mov_img(self, direction):
        sel = self.img_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        new_idx = idx + direction
        if 0 <= new_idx < len(self.sel_imgs):
            self.sel_imgs[idx], self.sel_imgs[new_idx] = self.sel_imgs[new_idx], self.sel_imgs[idx]
            self.img_listbox.delete(0, tk.END)
            for p in self.sel_imgs:
                self.img_listbox.insert(tk.END, os.path.basename(p))
            self.img_listbox.select_set(new_idx)

    def _sel_img_out(self):
        p = filedialog.asksaveasfilename(title="保存PDF文件",
                                          defaultextension=".pdf",
                                          filetypes=[("PDF文件", "*.pdf")])
        if p:
            self.e_img_out.delete(0, tk.END)
            self.e_img_out.insert(0, p)

    def _clr_img_tab(self):
        self._clr_imgs()
        self.e_img_out.delete(0, tk.END)
        self.e_img_out.insert(0, os.path.expanduser("~\\Desktop\\images.pdf"))

    def _cv_imgs(self):
        if not self.sel_imgs:
            messagebox.showerror("错误", "请先添加图片！")
            return
        o = self.e_img_out.get().strip()
        if not o:
            o = os.path.expanduser("~\\Desktop\\images.pdf")
        self.l_img.delete('1.0', tk.END)
        self.l_img.insert(tk.END, "[INFO] 开始转换...\n")
        threading.Thread(target=self._t_imgs, args=(o,)).start()

    def _t_imgs(self, o):
        try:
            from PIL import Image
            self.l_img.insert(tk.END, "[INFO] 正在处理 " + str(len(self.sel_imgs)) + " 张图片...\n")
            self.root.update()

            images = []
            for i, path in enumerate(self.sel_imgs, 1):
                try:
                    img = Image.open(path)
                    if img.mode == 'RGBA':
                        img = img.convert('RGB')
                    images.append(img)
                    self.l_img.insert(tk.END, "[OK] " + str(i) + ". " + os.path.basename(path) + "\n")
                    if i % 5 == 0:
                        self.root.update()
                except Exception as e:
                    self.l_img.insert(tk.END, "[WARN] " + os.path.basename(path) + " 失败：" + str(e) + "\n")

            if images:
                if len(images) == 1:
                    images[0].save(o, "PDF", resolution=100.0)
                else:
                    images[0].save(o, "PDF", save_all=True, append_images=images[1:], resolution=100.0)
                self.l_img.insert(tk.END, "\n[OK] 转换完成！\n[OK] 保存位置：" + o + "\n")
                messagebox.showinfo("成功", "图片已转换为PDF！\n共 " + str(len(images)) + " 页\n\n" + o)
            else:
                self.l_img.insert(tk.END, "[ERROR] 没有可用的图片\n")
                messagebox.showerror("错误", "没有可用的图片")
        except ImportError:
            self.l_img.insert(tk.END, "[ERROR] 请安装：pip install pillow\n")
            messagebox.showerror("错误", "请安装 Pillow：\n\npip install pillow")
        except Exception as e:
            self.l_img.insert(tk.END, "[ERROR] " + str(e) + "\n")
            messagebox.showerror("错误", "转换失败：" + str(e))

    # ═══════════════════════════════════════════════
    # 以下为全部功能方法（逻辑与原版完全一致）
    # ═══════════════════════════════════════════════

    def _on_closing(self):
        if self.recording:
            self.stop_record()
        if self.perf_running:
            self.stop_perf_monitor()
        self.root.destroy()

    # ── 录屏 ──
    def start_record(self):
        file_name = "demo.mp4"
        command = f"adb shell screenrecord /sdcard/{file_name}"
        self.output_text_luzhi.insert(tk.END, f"开始录制屏幕，文件名：{file_name}\n")
        self.recording = True
        self.stop_event.clear()
        self.process = subprocess.Popen(command)
        self.record_thread = threading.Thread(target=self.monitor_recording)
        self.record_thread.start()

    def monitor_recording(self):
        while self.process.poll() is None and self.recording:
            if self.stop_event.is_set():
                self.recording = False
                self.output_text_luzhi.insert(tk.END, "录制被外部停止\n")
                break
            time.sleep(1)
        if self.recording:
            self.output_text_luzhi.insert(tk.END, "录制完成\n")
            messagebox.showinfo("录制完成", "屏幕录制已完成")

    def stop_record(self):
        if self.recording:
            try:
                self.process.terminate()
                self.process.wait()
                self.recording = False
                self.output_text_luzhi.insert(tk.END, "录制停止\n")
            except Exception as e:
                print(f"录制视频时发生错误：{e}")

    def pull_video_file(self):
        threading.Thread(target=self.pull_video_file2).start()

    def pull_video_file2(self):
        current_time = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_name = f"ZBW_{current_time}.mp4"
        pull_command = f"adb pull /sdcard/demo.mp4 {file_name}"
        self.output_text_luzhi.insert(tk.END, f"开始拉取视频文件：{file_name}\n")
        try:
            process = subprocess.Popen(pull_command, shell=True,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            output, error = process.communicate()
            if error:
                messagebox.showerror("错误", f"拉取失败: {error.decode('utf-8')}")
            else:
                messagebox.showinfo("成功", f"视频文件 {file_name} 已拉取到电脑")
                self.output_text_luzhi.insert(tk.END, f"视频文件 {file_name} 已拉取\n")
        except subprocess.CalledProcessError as e:
            messagebox.showerror("错误", f"拉取失败: {e}")

    # ── 黑名单 ──
    def create_blacklist_file(self):
        blacklist_file = self.entry_blacklist.get()
        try:
            subprocess.run(["adb", "shell", "touch", blacklist_file], check=True)
            subprocess.run(["adb", "shell", "chmod", "666", blacklist_file], check=True)
            messagebox.showinfo("成功", f"黑名单文件已创建: {blacklist_file}")
        except subprocess.CalledProcessError as e:
            messagebox.showerror("错误", f"创建失败: {e}")

    # ── ADB执行器 ──
    def run_commands(self, loop_times, delay):
        for _ in range(loop_times):
            for command in self.commands:
                try:
                    result = subprocess.run(command, encoding='utf-8', shell=True,
                                            text=True, capture_output=True, check=True)
                    self.text_output.insert(tk.END,
                        f"执行指令: {command}\n执行结果:\n{result.stdout}\n\n")
                    time.sleep(delay)
                except subprocess.CalledProcessError as e:
                    self.text_output.insert(tk.END,
                        f"执行指令: {command}\n错误:\n{e.stderr}\n\n")
                    time.sleep(delay)

    def clear_output(self):
        self.text_output.delete('1.0', tk.END)

    def delete_last_command(self):
        if self.commands:
            self.commands.pop()
            self.text_output.insert(tk.END, "最近添加的指令已删除\n\n")
        else:
            messagebox.showinfo("信息", "没有指令可以删除")

    def save_favorites(self):
        with open('favorites.json', 'w') as f:
            json.dump(self.favorite_commands, f)

    def load_favorites(self):
        try:
            with open('favorites.json', 'r') as f:
                favorites = json.load(f)
                self.favorite_commands = favorites
                for name in favorites:
                    if name not in self.favorite_buttons:
                        btn = tk.Button(self.favorite_buttons_frame, text=name,
                                        command=lambda n=name: self.execute_favorite(n))
                        btn.pack(side=tk.LEFT, padx=5, pady=5)
                        self.favorite_buttons[name] = btn
        except FileNotFoundError:
            self.save_favorites()

    def add_command(self):
        command = self.entry_command.get().strip()
        if command:
            self.commands.append(command)
            self.text_output.insert(tk.END, f"指令已添加: {command}\n添加成功\n\n")
        else:
            messagebox.showerror("错误", "ADB指令不能为空")
        self.entry_command.delete(0, tk.END)

    def execute_commands(self):
        self.text_output.delete('1.0', tk.END)
        loop_times = int(self.entry_times.get()) if self.entry_times.get().isdigit() else 1
        delay = float(self.entry_delay.get()) if self.entry_delay.get().isdigit() else 1
        threading.Thread(target=self.run_commands, args=(loop_times, delay)).start()

    def save_to_favorite(self):
        name = simpledialog.askstring("保存收藏", "请输入收藏指令的名称：")
        if name:
            if name in self.favorite_commands:
                messagebox.showerror("错误", "该名称已存在")
                return
            self.favorite_commands[name] = self.commands[:]
            btn = tk.Button(self.favorite_buttons_frame, text=name,
                            command=lambda n=name: self.execute_favorite(n))
            btn.pack(side=tk.LEFT, padx=5, pady=5)
            self.favorite_buttons[name] = btn
            self.save_favorites()
            self.commands = []
            self.text_output.insert(tk.END, f"指令已保存为收藏：{name}\n\n")

    def execute_favorite(self, name):
        if name in self.favorite_commands:
            self.commands = self.favorite_commands[name][:]
            self.execute_commands()
        else:
            messagebox.showerror("错误", "未找到指定的收藏指令")

    def remove_favorite(self):
        name = simpledialog.askstring("取消收藏", "请输入要取消的收藏指令名称：")
        if name:
            if name in self.favorite_commands:
                del self.favorite_commands[name]
                self.text_output.insert(tk.END, f"已取消收藏：{name}\n\n")
                if name in self.favorite_buttons:
                    self.favorite_buttons[name].destroy()
                    del self.favorite_buttons[name]
                self.save_favorites()
            else:
                messagebox.showerror("错误", "未找到指定的收藏指令")

    def execute_adb_push(self):
        source = self.source_entry.get()
        destination = self.destination_entry.get()
        try:
            subprocess.run(["adb", "push", source, destination], check=True)
            messagebox.showinfo("成功", "文件已成功推送！")
        except subprocess.CalledProcessError as e:
            messagebox.showerror("错误", f"命令执行失败: {e}")
        except Exception as e:
            messagebox.showerror("错误", f"发生意外错误: {e}")

    # ── 首页功能 ──
    def adb(self):
        try:
            result = subprocess.check_output(["adb", "devices"], encoding='utf-8')
            self.print_to_text("设备列表：")
            self.print_to_text(result)
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行adb命令出错: {e}")

    def screenShot(self):
        self.print_to_text("温馨提示:截图将保存至Screenshots文件夹")
        try:
            file_name = f"{uuid.uuid4().int}.png"
            subprocess.run("adb shell screencap -p /sdcard/screen.jpg", shell=True, check=True)
            subprocess.run(f"adb pull /sdcard/screen.jpg ./Screenshots/{file_name}", shell=True, check=True)
            self.print_to_text(f"截图已保存为：{file_name}")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行截图命令出错: {e}")

    def Ceiling_screen(self):
        self.print_to_text("温馨提示:截图将保存至ceilingScreen文件夹")
        try:
            file_name = f"{uuid.uuid4().int}.png"
            subprocess.run("adb shell screencap -d 5 -p /sdcard/ceilingScreen.png", shell=True, check=True)
            subprocess.run(f"adb pull sdcard/ceilingScreen.png ./ceilingScreen/{file_name}", shell=True, check=True)
            self.print_to_text(f"截图已保存为：{file_name}")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行截图命令出错: {e}")

    def activity(self):
        try:
            result = subprocess.check_output(
                ["adb", "shell", "dumpsys", "window", "|", "grep", "mCurrentFocus"])
            output = result.decode("utf-8")
            start = output.find("com.")
            end = output.find("/", start)
            if start != -1 and end != -1:
                self.print_to_text(output[start:end])
                # 获取版本号
                pkg = output[start:end]
                ver = subprocess.check_output(["adb", "shell", "dumpsys", "package", pkg, "|", "grep", "versionName"], text=True).strip()
                self.print_to_text(ver if ver else "版本未知")
            else:
                self.print_to_text("无法找到当前活动应用的包名。")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行ADB命令出错: {e}")

    def install(self):
        try:
            for file in os.listdir('./install'):
                if file.endswith('.apk'):
                    subprocess.run(f"adb install -r ./install/{file}", shell=True, check=True)
            self.print_to_text("APKs installed successfully")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"安装APK出错: {e}")
        self.print_to_text("请注意：该功能需要把apk文件放入install文件夹！")

    def empower(self):
        try:
            subprocess.run(["adb", "root"], check=True)
            time.sleep(3)
            subprocess.run(["adb", "remount"], check=True)
            time.sleep(1)
            subprocess.run(["adb", "shell", "setenforce", "0"], check=True)
            self.print_to_text("权限授予成功！！！")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行授权命令出错: {e}")

    def Clear_log(self):
        try:
            subprocess.run(["adb", "logcat", "-c"], check=True)
            self.print_to_text("日志清除完毕！！！")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行日志清除命令出错: {e}")

    def adb_reboot(self):
        try:
            subprocess.run(["adb", "reboot"], check=True)
            self.print_to_text("正在重启中，请稍后......")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行重启命令出错: {e}")

    def Local_semantics(self):
        try:
            subprocess.run(["adb", "shell", "chmod", "-R", "777", "/iflytek/"], check=True)
            time.sleep(2)
            subprocess.run(["adb", "push", "./aiui_nli.cfg",
                            "/iflytek/iflytek/res/SRRes/ResMandarin/emnlu/bin/aiui_nli.cfg"], check=True)
            time.sleep(2)
            result = subprocess.check_output(
                ['adb', 'shell', '"ps -fe|grep com.iflytek.cutefly.speechclient.hmi|grep -v grep| head -n 1"'],
                shell=True).decode('utf-8')
            self.print_to_text(result)
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行本地语义环境配置命令出错: {e}")
        self.print_to_text("注意:如执行该按钮出现报错失败，请先点击一键授权")

    def Local_semantic_export(self):
        try:
            subprocess.run(["adb", "pull",
                            "/iflytek/iflytek/res/SRRes/ResMandarin/emnlu/bin/nli_aiui.log",
                            "./nli_aiui/nli_aiui.log"], check=True)
            self.print_to_text("导出成功！！！")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行本地语义导出命令出错: {e}")

    def tcpdump(self):
        try:
            subprocess.Popen(
                ["adb", "shell", "cd", "data", "&&", "tcpdump", "-i", "vlan4",
                 "-w", "Tcpdump.pcap", "-c", "50000"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.PIPE)
            self.print_to_text("TCP Dump 正在抓取中")
        except Exception as e:
            self.print_to_text(f"执行TCP Dump命令出错: {e}")

    def stop_tcpdump(self):
        try:
            subprocess.run(["adb", "pull", "/data/Tcpdump.pcap", "./tcpdump"], check=True)
            self.print_to_text("已停止抓取！！！")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行停止TCP Dump命令出错: {e}")

    def locat_capture(self):
        try:
            current_date = time.strftime("%Y%m%d%H%M%S", time.localtime())
            subprocess.run(f"adb logcat -t 10000000000 -v time > ./{current_date}.txt",
                           shell=True, check=True)
            self.print_to_text("logcat抓取成功")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行logcat抓取命令出错: {e}")

    def TSP(self):
        try:
            subprocess.run(["adb", "shell", "am", "start", "-n",
                            "com.gac.cloud.app/.app.MainActivity"], check=True)
            self.print_to_text("切TSP环境后台")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行切TSP环境后台命令出错: {e}")

    def Android_logs(self):
        try:
            current_date = time.strftime("%Y%m%d%H%M%S", time.localtime())
            filename = f"android_log_{current_date}"
            subprocess.run(f"adb pull /log/android_log ./{filename}", shell=True, check=True)
            self.print_to_text(f"日志文件已保存为: {filename}")
        except subprocess.CalledProcessError as e:
            self.print_to_text(f"执行抓取全部日志命令出错: {e}")
        self.print_to_text("抓取完成...")

    def print_to_text(self, text):
        self.text_output2.insert(tk.END, text + '\n')
        self.text_output2.see(tk.END)

    # ── 无线连接 ──
    def connect_to_device(self):
        ip_address = self.ip_entry.get().strip()
        if not ip_address:
            messagebox.showerror("错误", "请输入IP地址")
            return
        try:
            subprocess.run(['adb', 'connect', ip_address], check=True)
            self.output_text_IP.insert(tk.END, f"成功连接到设备 {ip_address}\n")
        except subprocess.CalledProcessError as e:
            self.output_text_IP.insert(tk.END, f"连接失败: {e}\n")
        except Exception as e:
            self.output_text_IP.insert(tk.END, f"发生错误: {e}\n")

    def disconnect_from_device(self):
        ip_address = self.ip_entry.get().strip()
        if not ip_address:
            messagebox.showerror("错误", "请输入IP地址")
            return
        try:
            subprocess.run(['adb', 'disconnect', ip_address], check=True)
            self.output_text_IP.insert(tk.END, f"成功断开设备 {ip_address}\n")
        except subprocess.CalledProcessError as e:
            self.output_text_IP.insert(tk.END, f"断开连接失败: {e}\n")
        except Exception as e:
            self.output_text_IP.insert(tk.END, f"发生错误: {e}\n")

    # ── 基础指令 ──
    def Engineering_mode(self):
        try:
            subprocess.run(['adb', 'shell', 'am', 'start', 'com.android.engmode'], check=True)
            self.output_text_luzhi.insert(tk.END, "工程模式已打开\n")
        except subprocess.CalledProcessError:
            self.output_text_luzhi.insert(tk.END, "打开工程模式失败\n")

    def Next_song(self):
        try:
            subprocess.run(['adb', 'shell', 'input', 'keyevent', '87'], check=True)
            self.output_text_luzhi.insert(tk.END, "已切换到下一曲\n")
        except subprocess.CalledProcessError:
            self.output_text_luzhi.insert(tk.END, "切曲失败（请检查adb设备连接情况）\n")

    def Previous_song(self):
        try:
            subprocess.run(['adb', 'shell', 'input', 'keyevent', '88'], check=True)
            self.output_text_luzhi.insert(tk.END, "已切换到上一曲\n")
        except subprocess.CalledProcessError:
            self.output_text_luzhi.insert(tk.END, "切曲失败（请检查adb设备连接情况）\n")

    def Pause_playback(self):
        try:
            subprocess.run(['adb', 'shell', 'input', 'keyevent', '85'], check=True)
            self.output_text_luzhi.insert(tk.END, "已播放/暂停\n")
        except subprocess.CalledProcessError:
            self.output_text_luzhi.insert(tk.END, "播放/暂停失败（请检查adb设备连接情况）\n")

    def Language_assistance(self):
        try:
            subprocess.run(['adb', 'shell', 'am', 'start', '-n',
                            'com.iflytek.cutefly.speechclient.hmi/'
                            'com.iflytek.cutefly.speechclient.hmi.SettingDebugActivity'], check=True)
            self.output_text_luzhi.insert(tk.END, "已打开语助\n")
        except subprocess.CalledProcessError:
            self.output_text_luzhi.insert(tk.END, "语助打开失败（请检查adb设备连接情况）\n")

    def vin(self):
        properties = [
            "ro.oem.product.name", "ro.build.display.id", "sys.vehicle.mcu.version",
            "persist.sys.vehicle.vin", "persist.sys.navi.uid", "persist.sys.navi.uuid",
            "persist.sys.navi.did", "persist.sys.navi.openid", "persist.sys.autofly.web.deploy",
        ]
        self.output_text_luzhi.delete(1.0, tk.END)
        for prop in properties:
            try:
                result = subprocess.check_output(["adb", "shell", "getprop", prop], text=True)
                self.output_text_luzhi.insert(tk.END, f"{prop}: {result}")
            except subprocess.CalledProcessError:
                self.output_text_luzhi.insert(tk.END, f"{prop}: 获取失败\n")

    def coordinate(self):
        try:
            subprocess.run(["adb", "shell", "settings", "put", "system", "pointer_location", "1"], check=True)
            self.output_text_luzhi.insert(tk.END, "坐标已打开\n")
        except subprocess.CalledProcessError:
            self.output_text_luzhi.insert(tk.END, "坐标打开失败（请检查adb设备连接情况）\n")

    def coordinate2(self):
        try:
            subprocess.run(["adb", "shell", "settings", "put", "system", "pointer_location", "0"], check=True)
            self.output_text_luzhi.insert(tk.END, "坐标已关闭\n")
        except subprocess.CalledProcessError:
            self.output_text_luzhi.insert(tk.END, "坐标关闭失败（请检查adb设备连接情况）\n")

    def start_scrcpy(self):
        try:
            threading.Thread(target=self.run_scrcpy).start()
        except Exception as e:
            self.output_text_luzhi.insert(tk.END, f"投屏打开失败: {str(e)}\n")

    def run_scrcpy(self):
        try:
            base_dir = os.path.dirname(sys.argv[0])
            scrcpy_path = os.path.join(base_dir, 'scrcpy-win64-v2.7', 'scrcpy.exe')
            if not self.check_adb_device():
                self.output_text_luzhi.insert(tk.END, "投屏失败：未检测到adb设备\n")
                return
            subprocess.run([scrcpy_path], shell=True)
            self.output_text_luzhi.insert(tk.END, "投屏已打开\n")
        except Exception as e:
            self.output_text_luzhi.insert(tk.END, f"投屏失败: {str(e)}\n")

    def check_adb_device(self):
        try:
            result = subprocess.run(["adb", "devices"], capture_output=True, text=True)
            devices = [l.split("\t")[0] for l in result.stdout.splitlines() if "\tdevice" in l]
            return len(devices) > 0
        except Exception:
            return False

    def start_QFIL(self):
        threading.Thread(target=self.run_QFIL).start()

    def run_QFIL(self):
        base_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        scrcpy_path = os.path.join(base_dir, 'Qualcomm', 'QPST', 'bin', 'QFIL.exe')
        subprocess.run([scrcpy_path], shell=True)

    # ── Monkey ──
    def add_to_blacklist(self):
        package_name = self.entry_blacklist_package.get().strip()
        if package_name:
            blacklist_file = self.entry_blacklist.get()
            try:
                subprocess.run(['adb', 'shell', 'echo', f'"{package_name}"', '>>', blacklist_file],
                               encoding='utf-8', check=True)
                self.text_blacklist_output.insert(tk.END, f"{package_name} 已添加到黑名单。\n")
                messagebox.showinfo("成功", f"{package_name} 已添加到黑名单。")
            except subprocess.CalledProcessError as e:
                messagebox.showerror("错误", f"添加到黑名单失败: {e}")
        else:
            messagebox.showerror("错误", "包名不能为空")

    def remove_from_blacklist(self):
        package_name = self.entry_blacklist_package.get().strip()
        if package_name:
            blacklist_file = self.entry_blacklist.get()
            try:
                subprocess.run(["adb", "shell", "rm", blacklist_file], encoding='utf-8', check=True)
                self.text_blacklist_output.insert(tk.END, f"{blacklist_file} 已删除。\n")
                messagebox.showinfo("成功", f"{blacklist_file} 已删除。请重新创建并添加黑名单包名。")
            except subprocess.CalledProcessError as e:
                messagebox.showerror("错误", f"删除黑名单文件失败: {e}")
        else:
            messagebox.showerror("错误", "包名不能为空")

    def start_monkey_test(self):
        blacklist_file = self.entry_blacklist.get()
        event_count = self.entry_events.get()
        throttle = self.entry_throttle.get()
        specified_package = self.entry_specified_package.get().strip()
        log_file = "./Monkeylog.txt"
        if specified_package:
            command = (f"adb shell monkey -p {specified_package} "
                       f"--throttle {throttle} -v -v {event_count} > {log_file}")
        else:
            command = (f"adb shell monkey --pkg-blacklist-file {blacklist_file} "
                       f"--throttle {throttle} -v -v {event_count} > {log_file}")
        self.text_monkey_output.delete('1.0', tk.END)
        threading.Thread(target=self.run_monkey_command, args=(command,)).start()

    def run_monkey_command(self, command):
        try:
            result = subprocess.run(command, encoding='utf-8', shell=True,
                                    capture_output=True, text=True, check=True)
            self.text_monkey_output.insert(tk.END,
                f"执行指令: {command}\n执行结果:\n{result.stdout}\n\n")
        except subprocess.CalledProcessError as e:
            self.text_monkey_output.insert(tk.END,
                f"执行指令: {command}\n错误:\n{e.stderr}\n\n")
        except Exception as e:
            self.text_monkey_output.insert(tk.END, f"发生意外错误: {e}\n\n")

    def list_apps(self):
        self.text_monkey_output.delete('1.0', tk.END)
        search_keyword = self.search_entry.get().strip()
        try:
            result = subprocess.run("adb shell pm list packages", shell=True,
                                    capture_output=True, text=True, check=True)
            app_list = result.stdout.strip()
            if app_list:
                for app in app_list.splitlines():
                    if not search_keyword or search_keyword in app:
                        self.text_monkey_output.insert(tk.END, f"{app}\n")
            else:
                self.text_monkey_output.insert(tk.END, "没有找到应用包名。\n")
        except subprocess.CalledProcessError as e:
            messagebox.showerror("错误", f"命令执行失败: {e.stderr}")
        except Exception as e:
            messagebox.showerror("错误", f"发生意外错误: {e}")

    def kill_monkey_test(self):
        try:
            subprocess.run(["adb", "shell", "kill", "-9", "$(pgrep monkey)"], check=True)
            messagebox.showinfo("成功", "Monkey 测试已停止。")
        except subprocess.CalledProcessError as e:
            messagebox.showerror("错误", f"停止 Monkey 测试失败: {e}")

    def export_files(self):
        try:
            subprocess.run(["adb", "pull", "/data/anr", "./anr"], check=True)
            subprocess.run(["adb", "pull", "/data/system/dropbox", "./dropbox"], check=True)
            messagebox.showinfo("成功", "ANR 和 Dropbox 文件已成功导出到本地目录。")
        except subprocess.CalledProcessError as e:
            messagebox.showerror("错误", f"导出文件失败: {e}")

    # ── 应用过滤 ──
    def _load_top_processes(self):
        """从 adb shell top 提取前 10 应用进程名，填入下拉框"""
        try:
            # 使用 top -b -n 1 获取进程列表
            result = subprocess.check_output(
                'adb shell "top -b -n 1"',
                shell=True, text=True, timeout=10
            )
            lines = result.strip().splitlines()
            # 从第 6 行开始是进程数据
            names = []
            seen = set()
            # 要过滤的系统命令（包含空格的）
            skip_patterns = ('logcat', 'sleep', 'top', 'sh -c', 'awk', 'grep', 'tail', 'head', 'sed')
            for line in lines[5:]:
                parts = line.split()
                if len(parts) < 12:
                    continue
                # 进程名从第12列开始（可能有空格），且第12列之后不能有其他列
                if len(parts) > 13:
                    continue
                name = ' '.join(parts[12:])
                # 过滤掉内核线程（以 [ 开头）
                if name.startswith('['):
                    continue
                # 过滤掉系统命令
                if any(name == p or name.startswith(p + ' ') for p in skip_patterns):
                    continue
                if name in seen:
                    continue
                seen.add(name)
                names.append(name)
                if len(names) >= 15:
                    break
            vals = names if names else ['无数据']
            self.root.after(0, lambda v=vals: self.perf_app_combo.config(values=v))
        except Exception:
            self.root.after(0, lambda: self.perf_app_combo.config(values=['获取失败']))

    def _get_app_stats(self):
        """采集当前选中进程的 CPU、内存、GPU 占用，返回 (cpu, mem, gpu, pid)，同时保存原始 top 数据"""
        app_name = self.perf_app_filter.get().strip()
        if not app_name:
            return None, None, None, None
        ts_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        try:
            # 获取原始 top 数据
            out = subprocess.check_output(
                'adb shell "top -b -n 1"',
                shell=True, text=True, timeout=5
            )
            # 保存原始 top 数据
            f = getattr(self, '_perf_csv_top_raw', None)
            if f and f[1]:
                try:
                    f[1].write(f'{ts_str},{out.strip().replace(",", ";")}\n')
                    f[1].flush()
                except Exception:
                    pass
            # 提取目标进程数据
            lines = [l for l in out.strip().splitlines() if app_name in l]
            if not lines:
                return None, None, None, None
            parts = lines[0].split()
            # top 输出格式：PID USER PR NI VIRT RES SHR S[%CPU]%SCPU %MEM TIME+ ARGS
            # 索引：      0   1   2  3   4   5   6 7   8     9   10   11+ ...
            if len(parts) < 11:
                return None, None, None, None
            pid = parts[0]
            cpu = parts[8]  # %CPU，无百分号
            mem = parts[10]  # %MEM，无百分号
            # 尝试获取GPU（通过dumpsys gfxinfo）
            gpu = None
            try:
                gfx_out = subprocess.check_output(
                    f'adb shell "dumpsys gfxinfo {app_name} | grep -i gpu | head -1"',
                    shell=True, text=True, timeout=3
                )
                import re
                m = re.search(r'(\d+(?:\.\d+)?)%', gfx_out)
                if m:
                    gpu = m.group(1)
            except Exception:
                pass
            return cpu, mem, gpu, pid
        except Exception:
            return None, None, None, None

    def _update_app_label(self, name, cpu, mem, gpu, pid, ts):
        """更新应用监控图表"""
        # 更新图表
        if cpu is not None:
            self.charts['app_cpu'].update(float(cpu))
        if mem is not None:
            self.charts['app_mem'].update(float(mem))
        if gpu is not None:
            self.charts['app_gpu'].update(float(gpu))
        # 更新图表标题显示进程名和PID
        if name and pid:
            self.app_cpu_frame.config(text=f" 应用CPU [{name}|PID:{pid}] ")

    def _save_qnx_slog2(self):
        """保存 QNX slog2 日志到 CSV"""
        ts_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        try:
            dev_arg = ['-s', DEVICE_ID] if DEVICE_ID else []
            p = subprocess.Popen(
                ['adb'] + dev_arg + ['shell', '/vendor/bin/busybox', 'tail', '-c', '8192',
                 '/share/log/slog2/slog2.log'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            out_bytes, _ = p.communicate(timeout=10)
            text = out_bytes.decode('utf-8', errors='replace')
            f = getattr(self, '_perf_csv_qnx_slog2', None)
            if f and f[1]:
                try:
                    lines = [l for l in text.split('\n') if l and '\x00' not in l]
                    for line in lines[-20:]:
                        f[1].write(f'{ts_str},{line.replace(",", ";")}\n')
                    f[1].flush()
                except Exception:
                    pass
        except Exception:
            pass

    # ── 性能监控 ──
    def _get_platform(self):
        """根据所选平台分发采集函数，返回 (fps_fn, cpu-fn, mem-fn, gpu-fn)"""
        platform = self.perf_platform.get()
        if platform == 'SA8295':
            return _get_fps, _get_cpu, _get_mem, _get_gpu
        elif platform == 'SA8155':
            # TODO: SA8155 采集逻辑
            return _get_fps, _get_cpu, _get_mem, _get_gpu
        elif platform == 'RK3588':
            # TODO: RK3588 采集逻辑
            return _get_fps, _get_cpu, _get_mem, _get_gpu
        elif platform == 'S8838':
            # TODO: S8838 采集逻辑
            return _get_fps, _get_cpu, _get_mem, _get_gpu
        else:
            return _get_fps, _get_cpu, _get_mem, _get_gpu

    def _perf_write_row(self, metric_key, ts_str, value):
        """线程安全写入单条记录到 CSV"""
        f = getattr(self, f'_perf_csv_{metric_key}', None)
        if f and f[1]:
            try:
                f[1].write(f'{ts_str},{value if value is not None else ""}\n')
                f[1].flush()
            except Exception:
                pass

    def start_perf_monitor(self):
        """启动性能监控（四个独立线程）"""
        global DEVICE_ID, _perf_state
        DEVICE_ID = _get_device_id()
        if not DEVICE_ID:
            messagebox.showwarning('提示', '请先连接设备！')
            return
        if self.perf_running:
            return

        # 重置状态
        _perf_state = {
            'cpu': {'last_total': 0, 'last_idle': 0, 'initialized': False, 'value': None},
            'mem': {'value': None},
            'gpu': {'last_busy': 0, 'last_total': 0, 'initialized': False, 'value': None},
            'app': {'value': None}
        }

        for chart in self.charts.values():
            chart.reset()

        # 动态设置内存图表纵坐标（根据设备总内存）
        total_mem = _get_total_mem()
        if total_mem:
            self.charts['mem'].set_ylim(0, total_mem)

        # ── 创建会话文件夹 ──
        session_ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        script_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        session_dir = os.path.join(script_dir, f'log_{session_ts}')
        try:
            os.makedirs(session_dir, exist_ok=True)
        except Exception as e:
            messagebox.showerror('错误', f'无法创建日志目录：{e}')
            return

        self._perf_session_dir = session_dir
        self._perf_session_ts = session_ts

        # ── 打开各指标 CSV 文件 ──
        for k in ('cpu', 'mem', 'gpu', 'app', 'top_raw', 'qnx_slog2'):
            fpath = os.path.join(session_dir, f'{k}.csv')
            try:
                f = open(fpath, 'w', encoding='utf-8')
                f.write('timestamp,value\n')
                f.flush()
                setattr(self, f'_perf_csv_{k}', (fpath, f))
            except Exception as e:
                messagebox.showerror('错误', f'无法创建 {k}.csv：{e}')
                return

        self.perf_session = {'samples': [], 'start': time.time()}
        self.perf_running = True

        # 四个线程回调：更新 _perf_state + 刷新 UI + 写入 CSV
        def make_callback(metric_key):
            def callback(value):
                if not self.perf_running:
                    return
                _perf_state[metric_key]['value'] = value
                _perf_state[metric_key]['ts'] = time.time()
                if metric_key != 'app':  # app 不画图，只更新标签
                    self.root.after(0, lambda k=metric_key, v=value: self.charts[k].update(v))
                self.root.after(0, self._update_perf_cnt)
                # 写入原始数据
                ts_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                self.root.after(0, lambda k=metric_key, t=ts_str, v=value: self._perf_write_row(k, t, v))
                # GPU 监控时同时保存 slog2 日志
                if metric_key == 'gpu':
                    self.root.after(0, self._save_qnx_slog2)
            return callback

        def make_app_callback():
            """应用监控回调：采集进程 CPU/内存/GPU，更新图表"""
            def callback(_):
                if not self.perf_running:
                    return
                cpu, mem, gpu, pid = self._get_app_stats()
                app_name = self.perf_app_filter.get().strip()
                _perf_state['app']['value'] = f'{cpu}|{mem}|{gpu}|{pid}'
                _perf_state['app']['ts'] = time.time()
                ts_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                self.root.after(0, lambda c=cpu, m=mem, g=gpu, p=pid, n=app_name, t=ts_str:
                    self._update_app_label(n, c, m, g, p, t))
                self.root.after(0, lambda c=cpu, m=mem, g=gpu, p=pid, t=ts_str:
                    self._perf_write_row('app', t, f'{c or "-"},{m or "-"},{g or "-"},{p or "-"}'))
            return callback

        # 按平台获取采集函数
        _, get_cpu_fn, get_mem_fn, get_gpu_fn = self._get_platform()

        # 创建并启动独立监控线程
        self.perf_threads = {
            'cpu': CPUMonitorThread(interval=2.0,  callback=make_callback('cpu'), collect_fn=get_cpu_fn),
            'mem': MemMonitorThread(interval=2.0,  callback=make_callback('mem'), collect_fn=get_mem_fn),
            'gpu': GPUMonitorThread(interval=1.0,  callback=make_callback('gpu'), collect_fn=get_gpu_fn),
        }

        # 应用监控线程（独立定时轮询，间隔 3s）
        if self.perf_app_enabled.get() and self.perf_app_filter.get().strip():
            self.perf_threads['app'] = _AppMonitorThread(
                interval=3.0, callback=make_app_callback()
            )

        for t in self.perf_threads.values():
            t.start()

        # 统一快照：每 2 秒采集一轮完整数据
        def _snapshot():
            if not self.perf_running:
                return
            ts = datetime.now().strftime('%H:%M:%S')
            sample = {'ts': ts}
            for k in ('cpu', 'mem', 'gpu', 'app'):
                sample[k] = _perf_state.get(k, {}).get('value')
            self.perf_session['samples'].append(sample)
            self.root.after(2000, _snapshot)

        self.root.after(2000, _snapshot)
        self.lbl_perf_status.config(text=f"状态: 监控中...  [{session_ts}]")
        self._update_perf_dur()

    def stop_perf_monitor(self):
        """停止性能监控（停止所有独立线程 + 关闭 CSV 文件）"""
        if not self.perf_running:
            return
        self.perf_running = False

        # 停止所有监控线程
        for t in self.perf_threads.values():
            t.stop()

        # 关闭所有 CSV 文件
        for k in ('cpu', 'mem', 'gpu', 'app', 'top_raw', 'qnx_slog2'):
            attr = f'_perf_csv_{k}'
            if hasattr(self, attr):
                fpath, f = getattr(self, attr)
                try:
                    f.close()
                except Exception:
                    pass
                delattr(self, attr)

        self.lbl_perf_status.config(text=f"状态: 已停止")
        session_dir = getattr(self, '_perf_session_dir', '')
        if session_dir:
            messagebox.showinfo('保存完成', f'原始数据已保存至：\n{session_dir}')

    def _flush_perf_queue(self):
        """刷新图表队列"""
        try:
            while True:
                k, v = self.perf_queue.get_nowait()
                if k in self.charts:
                    self.root.after_idle(lambda k=k, v=v: self.charts[k].update(v))
        except:
            pass

    def _update_perf_cnt(self):
        """更新采样计数"""
        cnt = len(self.perf_session['samples'])
        self.lbl_perf_cnt.config(text=f"采样: {cnt}")

    def _update_perf_dur(self):
        """更新时长显示"""
        if not self.perf_running:
            return
        e = int(time.time() - self.perf_session['start'])
        h, r = divmod(e, 3600)
        m, s = divmod(r, 60)
        self.lbl_perf_dur.config(text=f"时长: {h:02d}:{m:02d}:{s:02d}")
        self.root.after(1000, self._update_perf_dur)

    def export_perf_data(self):
        """导出性能数据"""
        if not self.perf_session or not self.perf_session['samples']:
            messagebox.showwarning('提示', '无数据！')
            return
        fp = filedialog.asksaveasfilename(
            title='导出性能数据',
            defaultextension='.csv',
            filetypes=[('CSV', '*.csv')]
        )
        if fp:
            import csv
            with open(fp, 'w', newline='', encoding='utf-8') as f:
                w = csv.DictWriter(f, fieldnames=['ts', 'fps', 'cpu', 'mem', 'gpu'])
                w.writeheader()
                for s in self.perf_session['samples']:
                    w.writerow({k: s.get(k, '') for k in w.fieldnames})
            messagebox.showinfo('成功', f'已导出:\\n{fp}')

    # ── AI ──
    def call_zhipu_api(self, prompt):
        headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
        data = {"model": "GLM-4-Flash",
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 1000, "temperature": 0.7}
        try:
            response = requests.post(API_URL, headers=headers, data=json.dumps(data))
            if response.status_code == 200:
                result = response.json()
                return result.get("choices", [{}])[0].get("message", {}).get("content", "No response")
            else:
                return f"Error: {response.status_code} - {response.text}"
        except requests.exceptions.RequestException as e:
            return f"Network Error: {e}"

    def print_text_gradually(self, text, index=0):
        if index < len(text) and not self.stop_generation:
            self.output_text.insert(tk.END, text[index], "blue")
            self.output_text.see(tk.END)
            self.root.after(50, lambda: self.print_text_gradually(text, index + 1))
        else:
            self.stop_generation = False

    def generate_response(self, event=None):
        user_input = self.input_text.get().strip()
        if not user_input:
            messagebox.showwarning("警告", "请输入问题！")
            return
        self.output_text.insert(tk.END, "\n" + "=" * 80 + "\n", "bold")
        self.output_text.insert(tk.END, f"你的问题：\n{user_input}\n\nAI的回答：\n", "bold")
        self.root.update()
        response = self.call_zhipu_api(user_input)
        self.print_text_gradually(response)

    def clear_input2(self):
        self.output_text.delete("1.0", tk.END)

    def on_enter_pressed(self, event):
        self.generate_response()

    def stop_generation_process(self):
        self.stop_generation = True

    def show_about(self):
        w = tk.Toplevel(self.root)
        w.title("关于")
        w.geometry("400x200")
        tk.Label(w, text="作者: 周博文\n版本: 13.2.4\n联系: zbw52001@126.com\n版权所有 (c) 2023",
                 justify=tk.LEFT).pack(pady=20)
        tk.Button(w, text="关闭", command=w.destroy).pack(pady=10)

    # ── 命令行 ──
    def handle_return_key(self, event):
        if self.shell_running:
            self.send_shell_command()
        else:
            self.run_adb_command(event)

    def run_adb_command(self, event=None):
        command = self.command_entry.get().strip()
        if not command:
            return
        if command == "adb shell":
            self.start_shell()
        else:
            self.execute_single_command(command)
        self.command_entry.delete(0, tk.END)

    def start_shell(self):
        if self.shell_running:
            return
        self.shell_process = subprocess.Popen(
            "adb shell", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1, shell=False)
        self.shell_running = True
        self.shell_process.stdin.write("$\n")
        self.shell_process.stdin.flush()
        threading.Thread(target=self.read_shell_output).start()

    def read_shell_output(self):
        while self.shell_running and self.shell_process:
            line = self.shell_process.stdout.readline()
            if not line:
                break
            self.append_text(line.rstrip('\n'))
        self.shell_running = False

    def send_shell_command(self):
        command = self.command_entry.get().strip()
        if not command:
            return
        self.shell_process.stdin.write(command + "\n")
        self.shell_process.stdin.flush()
        if command.lower() == "exit":
            self.stop_shell()
        self.command_entry.delete(0, tk.END)

    def stop_shell(self):
        if not self.shell_running:
            return
        self.shell_process.stdin.close()
        self.shell_process.wait()
        self.shell_running = False

    def execute_single_command(self, command):
        def thread_target():
            try:
                process = subprocess.Popen(command, shell=True, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, text=True, bufsize=1)
                while True:
                    line = process.stdout.readline()
                    if not line:
                        break
                    self.root.after(0, self.append_text, line.rstrip('\n'))
                process.wait()
            except Exception as e:
                self.root.after(0, self.append_text, f"Error: {e}")
        threading.Thread(target=thread_target).start()

    def stop_adb(self):
        try:
            subprocess.run(['adb', 'kill-server'], check=True)
            self.text_output2.insert(tk.END, "adb已中断\n")
        except subprocess.CalledProcessError:
            self.text_output2.insert(tk.END, "adb已中断\n")

    def append_text(self, text):
        self.text_output2.insert(tk.END, text + '\n')
        self.text_output2.see(tk.END)


# 启动
adb_tool = ADBTool()
adb_tool.root.mainloop()
