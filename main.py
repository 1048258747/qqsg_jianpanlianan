# -*- coding: utf-8 -*-
"""
QQ三国键盘连按工具 - 主程序

功能：
- 自动锁定QQ三国游戏窗口
- 支持自定义按键序列和按键盘间隔
- 模拟物理按键操作
- 支持系统托盘隐藏
- 图像识别与流程编辑器
"""

import threading
import time
import random
import re
import sys
import os
import json
import html
import copy
import traceback
import ctypes
import subprocess
import tempfile
import base64
import urllib.request
import webbrowser
from ctypes import wintypes, windll

import cv2
import numpy as np
import pyautogui
from PIL import Image, ImageDraw

from PySide6.QtCore import (Qt, QTimer, QObject, Signal, QSize, QEvent, QPoint,
                            QPropertyAnimation, QEasingCurve)
from PySide6.QtGui import QFont, QIcon, QPixmap, QColor, QTextCursor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QLineEdit,
    QComboBox, QCheckBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QVBoxLayout, QHBoxLayout, QGridLayout, QScrollArea,
    QTextEdit, QDialog, QMessageBox, QFileDialog, QButtonGroup, QSizePolicy,
    QStackedWidget, QSplitter, QGraphicsDropShadowEffect, QGraphicsOpacityEffect,
    QListWidget, QPlainTextEdit,
)

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.1

try:
    import pystray
    TRAY_AVAILABLE = True
except ImportError:
    TRAY_AVAILABLE = False
    print("警告: 未安装pystray，系统托盘功能不可用")


def resource_path(rel):
    """返回资源文件的绝对路径，兼容 PyInstaller 打包后的临时目录"""
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


VERSION = "1.3.0"

REPO_SLUG = "1048258747/qqsg_jianpanlianan"
RELEASES_PAGE = f"https://github.com/{REPO_SLUG}/releases/latest"
# 依次尝试多个源，取版本号最高的那份；国内访问 GitHub raw 不稳定，优先用 API 与 jsDelivr 镜像
UPDATE_MANIFEST_URLS = [
    f"https://api.github.com/repos/{REPO_SLUG}/contents/version.json",
    f"https://gcore.jsdelivr.net/gh/{REPO_SLUG}@main/version.json",
    f"https://fastly.jsdelivr.net/gh/{REPO_SLUG}@main/version.json",
]


def parse_manifest(raw_bytes):
    """解析更新清单，兼容 GitHub API contents 接口的 base64 包装格式"""
    data = json.loads(raw_bytes.decode('utf-8'))
    if isinstance(data, dict) and data.get('encoding') == 'base64' and data.get('content'):
        data = json.loads(base64.b64decode(data['content']).decode('utf-8'))
    return data


def parse_version(text):
    """把 '1.2.3' 这类版本号转成可比较的元组"""
    nums = re.findall(r'\d+', str(text))
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


def app_dir():
    """程序所在目录：打包后为 exe 所在目录，源码运行为脚本目录"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = app_dir()
TEMPLATES_DIR = os.path.join(APP_DIR, 'templates')
FLOWS_DIR = os.path.join(APP_DIR, 'flows')
CONFIG_PATH = os.path.join(APP_DIR, 'config.json')
IMAGE_EXTS = ('.png', '.jpg', '.jpeg', '.bmp')


def resolve_template_path(path):
    """解析模板图片路径：相对路径按 templates 目录解析，绝对路径原样返回"""
    if not path:
        return ''
    path = os.path.expandvars(os.path.expanduser(str(path)))
    if os.path.isabs(path):
        return path
    return os.path.join(TEMPLATES_DIR, path)


def list_template_images():
    """列出 templates 目录下可用的图片文件名"""
    try:
        names = [n for n in os.listdir(TEMPLATES_DIR) if n.lower().endswith(IMAGE_EXTS)]
    except OSError:
        return []
    return sorted(names, key=str.lower)


def load_config():
    """读取本地配置，损坏或不存在时返回空配置"""
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config(data):
    """保存本地配置，失败时返回 False（不影响主流程）"""
    try:
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


# ==================== 后台窗口截图与后台输入（Win32 公开接口） ====================
# 仅使用 PrintWindow / PostMessage 等系统公开接口：
# 不读取游戏内存、不注入进程、不安装钩子，也不改动游戏文件。

_bg_user32 = ctypes.WinDLL('user32', use_last_error=True)
_bg_gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)

_bg_user32.GetDC.argtypes = [wintypes.HWND]
_bg_user32.GetDC.restype = wintypes.HDC
_bg_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_bg_user32.ReleaseDC.restype = ctypes.c_int
_bg_user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_bg_user32.PrintWindow.restype = wintypes.BOOL
_bg_user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_bg_user32.GetClientRect.restype = wintypes.BOOL
_bg_user32.IsIconic.argtypes = [wintypes.HWND]
_bg_user32.IsIconic.restype = wintypes.BOOL
_bg_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_bg_user32.ShowWindow.restype = wintypes.BOOL
_bg_user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_bg_user32.ClientToScreen.restype = wintypes.BOOL
_bg_user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_bg_user32.ScreenToClient.restype = wintypes.BOOL
_bg_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_bg_user32.PostMessageW.restype = wintypes.BOOL
_bg_user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_bg_user32.GetWindowTextLengthW.restype = ctypes.c_int
_bg_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_bg_user32.GetWindowTextW.restype = ctypes.c_int

_bg_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_bg_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_bg_gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_bg_gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_bg_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_bg_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_bg_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_bg_gdi32.DeleteObject.restype = wintypes.BOOL
_bg_gdi32.DeleteDC.argtypes = [wintypes.HDC]
_bg_gdi32.DeleteDC.restype = wintypes.BOOL
_bg_gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                               ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
_bg_gdi32.GetDIBits.restype = ctypes.c_int

PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002
SW_SHOWNOACTIVATE = 4

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0201, 0x0202, 0x0203
WM_RBUTTONDOWN, WM_RBUTTONUP, WM_RBUTTONDBLCLK = 0x0204, 0x0205, 0x0206
WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MBUTTONDBLCLK = 0x0207, 0x0208, 0x0209
MK_LBUTTON, MK_RBUTTON, MK_MBUTTON = 0x0001, 0x0002, 0x0010


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
        ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
        ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
        ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD),
        ('biClrImportant', wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [('bmiHeader', _BITMAPINFOHEADER), ('bmiColors', wintypes.DWORD * 3)]


def ensure_window_visible(hwnd):
    """最小化时恢复窗口但不抢焦点（后台模式需要有效的客户区）"""
    try:
        if _bg_user32.IsIconic(hwnd):
            _bg_user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            time.sleep(0.25)
            return True
    except Exception:
        pass
    return False


def capture_window_client(hwnd):
    """用 PrintWindow 抓取窗口客户区，返回 BGR numpy 数组；失败返回 None"""
    rc = wintypes.RECT()
    if not _bg_user32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    w, h = rc.right - rc.left, rc.bottom - rc.top
    if w <= 0 or h <= 0:
        return None
    hdc_win = _bg_user32.GetDC(hwnd)
    if not hdc_win:
        return None
    hdc_mem = _bg_gdi32.CreateCompatibleDC(hdc_win)
    hbmp = _bg_gdi32.CreateCompatibleBitmap(hdc_win, w, h)
    if not hdc_mem or not hbmp:
        if hdc_mem:
            _bg_gdi32.DeleteDC(hdc_mem)
        if hbmp:
            _bg_gdi32.DeleteObject(hbmp)
        _bg_user32.ReleaseDC(hwnd, hdc_win)
        return None
    try:
        _bg_gdi32.SelectObject(hdc_mem, hbmp)
        ok = _bg_user32.PrintWindow(hwnd, hdc_mem, PW_CLIENTONLY | PW_RENDERFULLCONTENT)
        if not ok:
            return None
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        buf = ctypes.create_string_buffer(w * h * 4)
        lines = _bg_gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0)
        if lines == 0:
            return None
        arr = np.frombuffer(buf.raw, dtype=np.uint8).reshape((h, w, 4))
        return arr[:, :, :3].copy()
    finally:
        _bg_gdi32.DeleteObject(hbmp)
        _bg_gdi32.DeleteDC(hdc_mem)
        _bg_user32.ReleaseDC(hwnd, hdc_win)


def is_blank_capture(bgr):
    """判断 PrintWindow 是否返回空白/纯色图（个别窗口不支持后台抓图）"""
    if bgr is None or bgr.size == 0:
        return True
    std = float(bgr.std())
    if std < 2.0:
        return True
    h, w = bgr.shape[:2]
    step_x = max(1, w // 30)
    step_y = max(1, h // 30)
    sample = bgr[::step_y, ::step_x].reshape(-1, 3)
    return len(np.unique(sample, axis=0)) <= 2 and std < 5.0


def get_client_rect(hwnd):
    rc = wintypes.RECT()
    if not _bg_user32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    return rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top


def client_to_screen(hwnd, x, y):
    pt = wintypes.POINT(int(x), int(y))
    if not _bg_user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return pt.x, pt.y


def screen_to_client(hwnd, x, y):
    pt = wintypes.POINT(int(x), int(y))
    if not _bg_user32.ScreenToClient(hwnd, ctypes.byref(pt)):
        return None
    return pt.x, pt.y


def _mouse_lparam(x, y):
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def background_click(hwnd, client_x, client_y, button='left', clicks=1, interval=0.08):
    """向窗口投递后台鼠标点击消息（客户区坐标），不移动真实鼠标、不抢焦点"""
    btn = (button or 'left').lower()
    if btn == 'right':
        down, up, dbl, mk = WM_RBUTTONDOWN, WM_RBUTTONUP, WM_RBUTTONDBLCLK, MK_RBUTTON
    elif btn == 'middle':
        down, up, dbl, mk = WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MBUTTONDBLCLK, MK_MBUTTON
    else:
        down, up, dbl, mk = WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK, MK_LBUTTON
    lp = _mouse_lparam(client_x, client_y)
    # 先发一次鼠标移动，部分窗口需要先收到 hover 才响应点击
    _bg_user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lp)
    time.sleep(0.02)
    count = max(1, int(clicks or 1))
    for i in range(count):
        if i > 0:
            time.sleep(max(0.02, interval))
            _bg_user32.PostMessageW(hwnd, dbl, mk, lp)
        else:
            _bg_user32.PostMessageW(hwnd, down, mk, lp)
        time.sleep(0.03)
        _bg_user32.PostMessageW(hwnd, up, 0, lp)
    return True


def background_mouse_move(hwnd, client_x, client_y):
    _bg_user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, _mouse_lparam(client_x, client_y))


def get_window_title(hwnd):
    try:
        length = _bg_user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ''
        buf = ctypes.create_unicode_buffer(length + 1)
        _bg_user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ''


def title_shows_line(title, target_line):
    """窗口标题里是否显示了目标线路（如 'QQ三国 - 1线'），用于判定抢线成功"""
    if not title:
        return False
    try:
        return re.search(r'(?<!\d)' + str(int(target_line)) + r'\s*线', title) is not None
    except Exception:
        return False


# ==================== 抢线（系统 OCR 识别选线面板） ====================

OCR_PS1 = r'''param(
    [Parameter(Mandatory=$true)][string]$Image,
    [Parameter(Mandatory=$true)][string]$Out,
    [string]$Lang = "zh-Hans-CN"
)
$ErrorActionPreference = "Continue"
$lines = New-Object System.Collections.Generic.List[string]
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    function Await($WinRtTask, $ResultType) {
        $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
        $netTask = $asTask.Invoke($null, @($WinRtTask))
        $netTask.Wait(-1) | Out-Null
        $netTask.Result
    }
    [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
    [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
    [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
    [Windows.Storage.StorageFile, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
    [Windows.Storage.FileAccessMode, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
    $engine = $null
    if ($Lang -ne "") {
        try { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Lang)) } catch { }
    }
    if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
    if ($null -eq $engine) {
        $lines.Add("FATAL=NO_OCR_ENGINE")
        $lines -join "`n" | Out-File -FilePath $Out -Encoding utf8
        exit 0
    }
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Image)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $w = $decoder.PixelWidth; $h = $decoder.PixelHeight
    $stream.Dispose()
    $lines.Add("SIZE=" + $w + "x" + $h)
    foreach ($ln in $res.Lines) {
        $x0 = 999999; $y0 = 999999; $x1 = -1; $y1 = -1; $txt = ""
        foreach ($wd in $ln.Words) {
            $b = $wd.BoundingRect
            $wx0 = [int]$b.X; $wy0 = [int]$b.Y
            $wx1 = [int]($b.X + $b.Width); $wy1 = [int]($b.Y + $b.Height)
            if ($wx0 -lt $x0) { $x0 = $wx0 }
            if ($wy0 -lt $y0) { $y0 = $wy0 }
            if ($wx1 -gt $x1) { $x1 = $wx1 }
            if ($wy1 -gt $y1) { $y1 = $wy1 }
            $txt = $txt + $wd.Text
            if ($wd.Text.Trim() -ne "") {
                $lines.Add("WORD=" + $wx0 + "," + $wy0 + "," + $wx1 + "," + $wy1 + "|" + $wd.Text)
            }
        }
        if ($x1 -lt 0 -or $txt.Trim() -eq "") { continue }
        $lines.Add("LINE=" + $x0 + "," + $y0 + "," + $x1 + "," + $y1 + "|" + $txt)
    }
} catch {
    $lines.Add("FATAL=" + $_.Exception.Message)
}
$lines -join "`n" | Out-File -FilePath $Out -Encoding utf8
'''


def _ocr_script_path():
    path = os.path.join(tempfile.gettempdir(), 'qqsg_ocr.ps1')
    try:
        if not os.path.exists(path) or os.path.getsize(path) < 200:
            with open(path, 'w', encoding='utf-8-sig') as f:
                f.write(OCR_PS1)
    except Exception:
        pass
    return path


def run_ocr_on_image(image_path, lang='zh-Hans-CN', timeout=20):
    """调用 Windows 自带 OCR 识别图片，返回 {'ok','lines','words','size','error'}"""
    script = _ocr_script_path()
    out_file = os.path.join(tempfile.gettempdir(), 'qqsg_ocr_out.txt')
    try:
        if os.path.exists(out_file):
            os.remove(out_file)
    except Exception:
        pass
    try:
        subprocess.run(
            ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', script,
             '-Image', image_path, '-Out', out_file, '-Lang', lang],
            capture_output=True, timeout=timeout, creationflags=0x08000000)
    except Exception as e:
        return {'ok': False, 'lines': [], 'words': [], 'size': (0, 0), 'error': str(e)}
    if not os.path.exists(out_file):
        return {'ok': False, 'lines': [], 'words': [], 'size': (0, 0), 'error': 'OCR 无输出'}
    try:
        with open(out_file, 'r', encoding='utf-8-sig') as f:
            raw = f.read()
    except Exception as e:
        return {'ok': False, 'lines': [], 'words': [], 'size': (0, 0), 'error': str(e)}
    result = {'ok': True, 'lines': [], 'words': [], 'size': (0, 0), 'error': None}
    for row in raw.splitlines():
        row = row.strip()
        if not row:
            continue
        if row.startswith('FATAL='):
            result['ok'] = False
            result['error'] = row[6:]
        elif row.startswith('SIZE='):
            try:
                w, h = row[5:].split('x')
                result['size'] = (int(w), int(h))
            except Exception:
                pass
        elif row.startswith('LINE=') or row.startswith('WORD='):
            kind = 'lines' if row.startswith('LINE=') else 'words'
            body = row.split('=', 1)[1]
            if '|' not in body:
                continue
            box, text = body.split('|', 1)
            try:
                x0, y0, x1, y1 = [int(v) for v in box.split(',')]
            except Exception:
                continue
            result[kind].append({'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1, 'text': text.strip()})
    return result


BUSY_STRONG = ('稍后再试', '稍后重试', '请稍后', '重新再试', '请重试', '再试一次',
               '人数已满', '服务器繁忙', '线路繁忙', '无法进入', '不可进入')
BUSY_WEAK = ('繁忙', '已满', '满了')


def _ocr_norm(text):
    return re.sub(r'\s+', '', text or '')


def _ocr_num(s):
    try:
        return int(s.replace('l', '1').replace('I', '1'))
    except Exception:
        return -1


def _ocr_center(item):
    return (item['x0'] + item['x1']) // 2, (item['y0'] + item['y1']) // 2


def _find_target_line(ocr, target):
    """在 OCR 结果里定位目标线路文字的位置（客户区坐标），找不到返回 None"""
    lines = ocr.get('lines', [])
    for ln in lines:
        t = _ocr_norm(ln['text'])
        m = re.match(r'^([0-9lI]{1,2})线', t)
        if m and _ocr_num(m.group(1)) == target:
            return _ocr_center(ln)
    for ln in lines:
        t = _ocr_norm(ln['text'])
        for m in re.finditer(r'([0-9lI]{1,2})线', t):
            if _ocr_num(m.group(1)) == target and len(t) > 0:
                ratio = (m.start() + 1) / float(len(t))
                x = ln['x0'] + (ln['x1'] - ln['x0']) * ratio
                y = (ln['y0'] + ln['y1']) // 2
                return int(x), int(y)
    words = ocr.get('words', [])
    for w in words:
        t = _ocr_norm(w['text'])
        m = re.match(r'^([0-9lI]{1,2})线', t)
        if m and _ocr_num(m.group(1)) == target:
            return _ocr_center(w)
    for i in range(len(words) - 1):
        a = _ocr_norm(words[i]['text'])
        b = _ocr_norm(words[i + 1]['text'])
        if re.fullmatch(r'[0-9lI]{1,2}', a) and b.startswith('线') and _ocr_num(a) == target:
            x0 = min(words[i]['x0'], words[i + 1]['x0'])
            x1 = max(words[i]['x1'], words[i + 1]['x1'])
            y0 = min(words[i]['y0'], words[i + 1]['y0'])
            y1 = max(words[i]['y1'], words[i + 1]['y1'])
            return (x0 + x1) // 2, (y0 + y1) // 2
    return None


def _find_text_center(ocr, keywords):
    for kw in keywords:
        for ln in ocr.get('lines', []):
            if kw in _ocr_norm(ln['text']):
                return _ocr_center(ln)
    for kw in keywords:
        for w in ocr.get('words', []):
            if kw in _ocr_norm(w['text']):
                return _ocr_center(w)
    return None


def _ocr_panel_alive(ocr):
    """选线面板是否还在：出现「当前所在」或至少两行「N线」"""
    has_title = False
    line_count = 0
    for ln in ocr.get('lines', []):
        t = _ocr_norm(ln['text'])
        if any(k in t for k in ('当前所在', '前所在', '当前所')):
            has_title = True
        if re.match(r'^([0-9lI]{1,2})线', t):
            line_count += 1
    return has_title or line_count >= 2


def _ocr_busy_popup(ocr):
    """是否出现「线路繁忙」提示框（注意排除选线面板自身的『N线（繁忙）』和『当前所在』）"""
    for ln in ocr.get('lines', []):
        t = _ocr_norm(ln['text'])
        if any(k in t for k in BUSY_STRONG):
            return True
        if any(k in t for k in BUSY_WEAK):
            if '所在' in t or re.match(r'^([0-9lI]{1,2})线', t):
                continue
            return True
    return False


class GrabLineRunner:
    """抢线执行器：ESC 开菜单 → 识别「服务器选线」→ 识别线路列表 → 点击目标线 → 处理繁忙弹窗 → 循环重试"""

    def __init__(self, log_callback=None):
        self.log_callback = log_callback
        self.running = False
        self._stop = threading.Event()
        self.thread = None
        self.target_hwnd = None
        self.target_line = 1
        self.max_rounds = 60
        self.interval_ms = 300
        self.background = False
        self._warned_bg = False
        self.success = False
        self.success_line = None
        self.candidate_lines = []

    def log(self, message):
        if self.log_callback:
            self.log_callback(message)

    def start(self, hwnd, target_line, max_rounds=60, interval_ms=300, background=False,
              backup_lines=None):
        if self.running:
            return False
        self.target_hwnd = hwnd
        self.target_line = int(target_line)
        self.max_rounds = max(1, int(max_rounds))
        self.interval_ms = max(0, int(interval_ms))
        self.background = bool(background)
        self._warned_bg = False
        self.success = False
        self.success_line = None
        candidates = [self.target_line]
        for line in (backup_lines or []):
            try:
                n = int(line)
            except (TypeError, ValueError):
                continue
            if 1 <= n <= 16 and n not in candidates:
                candidates.append(n)
        self.candidate_lines = candidates
        self.running = True
        self._stop.clear()
        if hwnd:
            try:
                if self.background:
                    ensure_window_visible(hwnd)
                else:
                    ensure_window_visible(hwnd)
                    set_foreground_window(hwnd)
                    time.sleep(0.3)
            except Exception:
                pass
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.running = False
        self._stop.set()

    def _sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if not self.running or self._stop.is_set():
                return
            time.sleep(0.05)

    def _capture(self):
        """抓取窗口客户区图像，返回 (BGR 图像, 是否用后台消息坐标)"""
        hwnd = self.target_hwnd
        if not hwnd:
            return None, False
        if self.background:
            try:
                ensure_window_visible(hwnd)
                img = capture_window_client(hwnd)
                if img is not None and not is_blank_capture(img):
                    return img, True
                if not self._warned_bg:
                    self._warned_bg = True
                    self.log("后台截图返回空白，已回退前台截图")
            except Exception:
                pass
        rect = get_client_rect(hwnd)
        origin = client_to_screen(hwnd, 0, 0)
        if not rect or not origin:
            return None, False
        _, _, w, h = rect
        if w <= 0 or h <= 0:
            return None, False
        try:
            shot = pyautogui.screenshot(region=(origin[0], origin[1], w, h))
            img = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
            return img, False
        except Exception:
            return None, False

    @staticmethod
    def _choose_scale(img):
        h, w = img.shape[:2]
        if w < 1000 and max(w, h) * 2 <= 2400:
            return 2
        return 1

    def _ocr(self, img, scale):
        if scale != 1:
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        path = os.path.join(tempfile.gettempdir(), 'qqsg_ocr_input.png')
        try:
            cv2.imwrite(path, img)
        except Exception as e:
            return {'ok': False, 'lines': [], 'words': [], 'size': (0, 0), 'error': str(e)}
        res = run_ocr_on_image(path)
        if res.get('ok') and scale != 1:
            for kind in ('lines', 'words'):
                for item in res.get(kind, []):
                    item['x0'] //= scale
                    item['y0'] //= scale
                    item['x1'] //= scale
                    item['y1'] //= scale
        return res

    def _click_client(self, x, y, bg):
        hwnd = self.target_hwnd
        if bg:
            background_click(hwnd, int(x), int(y), button='left', clicks=1)
            return True
        pt = client_to_screen(hwnd, int(x), int(y))
        if pt is None:
            return False
        pyautogui.click(pt[0], pt[1])
        return True

    def _press_key(self, key, bg):
        hwnd = self.target_hwnd
        if bg:
            try:
                key_press(hwnd, key, 0.05)
                return True
            except Exception:
                pass
        key_map = {'ENTER': 'enter', 'ESC': 'esc'}
        pyautogui.press(key_map.get(key.upper(), key.lower()))
        return True

    def _title_ok(self, line=None):
        return title_shows_line(get_window_title(self.target_hwnd), line or self.target_line)

    def _run(self):
        success = False
        lines_text = ' / '.join(f'{n}线' for n in (self.candidate_lines or [self.target_line]))
        self.log(f"开始抢线：目标 {lines_text}，最多 {self.max_rounds} 轮")
        try:
            for round_no in range(1, self.max_rounds + 1):
                if not self.running or self._stop.is_set():
                    break
                if not self.target_hwnd:
                    self.log("错误: 请先锁定游戏窗口")
                    break
                img, bg = self._capture()
                if img is None:
                    self.log("截图失败，稍后重试")
                    self._sleep(0.5)
                    continue
                ocr = self._ocr(img, self._choose_scale(img))
                if not ocr.get('ok'):
                    self.log(f"OCR 失败: {ocr.get('error')}")
                    self._sleep(0.5)
                    continue

                if _ocr_busy_popup(ocr):
                    self.log(f"[第{round_no}轮] 检测到线路繁忙提示，按 Enter 关闭")
                    self._press_key('ENTER', bg)
                    self._sleep(0.9)
                    continue

                panel_alive = _ocr_panel_alive(ocr)
                server_pos = _find_text_center(ocr, ('服务器选线', '服务器选', '选线'))
                if server_pos is not None and not panel_alive:
                    self.log(f"[第{round_no}轮] 点击「服务器选线」")
                    self._click_client(server_pos[0], server_pos[1], bg)
                    self._sleep(1.2)
                    continue

                target_pos = None
                clicked_line = None
                for cand in (self.candidate_lines or [self.target_line]):
                    pos = _find_target_line(ocr, cand)
                    if pos is not None:
                        target_pos = pos
                        clicked_line = cand
                        break
                if target_pos is not None:
                    self.log(f"[第{round_no}轮] 找到 {clicked_line} 线，点击")
                    self._click_client(target_pos[0], target_pos[1], bg)
                    self._sleep(0.5)

                    img2, bg2 = self._capture()
                    ocr2 = self._ocr(img2, self._choose_scale(img2)) if img2 is not None else {'ok': False}
                    if ocr2.get('ok') and _ocr_busy_popup(ocr2):
                        self.log(f"[第{round_no}轮] 线路繁忙，按 Enter 关闭后重试")
                        self._press_key('ENTER', bg2)
                        self._sleep(0.9)
                        continue

                    ok_pos = _find_text_center(ocr2, ('确定', '确宁')) if ocr2.get('ok') else None
                    if ok_pos is not None:
                        self.log(f"[第{round_no}轮] 点击「确定」")
                        self._click_client(ok_pos[0], ok_pos[1], bg2)
                    else:
                        self.log(f"[第{round_no}轮] 按 Enter 确认")
                        self._press_key('ENTER', bg2)
                    self._sleep(0.9)

                    img3, bg3 = self._capture()
                    ocr3 = self._ocr(img3, self._choose_scale(img3)) if img3 is not None else {'ok': False}
                    if ocr3.get('ok'):
                        if _ocr_busy_popup(ocr3):
                            self.log(f"[第{round_no}轮] 线路繁忙，按 Enter 关闭后重试")
                            self._press_key('ENTER', bg3)
                            self._sleep(0.9)
                            continue
                        if self._title_ok(clicked_line):
                            self.log(f"抢线成功！已进入 {clicked_line} 线，窗口标题: {get_window_title(self.target_hwnd)}")
                            success = True
                            self.success_line = clicked_line
                            break
                        if not _ocr_panel_alive(ocr3):
                            self.log(f"抢线成功！已进入 {clicked_line} 线，选线面板已关闭")
                            success = True
                            self.success_line = clicked_line
                            break
                    self.log(f"[第{round_no}轮] 未成功，继续重试")
                    self._sleep(self.interval_ms / 1000.0)
                    continue

                if not panel_alive:
                    self.log(f"[第{round_no}轮] 未找到选线入口，按 ESC 打开菜单")
                    self._press_key('ESC', bg)
                    self._sleep(0.8)
                else:
                    self.log(f"[第{round_no}轮] 面板中未识别到 {self.target_line} 线，重试")
                    self._sleep(0.5)

            if not success and self.running and not self._stop.is_set():
                self.log(f"抢线结束：达到最大轮数 {self.max_rounds}，未成功")
        except Exception as e:
            self.log(f"抢线异常: {e}")
        finally:
            self.success = success
            self.running = False


# ==================== 图像识别与鼠标控制模块 ====================

class ImageRecognizer:
    def __init__(self, confidence_threshold=0.8):
        self.confidence_threshold = confidence_threshold
        self.background_mode = False
        self.target_hwnd = None
        self.last_coord_space = 'screen'  # 'screen' 屏幕坐标 / 'client' 窗口客户区坐标
        self.debug_callback = None
        self._bg_warned = False

    def set_debug_callback(self, callback):
        self.debug_callback = callback

    def _log(self, message):
        if self.debug_callback:
            self.debug_callback(message)

    def _capture(self, region=None):
        """抓取待匹配图像，返回 (BGR 数组, offset_x, offset_y, 坐标空间)"""
        if self.background_mode and self.target_hwnd:
            try:
                ensure_window_visible(self.target_hwnd)
                img = capture_window_client(self.target_hwnd)
                if img is not None and not is_blank_capture(img):
                    self.last_coord_space = 'client'
                    return img, 0, 0, 'client'
                if not self._bg_warned:
                    self._bg_warned = True
                    self._log("后台截图返回空白（该窗口可能不支持），已回退前台截图")
            except Exception as e:
                if not self._bg_warned:
                    self._bg_warned = True
                    self._log(f"后台截图异常，已回退前台截图: {e}")
        # 前台模式（或后台截图失败回退）：屏幕截图
        if region:
            screenshot = pyautogui.screenshot(region=region)
            offset_x, offset_y = region[0], region[1]
        else:
            screenshot = pyautogui.screenshot()
            offset_x, offset_y = 0, 0
        screenshot_cv = cv2.cvtColor(np.array(screenshot), cv2.COLOR_RGB2BGR)
        self.last_coord_space = 'screen'
        return screenshot_cv, offset_x, offset_y, 'screen'

    def find_image_on_screen(self, template_path, region=None, confidence=None):
        start_time = time.time()
        if confidence is None:
            confidence = self.confidence_threshold
        template_data = np.fromfile(template_path, dtype=np.uint8)
        template = cv2.imdecode(template_data, cv2.IMREAD_COLOR)
        if template is None:
            return False, 0, 0, 0.0, f"无法加载模板图像: {template_path}"
        template_height, template_width = template.shape[:2]
        screenshot_cv, offset_x, offset_y, _space = self._capture(region)
        if template_height > screenshot_cv.shape[0] or template_width > screenshot_cv.shape[1]:
            return False, 0, 0, 0.0, "模板图像大于搜索区域"
        result = cv2.matchTemplate(screenshot_cv, template, cv2.TM_CCOEFF_NORMED)
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
        confidence_found = max_val
        if confidence_found >= confidence:
            top_left = max_loc
            center_x = top_left[0] + template_width // 2 + offset_x
            center_y = top_left[1] + template_height // 2 + offset_y
            return True, center_x, center_y, confidence_found, None
        else:
            return False, 0, 0, confidence_found, f"未找到匹配，最高置信度: {confidence_found:.3f}"

    def find_all_images_on_screen(self, template_path, region=None, confidence=None):
        if confidence is None:
            confidence = self.confidence_threshold
        template_data = np.fromfile(template_path, dtype=np.uint8)
        template = cv2.imdecode(template_data, cv2.IMREAD_COLOR)
        if template is None:
            return []
        template_height, template_width = template.shape[:2]
        screenshot_cv, offset_x, offset_y, _space = self._capture(region)
        result = cv2.matchTemplate(screenshot_cv, template, cv2.TM_CCOEFF_NORMED)
        locations = np.where(result >= confidence)
        matches = []
        for pt in zip(*locations[::-1]):
            center_x = pt[0] + template_width // 2 + offset_x
            center_y = pt[1] + template_height // 2 + offset_y
            match_confidence = result[pt[1], pt[0]]
            matches.append((center_x, center_y, match_confidence))
        matches = self._remove_overlapping_matches(matches, template_width, template_height)
        return matches

    def _remove_overlapping_matches(self, matches, template_width, template_height):
        if not matches:
            return []
        matches.sort(key=lambda x: x[2], reverse=True)
        filtered = []
        threshold_x = template_width * 0.5
        threshold_y = template_height * 0.5
        for match in matches:
            is_duplicate = False
            for existing in filtered:
                if abs(match[0] - existing[0]) < threshold_x and abs(match[1] - existing[1]) < threshold_y:
                    is_duplicate = True
                    break
            if not is_duplicate:
                filtered.append(match)
        return filtered

    def wait_for_image(self, template_path, timeout=10, check_interval=0.5, region=None, confidence=None):
        start_time = time.time()
        while time.time() - start_time < timeout:
            success, x, y, conf, error = self.find_image_on_screen(template_path, region, confidence)
            if success:
                return True, x, y, conf, None
            time.sleep(check_interval)
        return False, 0, 0, 0.0, f"等待图像超时 ({timeout}秒)"


class MouseController:
    def __init__(self):
        pass

    def click(self, x=None, y=None, button='left', clicks=1, interval=0.1):
        if x is not None and y is not None:
            pyautogui.moveTo(x, y)
        pyautogui.click(button=button, clicks=clicks, interval=interval)

    def double_click(self, x=None, y=None):
        if x is not None and y is not None:
            pyautogui.moveTo(x, y)
        pyautogui.doubleClick()

    def right_click(self, x=None, y=None):
        if x is not None and y is not None:
            pyautogui.moveTo(x, y)
        pyautogui.rightClick()

    def move_to(self, x, y, duration=0.2):
        pyautogui.moveTo(x, y, duration=duration)

    def move_relative(self, x_offset, y_offset, duration=0.2):
        pyautogui.moveRel(x_offset, y_offset, duration=duration)

    def drag_to(self, x, y, duration=0.5, button='left'):
        pyautogui.dragTo(x, y, duration=duration, button=button)

    def get_position(self):
        return pyautogui.position()

    def scroll(self, clicks, x=None, y=None):
        pyautogui.scroll(clicks, x=x, y=y)


class AutomationEngine:
    def __init__(self, confidence_threshold=0.8):
        self.debug_callback = None
        self.image_recognizer = ImageRecognizer(confidence_threshold)
        self.image_recognizer.set_debug_callback(self.log)
        self.mouse_controller = MouseController()

    def set_debug_callback(self, callback):
        self.debug_callback = callback

    def log(self, message):
        if self.debug_callback:
            self.debug_callback(message)

    def set_background(self, enabled, hwnd=None):
        """后台模式：用 PrintWindow 抓窗口客户区、用窗口消息点击"""
        self.image_recognizer.background_mode = bool(enabled)
        self.image_recognizer.target_hwnd = hwnd if enabled else None

    def _click_at_match(self, x, y, button='left', clicks=1):
        if (self.image_recognizer.last_coord_space == 'client'
                and self.image_recognizer.target_hwnd):
            background_click(self.image_recognizer.target_hwnd, x, y,
                             button=button, clicks=clicks)
            self.log(f"已后台点击位置: 客户区({x}, {y})")
        else:
            self.mouse_controller.click(x, y, button=button, clicks=clicks)
            self.log(f"已点击位置: ({x}, {y})")

    def find_and_click(self, template_path, button='left', clicks=1, region=None, confidence=None, delay_before=0, delay_after=0.5):
        if delay_before > 0:
            time.sleep(delay_before)
        self.log(f"查找图像: {template_path}")
        success, x, y, conf, error = self.image_recognizer.find_image_on_screen(template_path, region, confidence)
        if success:
            self.log(f"找到图像，位置: ({x}, {y})，置信度: {conf:.3f}")
            self._click_at_match(x, y, button=button, clicks=clicks)
            if delay_after > 0:
                time.sleep(delay_after)
            return True, None
        else:
            self.log(f"未找到图像: {error}")
            return False, error

    def find_and_click_relative(self, template_path, offset_x=0, offset_y=0, button='left', region=None, confidence=None, delay_after=0.5):
        self.log(f"查找图像: {template_path}")
        success, x, y, conf, error = self.image_recognizer.find_image_on_screen(template_path, region, confidence)
        if success:
            target_x = x + offset_x
            target_y = y + offset_y
            self.log(f"找到图像，点击相对位置: ({target_x}, {target_y})")
            self._click_at_match(target_x, target_y, button=button)
            if delay_after > 0:
                time.sleep(delay_after)
            return True, None
        else:
            self.log(f"未找到图像: {error}")
            return False, error

    def wait_and_click(self, template_path, timeout=10, button='left', region=None, confidence=None, delay_after=0.5):
        self.log(f"等待图像出现: {template_path}，超时: {timeout}秒")
        success, x, y, conf, error = self.image_recognizer.wait_for_image(template_path, timeout, region=region, confidence=confidence)
        if success:
            self.log(f"图像出现，位置: ({x}, {y})")
            self._click_at_match(x, y, button=button)
            if delay_after > 0:
                time.sleep(delay_after)
            return True, None
        else:
            self.log(f"等待图像失败: {error}")
            return False, error

    def check_image_exists(self, template_path, region=None, confidence=None):
        success, x, y, conf, error = self.image_recognizer.find_image_on_screen(template_path, region, confidence)
        return success

    def capture_region(self, output_path, region=None):
        try:
            if region:
                screenshot = pyautogui.screenshot(region=region)
            else:
                screenshot = pyautogui.screenshot()
            screenshot.save(output_path)
            return True, None
        except Exception as e:
            return False, str(e)


# ==================== 流程引擎模块 ====================

VK_CODES_FLOW = {
    'A': 0x41, 'B': 0x42, 'C': 0x43, 'D': 0x44, 'E': 0x45,
    'F': 0x46, 'G': 0x47, 'H': 0x48, 'I': 0x49, 'J': 0x4A,
    'K': 0x4B, 'L': 0x4C, 'M': 0x4D, 'N': 0x4E, 'O': 0x4F,
    'P': 0x50, 'Q': 0x51, 'R': 0x52, 'S': 0x53, 'T': 0x54,
    'U': 0x55, 'V': 0x56, 'W': 0x57, 'X': 0x58, 'Y': 0x59,
    'Z': 0x5A,
    '0': 0x30, '1': 0x31, '2': 0x32, '3': 0x33, '4': 0x34,
    '5': 0x35, '6': 0x36, '7': 0x37, '8': 0x38, '9': 0x39,
    'F1': 0x70, 'F2': 0x71, 'F3': 0x72, 'F4': 0x73,
    'F5': 0x74, 'F6': 0x75, 'F7': 0x76, 'F8': 0x77,
    'F9': 0x78, 'F10': 0x79, 'F11': 0x7A, 'F12': 0x7B,
    'SPACE': 0x20, 'ENTER': 0x0D, 'TAB': 0x09,
    'ESC': 0x1B, 'BACKSPACE': 0x08, 'DELETE': 0x2E,
    'UP': 0x26, 'DOWN': 0x28, 'LEFT': 0x25, 'RIGHT': 0x27,
    'SHIFT': 0x10, 'CTRL': 0x11, 'ALT': 0x12,
}


class FlowStep:
    TYPE_IMAGE_CLICK = "image_click"
    TYPE_IMAGE_CHECK = "image_check"
    TYPE_KEYBOARD = "keyboard"
    TYPE_MOUSE_MOVE = "mouse_move"
    TYPE_MOUSE_CLICK = "mouse_click"
    TYPE_DELAY = "delay"
    TYPE_LOOP_START = "loop_start"
    TYPE_LOOP_END = "loop_end"
    TYPE_CONDITION = "condition"
    TYPE_BRANCH = "branch"

    def __init__(self, step_type, params=None):
        self.step_type = step_type
        self.params = params or {}
        self.enabled = True

    def to_dict(self):
        return {
            'step_type': self.step_type,
            'params': self.params,
            'enabled': self.enabled
        }

    @classmethod
    def from_dict(cls, data):
        step = cls(data['step_type'], data.get('params', {}))
        step.enabled = data.get('enabled', True)
        return step


class FlowEngine:
    def __init__(self, confidence_threshold=0.8):
        self.automation = AutomationEngine(confidence_threshold)
        self.running = False
        self.steps = []
        self.debug_callback = None
        self.variables = {}
        self._stop_event = threading.Event()
        self.target_hwnd = None
        self.background_mode = False
        self.step_callback = None
        self.current_step_index = -1

    def set_debug_callback(self, callback):
        self.debug_callback = callback
        self.automation.set_debug_callback(callback)

    def set_step_callback(self, callback):
        """流程执行到某一步时回调 callback(index)，-1 表示结束"""
        self.step_callback = callback

    def log(self, message):
        if self.debug_callback:
            self.debug_callback(message)

    def set_steps(self, steps):
        self.steps = steps

    def load_flow_from_file(self, filepath):
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self.steps = []
            for step_data in data.get('steps', []):
                self.steps.append(FlowStep.from_dict(step_data))
            return True, None
        except Exception as e:
            return False, str(e)

    def save_flow_to_file(self, filepath):
        try:
            data = {
                'steps': [step.to_dict() for step in self.steps]
            }
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return True, None
        except Exception as e:
            return False, str(e)

    def start(self, loop_count=1):
        if self.running:
            return False
        if not self.steps:
            self.log("错误: 没有流程步骤")
            return False
        self.loop_count = loop_count
        self.automation.set_background(self.background_mode, self.target_hwnd)
        if self.background_mode and self.target_hwnd:
            try:
                if ensure_window_visible(self.target_hwnd):
                    self.log("目标窗口已最小化，已静默恢复（不抢焦点）")
                self.log("后台模式：不切换前台，使用窗口消息执行")
            except Exception as e:
                self.log(f"后台模式初始化失败: {e}")
        elif self.target_hwnd:
            try:
                windll.user32.SetForegroundWindow(self.target_hwnd)
                windll.user32.ShowWindow(self.target_hwnd, 9)
                self.log(f"已切换到目标窗口")
                time.sleep(0.3)
            except Exception as e:
                self.log(f"切换窗口失败: {e}")
        self.running = True
        self._stop_event.clear()
        self.variables = {}
        thread = threading.Thread(target=self._execute_flow, daemon=True)
        thread.start()
        return True

    def stop(self):
        self.running = False
        self._stop_event.set()

    def is_running(self):
        return self.running

    def _execute_flow(self):
        self.log("流程开始执行")
        try:
            if self.loop_count == 0:
                iteration = 1
                while self.running and not self._stop_event.is_set():
                    self.log(f"=== 流程循环 {iteration} ===")
                    self._execute_steps(self.steps, 0, len(self.steps))
                    iteration += 1
            else:
                for i in range(self.loop_count):
                    if not self.running or self._stop_event.is_set():
                        break
                    if self.loop_count > 1:
                        self.log(f"=== 流程循环 {i + 1}/{self.loop_count} ===")
                    self._execute_steps(self.steps, 0, len(self.steps))
        except Exception as e:
            self.log(f"流程执行异常: {e}")
        self.running = False
        self.current_step_index = -1
        if self.step_callback:
            try:
                self.step_callback(-1)
            except Exception:
                pass
        self.log("流程执行结束")

    def _execute_steps(self, steps, start_idx, end_idx, loop_count=1):
        for current_loop in range(loop_count):
            if not self.running:
                return
            if loop_count > 1:
                self.log(f"=== 循环 {current_loop + 1}/{loop_count} ===")
            idx = start_idx
            while idx < end_idx and self.running:
                if self._stop_event.is_set():
                    return
                step = steps[idx]
                if not step.enabled:
                    idx += 1
                    continue
                try:
                    self.current_step_index = idx
                    if self.step_callback:
                        try:
                            self.step_callback(idx)
                        except Exception:
                            pass
                    should_continue, jump_idx = self._execute_step(step, steps, idx)
                    if jump_idx is not None:
                        idx = jump_idx
                    elif should_continue:
                        idx += 1
                    else:
                        break
                except Exception as e:
                    self.log(f"步骤执行失败 (索引 {idx}): {e}")
                    break

    def _execute_step(self, step, all_steps, current_idx):
        step_type = step.step_type
        params = step.params
        if step_type == FlowStep.TYPE_IMAGE_CLICK:
            return self._execute_image_click(params)
        elif step_type == FlowStep.TYPE_IMAGE_CHECK:
            return self._execute_image_check(params, all_steps, current_idx)
        elif step_type == FlowStep.TYPE_KEYBOARD:
            return self._execute_keyboard(params)
        elif step_type == FlowStep.TYPE_MOUSE_MOVE:
            return self._execute_mouse_move(params)
        elif step_type == FlowStep.TYPE_MOUSE_CLICK:
            return self._execute_mouse_click(params)
        elif step_type == FlowStep.TYPE_DELAY:
            return self._execute_delay(params)
        elif step_type == FlowStep.TYPE_LOOP_START:
            return self._execute_loop_start(params, all_steps, current_idx)
        elif step_type == FlowStep.TYPE_LOOP_END:
            return self._execute_loop_end(current_idx)
        elif step_type == FlowStep.TYPE_CONDITION:
            return self._execute_condition(params, all_steps, current_idx)
        elif step_type == FlowStep.TYPE_BRANCH:
            return self._execute_branch(params, all_steps, current_idx)
        else:
            self.log(f"未知步骤类型: {step_type}")
            return True, None

    def _execute_image_click(self, params):
        template_path = resolve_template_path(params.get('template_path', ''))
        button = params.get('button', 'left')
        clicks = params.get('clicks', 1)
        confidence = params.get('confidence')
        delay_before = params.get('delay_before', 0)
        delay_after = params.get('delay_after', 0.5)
        on_fail = params.get('on_fail', 'continue')
        if not os.path.exists(template_path):
            self.log(f"模板文件不存在: {template_path}")
            if on_fail == 'break':
                return False, None
            return True, None
        success, error = self.automation.find_and_click(
            template_path, button=button, clicks=clicks,
            confidence=confidence, delay_before=delay_before, delay_after=delay_after
        )
        if not success:
            if on_fail == 'break':
                return False, None
        return True, None

    def _execute_image_check(self, params, all_steps, current_idx):
        template_path = resolve_template_path(params.get('template_path', ''))
        confidence = params.get('confidence')
        condition = params.get('condition', 'exists')
        if_true_goto = params.get('if_true_goto')
        if_false_goto = params.get('if_false_goto')
        if not os.path.exists(template_path):
            self.log(f"模板文件不存在: {template_path}")
            return True, None
        exists = self.automation.check_image_exists(template_path, confidence=confidence)
        result = exists if condition == 'exists' else not exists
        if result:
            self.log(f"条件满足: 图像{'存在' if condition == 'exists' else '不存在'}")
            if if_true_goto is not None:
                return True, if_true_goto
        else:
            self.log(f"条件不满足: 图像{'存在' if condition == 'exists' else '不存在'}")
            if if_false_goto is not None:
                return True, if_false_goto
        return True, None

    def _execute_keyboard(self, params):
        key = params.get('key', '')
        press_count = params.get('press_count', 1)
        press_duration = params.get('press_duration', 50)
        interval = params.get('interval', 100)
        if not key:
            self.log("错误: 未指定按键")
            return True, None
        self.log(f"发送键盘: {key} ({press_count}次)")
        vk_code = VK_CODES_FLOW.get(key.upper())
        if vk_code is None:
            self.log(f"未知按键: {key}")
            return True, None
        key_map = {
            'SPACE': 'space', 'ENTER': 'enter', 'TAB': 'tab',
            'ESC': 'esc', 'BACKSPACE': 'backspace', 'DELETE': 'delete',
            'UP': 'up', 'DOWN': 'down', 'LEFT': 'left', 'RIGHT': 'right',
            'SHIFT': 'shift', 'CTRL': 'ctrl', 'ALT': 'alt',
        }
        use_bg = self.background_mode and self.target_hwnd
        for i in range(press_count):
            if not self.running:
                return True, None
            if use_bg:
                try:
                    key_press(self.target_hwnd, key, press_duration / 1000.0)
                except Exception as e:
                    self.log(f"后台按键失败，回退前台按键: {e}")
                    use_bg = False
                    self._send_foreground_key(key, key_map)
            else:
                self._send_foreground_key(key, key_map)
            if i < press_count - 1:
                time.sleep(interval / 1000.0)
        return True, None

    @staticmethod
    def _send_foreground_key(key, key_map):
        if key.upper() in key_map:
            pyautogui.press(key_map[key.upper()])
        elif len(key) == 1:
            pyautogui.press(key.lower())
        else:
            pyautogui.press(key.lower())

    def _execute_mouse_move(self, params):
        x = params.get('x', 0)
        y = params.get('y', 0)
        duration = params.get('duration', 0.2)
        if self.background_mode and self.target_hwnd:
            pt = screen_to_client(self.target_hwnd, x, y)
            if pt is not None:
                background_mouse_move(self.target_hwnd, pt[0], pt[1])
                self.log(f"后台移动鼠标到客户区: ({pt[0]}, {pt[1]})")
                return True, None
        self.log(f"移动鼠标到: ({x}, {y})")
        self.automation.mouse_controller.move_to(x, y, duration)
        return True, None

    def _execute_mouse_click(self, params):
        x = int(params.get('x', 0))
        y = int(params.get('y', 0))
        button = params.get('button', 'left')
        clicks = max(1, int(params.get('clicks', 1)))
        delay_after = float(params.get('delay_after', 0.1))
        if self.background_mode and self.target_hwnd:
            background_click(self.target_hwnd, x, y, button=button, clicks=clicks)
            self.log(f"后台点击客户区: ({x}, {y})")
        else:
            if self.target_hwnd:
                pt = client_to_screen(self.target_hwnd, x, y)
                if pt is not None:
                    x, y = pt
            self.log(f"点击鼠标: ({x}, {y})")
            self.automation.mouse_controller.click(x, y, button=button, clicks=clicks)
        if delay_after > 0:
            end = time.time() + delay_after
            while time.time() < end and self.running:
                time.sleep(0.05)
        return True, None

    def _execute_delay(self, params):
        duration = params.get('duration', 1)
        self.log(f"等待 {duration} 秒")
        start_time = time.time()
        while time.time() - start_time < duration:
            if not self.running:
                return True, None
            time.sleep(min(0.1, duration))
        return True, None

    def _execute_loop_start(self, params, all_steps, current_idx):
        loop_count = params.get('loop_count', 1)
        loop_until_image = resolve_template_path(params.get('loop_until_image'))
        loop_until_confidence = params.get('loop_until_image_confidence')
        loop_depth = 1
        end_idx = current_idx + 1
        while end_idx < len(all_steps) and loop_depth > 0:
            if all_steps[end_idx].step_type == FlowStep.TYPE_LOOP_START:
                loop_depth += 1
            elif all_steps[end_idx].step_type == FlowStep.TYPE_LOOP_END:
                loop_depth -= 1
            end_idx += 1
        loop_end_idx = end_idx - 1
        if loop_until_image:
            max_iterations = loop_count if loop_count > 0 else 10000
            iteration = 0
            while iteration < max_iterations and self.running:
                self.log(f"=== 循环 {iteration + 1} (等待图像: {loop_until_image}) ===")
                self._execute_steps(all_steps, current_idx + 1, loop_end_idx)
                if os.path.exists(loop_until_image):
                    exists = self.automation.check_image_exists(loop_until_image, confidence=loop_until_confidence)
                    if exists:
                        self.log(f"图像出现，退出循环: {loop_until_image}")
                        break
                iteration += 1
            return True, loop_end_idx + 1
        else:
            actual_count = loop_count if loop_count > 0 else 1
            self._execute_steps(all_steps, current_idx + 1, loop_end_idx, actual_count)
            return True, loop_end_idx + 1

    def _execute_loop_end(self, current_idx):
        return True, None

    def _execute_condition(self, params, all_steps, current_idx):
        condition_type = params.get('condition_type', 'image_exists')
        template_path = resolve_template_path(params.get('template_path', ''))
        confidence = params.get('confidence')
        if not os.path.exists(template_path):
            self.log(f"模板文件不存在: {template_path}")
            return True, None
        exists = self.automation.check_image_exists(template_path, confidence=confidence)
        condition_met = exists if condition_type == 'image_exists' else not exists
        if condition_met:
            self.log(f"条件为真: 图像{'存在' if condition_type == 'image_exists' else '不存在'}")
            true_steps = params.get('true_steps', [])
            if true_steps:
                step_objects = [FlowStep.from_dict(s) for s in true_steps]
                self._execute_steps(step_objects, 0, len(step_objects))
        else:
            self.log(f"条件为假")
            false_steps = params.get('false_steps', [])
            if false_steps:
                step_objects = [FlowStep.from_dict(s) for s in false_steps]
                self._execute_steps(step_objects, 0, len(step_objects))
        return True, None

    def _execute_branch(self, params, all_steps, current_idx):
        branches = params.get('branches', [])
        for i, branch in enumerate(branches):
            template_path = branch.get('template_path', '')
            confidence = branch.get('confidence')
            if os.path.exists(template_path):
                exists = self.automation.check_image_exists(template_path, confidence=confidence)
                if exists:
                    self.log(f"分支 {i + 1} 匹配")
                    steps = branch.get('steps', [])
                    if steps:
                        step_objects = [FlowStep.from_dict(s) for s in steps]
                        self._execute_steps(step_objects, 0, len(step_objects))
                    return True, None
        self.log("没有分支匹配")
        return True, None


# ==================== 窗口管理模块 ====================

user32 = ctypes.windll.user32
_results_list = []


def _enum_windows_callback(hwnd, lParam):
    if user32.IsWindowVisible(hwnd):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            title = buffer.value
            if title:
                _results_list.append((hwnd, title))
    return True


def get_all_windows():
    global _results_list
    _results_list = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(_enum_windows_callback), 0)
    return _results_list


def get_window_hwnd_by_title(title_pattern: str, exclude_patterns=None):
    windows = get_all_windows_by_title(title_pattern, exclude_patterns)
    if windows:
        return windows[0]
    return None, None


def get_all_windows_by_title(title_pattern: str, exclude_patterns=None):
    if exclude_patterns is None:
        exclude_patterns = ['连按工具', 'Visual Studio', 'Trae', 'Code']
    matched_windows = []
    windows = get_all_windows()
    for hwnd, title in windows:
        if re.search(title_pattern, title, re.IGNORECASE):
            excluded = False
            for exclude in exclude_patterns:
                if exclude.lower() in title.lower():
                    excluded = True
                    break
            if not excluded:
                matched_windows.append((hwnd, title))
    return matched_windows


def set_foreground_window(hwnd):
    user32.SetForegroundWindow(hwnd)


def bring_window_to_top(hwnd):
    user32.BringWindowToTop(hwnd)


def is_window_active(hwnd):
    active_hwnd = user32.GetForegroundWindow()
    return active_hwnd == hwnd


def get_window_rect(hwnd):
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def get_process_id_from_hwnd(hwnd):
    process_id = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
    return process_id.value


class WindowManager:
    def __init__(self):
        self.target_hwnd = None
        self.target_title = None

    def find_and_lock(self, title_pattern: str):
        hwnd, title = get_window_hwnd_by_title(title_pattern)
        if hwnd:
            self.target_hwnd = hwnd
            self.target_title = title
            return True, title
        return False, None

    def is_target_active(self):
        if self.target_hwnd is None:
            return False
        return is_window_active(self.target_hwnd)

    def activate_target(self):
        if self.target_hwnd:
            set_foreground_window(self.target_hwnd)
            return True
        return False

    def get_target_info(self):
        if self.target_hwnd:
            rect = get_window_rect(self.target_hwnd)
            return {
                'hwnd': self.target_hwnd,
                'title': self.target_title,
                'rect': rect
            }
        return None


# ==================== 键盘输入模块 ====================

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102

VK_CODES = {
    'A': 0x41, 'B': 0x42, 'C': 0x43, 'D': 0x44, 'E': 0x45,
    'F': 0x46, 'G': 0x47, 'H': 0x48, 'I': 0x49, 'J': 0x4A,
    'K': 0x4B, 'L': 0x4C, 'M': 0x4D, 'N': 0x4E, 'O': 0x4F,
    'P': 0x50, 'Q': 0x51, 'R': 0x52, 'S': 0x53, 'T': 0x54,
    'U': 0x55, 'V': 0x56, 'W': 0x57, 'X': 0x58, 'Y': 0x59,
    'Z': 0x5A,
    '0': 0x30, '1': 0x31, '2': 0x32, '3': 0x33, '4': 0x34,
    '5': 0x35, '6': 0x36, '7': 0x37, '8': 0x38, '9': 0x39,
    'F1': 0x70, 'F2': 0x71, 'F3': 0x72, 'F4': 0x73,
    'F5': 0x74, 'F6': 0x75, 'F7': 0x76, 'F8': 0x77,
    'F9': 0x78, 'F10': 0x79, 'F11': 0x7A, 'F12': 0x7B,
    'SPACE': 0x20, 'ENTER': 0x0D, 'TAB': 0x09,
    'ESC': 0x1B, 'BACKSPACE': 0x08, 'DELETE': 0x2E,
    'INSERT': 0x2D, 'HOME': 0x24, 'END': 0x23,
    'PAGEUP': 0x21, 'PAGEDOWN': 0x22,
    'UP': 0x26, 'DOWN': 0x28, 'LEFT': 0x25, 'RIGHT': 0x27,
    'SHIFT': 0x10, 'CTRL': 0x11, 'ALT': 0x12,
    'LWIN': 0x5B, 'RWIN': 0x5C,
    'NUMPAD0': 0x60, 'NUMPAD1': 0x61, 'NUMPAD2': 0x62,
    'NUMPAD3': 0x63, 'NUMPAD4': 0x64, 'NUMPAD5': 0x65,
    'NUMPAD6': 0x66, 'NUMPAD7': 0x67, 'NUMPAD8': 0x68,
    'NUMPAD9': 0x69,
    'MULTIPLY': 0x6A, 'ADD': 0x6B, 'SUBTRACT': 0x6D,
    'DECIMAL': 0x6E, 'DIVIDE': 0x6F,
    '`': 0xC0, '-': 0xBD, '=': 0xBB, '[': 0xDB, ']': 0xDD,
    '\\': 0xDC, ';': 0xBA, "'": 0xDE, ',': 0xBC, '.': 0xBE, '/': 0xBF,
}


def get_vk_code(key: str) -> int:
    key_upper = key.upper()
    if key_upper in VK_CODES:
        return VK_CODES[key_upper]
    if len(key) == 1:
        vk = user32.VkKeyScanW(ord(key))
        if vk != -1:
            return vk & 0xFF
    raise ValueError(f"未知按键: {key}")


def key_press(hwnd: int, key: str, press_duration: float = 0.05):
    vk_code = get_vk_code(key)
    scan_code = user32.MapVirtualKeyW(vk_code, 0)
    lParam_down = scan_code << 16
    lParam_up = (scan_code << 16) | (1 << 30) | (1 << 31)
    user32.PostMessageW(hwnd, WM_KEYDOWN, vk_code, lParam_down)
    time.sleep(press_duration)
    user32.PostMessageW(hwnd, WM_KEYUP, vk_code, lParam_up)


def switch_to_english_input():
    VK_SHIFT = 0x10
    user32.keybd_event(VK_SHIFT, 0, 0, 0)
    user32.keybd_event(VK_SHIFT, 0, 2, 0)


class AutoKeyPresser:
    def __init__(self):
        self.running = False
        self.thread = None
        self.keys = ['A']
        self.sequence = [('key', 'A')]
        self.current_key_index = 0
        self.interval = 500
        self.press_duration = 50
        self.window_manager = WindowManager()
        self.debug_callback = None
        self.press_count = 0
        self.auto_switch_input = True
        self.jitter = 50
        self.paused = False
        self.max_duration = 0.0
        self.max_presses = 0
        self.stop_reason = ''

    def set_debug_callback(self, callback):
        self.debug_callback = callback

    def log(self, message):
        if self.debug_callback:
            self.debug_callback(message)

    def set_keys(self, keys: list):
        return self.set_sequence([('key', k) for k in keys])

    def set_sequence(self, steps):
        """steps: [('key', 'A'), ('wait', 200), ...]"""
        validated = []
        for step in steps:
            try:
                kind, value = step
            except Exception:
                return False, str(step)
            if kind == 'wait':
                try:
                    ms = int(value)
                except (TypeError, ValueError):
                    return False, str(value)
                if ms < 0:
                    return False, str(value)
                validated.append(('wait', ms))
            else:
                try:
                    get_vk_code(str(value))
                except ValueError:
                    return False, value
                validated.append(('key', str(value).upper()))
        if not any(k == 'key' for k, _ in validated):
            return False, '未设置按键'
        self.sequence = validated
        self.keys = [v for k, v in validated if k == 'key']
        return True, None

    def set_limits(self, max_duration_sec=0, max_presses=0):
        self.max_duration = max(0.0, float(max_duration_sec or 0))
        self.max_presses = max(0, int(max_presses or 0))

    def pause(self):
        if self.running:
            self.paused = True

    def resume(self):
        self.paused = False

    def is_paused(self):
        return self.paused

    def set_interval(self, interval_ms: int):
        if interval_ms >= 10:
            self.interval = interval_ms
            return True
        return False

    def set_press_duration(self, duration_ms: int):
        if duration_ms >= 10:
            self.press_duration = duration_ms
            return True
        return False

    def set_auto_switch_input(self, enabled: bool):
        self.auto_switch_input = enabled

    def set_jitter(self, jitter_ms: int):
        if jitter_ms >= 0:
            self.jitter = jitter_ms
            return True
        return False

    def _key_loop(self):
        self.press_count = 0
        self.current_key_index = 0
        self.paused = False
        self.stop_reason = ''
        active_elapsed = 0.0
        last_tick = time.time()
        self.log(f"连按线程已启动，按键序列: {self.keys}")
        if self.auto_switch_input and self.window_manager.target_hwnd:
            self.log("尝试切换到英文输入法...")
            try:
                switch_to_english_input()
                time.sleep(0.1)
            except Exception:
                pass
        step_idx = 0
        while self.running:
            if self.paused:
                time.sleep(0.05)
                last_tick = time.time()
                continue
            now = time.time()
            active_elapsed += max(0.0, now - last_tick)
            last_tick = now
            if self.max_duration and active_elapsed >= self.max_duration:
                self.stop_reason = f"达到设定时长 {self.max_duration / 60:g} 分钟，已自动停止"
                self.log(self.stop_reason)
                break
            if self.max_presses and self.press_count >= self.max_presses:
                self.stop_reason = f"达到设定次数 {self.max_presses} 次，已自动停止"
                self.log(self.stop_reason)
                break
            if not self.sequence:
                break
            step_type, value = self.sequence[step_idx % len(self.sequence)]
            if step_type == 'wait':
                end = time.time() + value / 1000.0
                while time.time() < end and self.running and not self.paused:
                    time.sleep(0.02)
                if self.paused:
                    continue
                step_idx += 1
                last_tick = time.time()
                continue
            hwnd = self.window_manager.target_hwnd
            if hwnd:
                current_key = value
                self.press_count += 1
                self.current_key_index = step_idx % len(self.sequence)
                self.log(f"发送按键: {current_key} (第{self.press_count}次)")
                try:
                    duration_with_jitter = self.press_duration + random.randint(-self.jitter, self.jitter)
                    duration_with_jitter = max(10, duration_with_jitter)
                    key_press(hwnd, current_key, duration_with_jitter / 1000.0)
                except Exception as e:
                    self.log(f"按键发送失败: {e}")
            else:
                self.log("错误: 未找到目标窗口")
            step_idx += 1
            interval_with_jitter = self.interval + random.randint(-self.jitter, self.jitter)
            interval_with_jitter = max(10, interval_with_jitter)
            end = time.time() + interval_with_jitter / 1000.0
            while time.time() < end and self.running and not self.paused:
                time.sleep(0.02)
            last_tick = time.time()
        self.running = False
        self.paused = False
        self.log("连按线程已停止")

    def start(self):
        if self.running:
            return False
        if not self.window_manager.target_hwnd:
            self.log("错误: 未锁定窗口")
            return False
        if not self.keys:
            self.log("错误: 未设置按键序列")
            return False
        self.running = True
        self.thread = threading.Thread(target=self._key_loop, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.running = False
        self.paused = False
        if self.thread:
            self.thread.join(timeout=1.0)
            self.thread = None

    def is_running(self):
        return self.running


VK_TO_KEY_NAME = {}
for _name in ([chr(c) for c in range(ord('A'), ord('Z') + 1)] +
              [str(d) for d in range(10)] +
              [f'F{i}' for i in range(1, 13)] +
              ['SPACE', 'ENTER', 'TAB', 'ESC', 'BACKSPACE', 'DELETE', 'INSERT',
               'HOME', 'END', 'UP', 'DOWN', 'LEFT', 'RIGHT'] +
              [f'NUMPAD{i}' for i in range(10)]):
    try:
        VK_TO_KEY_NAME.setdefault(get_vk_code(_name), _name)
    except Exception:
        pass


class FlowRecorder:
    """简单流程录制：轮询 GetAsyncKeyState / GetCursorPos 记录键盘与鼠标左键点击。
    仅使用系统公开接口轮询状态，不安装钩子、不拦截或修改用户输入。"""

    def __init__(self, hwnd, ignore_rect=None):
        self.hwnd = hwnd
        self.ignore_rect = ignore_rect
        self.running = False
        self.thread = None
        self.events = []
        self._user32 = ctypes.WinDLL('user32', use_last_error=True)
        self._user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self._user32.GetAsyncKeyState.restype = ctypes.c_short
        self._user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        self._user32.GetCursorPos.restype = wintypes.BOOL
        self._keys_down = set()
        self._lbutton_down = False

    def start(self):
        if self.running:
            return False
        self.running = True
        self.events = []
        self._keys_down = set()
        self._lbutton_down = bool(self._user32.GetAsyncKeyState(0x01) & 0x8000)
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=1.0)
            self.thread = None
        return self.events

    def _in_ignore_rect(self, x, y):
        if not self.ignore_rect:
            return False
        rx, ry, rw, rh = self.ignore_rect
        return rx <= x <= rx + rw and ry <= y <= ry + rh

    def _loop(self):
        while self.running:
            now = time.time()
            for vk, name in VK_TO_KEY_NAME.items():
                pressed = bool(self._user32.GetAsyncKeyState(vk) & 0x8000)
                if pressed and vk not in self._keys_down:
                    self.events.append((now, 'key', name))
                if pressed:
                    self._keys_down.add(vk)
                elif vk in self._keys_down:
                    self._keys_down.discard(vk)
            ldown = bool(self._user32.GetAsyncKeyState(0x01) & 0x8000)
            if ldown and not self._lbutton_down:
                pt = wintypes.POINT()
                if self._user32.GetCursorPos(ctypes.byref(pt)):
                    if not self._in_ignore_rect(pt.x, pt.y):
                        self.events.append((now, 'click', (pt.x, pt.y)))
            self._lbutton_down = ldown
            time.sleep(0.03)

    def events_to_steps(self, events):
        steps = []
        last_t = None
        for t, kind, data in sorted(events, key=lambda e: e[0]):
            if last_t is not None and t - last_t >= 0.35:
                steps.append(FlowStep(FlowStep.TYPE_DELAY,
                                      {'duration': round(t - last_t, 2)}))
            if kind == 'key':
                steps.append(FlowStep(FlowStep.TYPE_KEYBOARD, {
                    'key': data, 'press_count': 1,
                    'press_duration': 50, 'interval': 80}))
            elif kind == 'click' and self.hwnd:
                pt = screen_to_client(self.hwnd, data[0], data[1])
                if pt is not None:
                    steps.append(FlowStep(FlowStep.TYPE_MOUSE_CLICK, {
                        'x': pt[0], 'y': pt[1], 'button': 'left',
                        'clicks': 1, 'delay_after': 0.1}))
            last_t = t
        return steps


# ==================== GUI 模块 ====================

class _QtMessageBox:
    """兼容原 tkinter messagebox 调用方式的 Qt 封装"""

    @staticmethod
    def _parent(parent=None):
        if parent is not None:
            return parent
        try:
            return QApplication.activeWindow()
        except Exception:
            return None

    @classmethod
    def showwarning(cls, title, message, parent=None):
        QMessageBox.warning(cls._parent(parent), title, message)

    @classmethod
    def showerror(cls, title, message, parent=None):
        QMessageBox.critical(cls._parent(parent), title, message)

    @classmethod
    def showinfo(cls, title, message, parent=None):
        QMessageBox.information(cls._parent(parent), title, message)

    @classmethod
    def askyesno(cls, title, message, parent=None):
        btn = QMessageBox.question(
            cls._parent(parent), title, message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return btn == QMessageBox.StandardButton.Yes

    @classmethod
    def askyesnocancel(cls, title, message, parent=None):
        btn = QMessageBox.question(
            cls._parent(parent), title, message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes)
        if btn == QMessageBox.StandardButton.Yes:
            return True
        if btn == QMessageBox.StandardButton.No:
            return False
        return None


class _QtFileDialog:
    """兼容原 tkinter filedialog 调用方式的 Qt 封装"""

    @staticmethod
    def _filter(filetypes):
        if not filetypes:
            return "所有文件 (*.*)"
        parts = []
        for item in filetypes:
            try:
                name, pattern = item
                parts.append(f"{name} ({pattern})")
            except Exception:
                continue
        return ";;".join(parts) or "所有文件 (*.*)"

    @classmethod
    def askopenfilename(cls, title="选择文件", initialdir="", filetypes=None):
        path, _ = QFileDialog.getOpenFileName(
            QApplication.activeWindow(), title, initialdir or "", cls._filter(filetypes))
        return path

    @classmethod
    def asksaveasfilename(cls, title="保存文件", initialdir="", defaultextension="", filetypes=None):
        path, _ = QFileDialog.getSaveFileName(
            QApplication.activeWindow(), title, initialdir or "", cls._filter(filetypes))
        if path and defaultextension and not os.path.splitext(path)[1]:
            path += defaultextension
        return path


messagebox = _QtMessageBox()
filedialog = _QtFileDialog()


class _Dispatcher(QObject):
    """把任意线程的调用安全地转到 Qt 主线程执行"""
    _invoke = Signal(object)

    def __init__(self):
        super().__init__()
        self._invoke.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def _run(self, fn):
        try:
            fn()
        except Exception:
            traceback.print_exc()

    def post(self, fn):
        self._invoke.emit(fn)


class _Var:
    """轻量变量适配器，保留原 tk.StringVar 的 get/set 接口"""

    def __init__(self, value=''):
        self._value = value
        self._watchers = []

    def get(self):
        return self._value

    def set(self, value):
        if value == self._value:
            return
        self._value = value
        for cb in self._watchers:
            try:
                cb(value)
            except Exception:
                pass

    def trace(self, cb):
        self._watchers.append(cb)


class _BoolVar(_Var):
    def __init__(self, value=False):
        super().__init__(bool(value))

    def set(self, value):
        super().set(bool(value))


class _MainWindow(QMainWindow):
    """拦截关闭事件：默认最小化到托盘"""

    def __init__(self, close_cb):
        super().__init__()
        self._close_cb = close_cb

    def closeEvent(self, event):
        event.ignore()
        self._close_cb()


class _HeaderBar(QFrame):
    """自绘标题栏：支持按住拖动无边框窗口，可选双击回调"""

    def __init__(self, window, on_double_click=None):
        super().__init__()
        self._win = window
        self._on_double_click = on_double_click
        self._drag_pos = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self._win.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self._win.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self._on_double_click:
            self._on_double_click()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class _MiniWindow(QWidget):
    """迷你监控小窗：关闭时同样最小化到托盘"""

    def __init__(self, close_cb):
        super().__init__()
        self._close_cb = close_cb

    def closeEvent(self, event):
        event.ignore()
        self._close_cb()


class _StepTable(QTableWidget):
    """流程步骤表：支持拖拽行排序（发出 rowDropped(src, dst)）"""
    rowDropped = Signal(int, int)

    def __init__(self, rows, cols):
        super().__init__(rows, cols)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)
        self.setDropIndicatorShown(True)

    def dropEvent(self, event):
        src = self.currentRow()
        idx = self.indexAt(event.position().toPoint())
        dst = idx.row() if idx.isValid() else self.rowCount() - 1
        event.ignore()
        if src >= 0 and dst >= 0 and src != dst:
            self.rowDropped.emit(src, dst)


class KeyPresserGUI:
    # 深色·极简质感配色：炭黑底 + 细腻描边 + 少量金色点缀
    C = {
        'bg':        '#0b0d12',
        'sidebar':   '#0e1117',
        'card':      '#141821',
        'card_2':    '#181d27',
        'border':    '#232a36',
        'border_hi': '#313b4b',
        'input':     '#0e1219',
        'input_hl':  '#1c232e',
        'fg':        '#eef1f6',
        'dim':       '#8b94a7',
        'faint':     '#5d6679',
        'accent':    '#e2ac55',
        'accent_h':  '#f0bd68',
        'on_accent': '#1a1408',
        'success':   '#3dd68c',
        'success_h': '#57e3a0',
        'danger':    '#e45c5c',
        'danger_h':  '#f07676',
        'warn':      '#e8b45c',
        'log_bg':    '#0c0f15',
    }
    FONT_FAMILY = 'Microsoft YaHei UI'
    MONO_FAMILY = 'Consolas'
    HOTKEY_VK = {
        'F1': 0x70, 'F2': 0x71, 'F3': 0x72, 'F4': 0x73, 'F5': 0x74, 'F6': 0x75,
        'F7': 0x76, 'F8': 0x77, 'F9': 0x78, 'F10': 0x79, 'F11': 0x7A, 'F12': 0x7B,
        'HOME': 0x24, 'END': 0x23, 'INSERT': 0x2D, 'DELETE': 0x2E,
    }
    HOTKEY_CHOICES = ['F6', 'F7', 'F8', 'F9', 'F10', 'F11', 'F12',
                      'HOME', 'END', 'INSERT', 'DELETE']

    def __init__(self):
        self.app = QApplication.instance() or QApplication([sys.argv[0]])
        self.app.setStyle('Fusion')
        self.app.setFont(self._font(13))
        self._dispatcher = _Dispatcher()
        self._log_history = []
        self.root = _MainWindow(self._on_close)
        self.root.setWindowTitle("QQ三国键盘连按工具")
        self.WIN_W, self.WIN_H = 1060, 690
        self.WIN_MARGIN = 16
        self.root.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.root.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.root.setFixedSize(self.WIN_W + self.WIN_MARGIN * 2,
                               self.WIN_H + self.WIN_MARGIN * 2)
        self._drag_pos = None
        self._page_anim = None
        self._log_expanded_h = 120
        self._step_clipboard = None
        self._recorder = None
        self._countdown_active = False
        self._countdown_left = 0
        self._sched_grab_last = ''
        self._sched_flow_last = ''
        self._mini_win = None
        self._mini_active = False
        self._lock_locked = False
        self._run_state = ("待机", None)
        try:
            icon_path = resource_path(os.path.join('assets', 'app.ico'))
            if os.path.exists(icon_path):
                self.root.setWindowIcon(QIcon(icon_path))
        except Exception:
            pass

        self.auto_key_presser = AutoKeyPresser()
        self.auto_key_presser.set_debug_callback(self._log_message)

        self.flow_engine = FlowEngine()
        self.flow_engine.set_debug_callback(self._log_message)
        self.flow_steps = []
        self.current_step_index = -1

        self.tray_icon = None
        self.tray_thread = None
        self.is_window_hidden = False
        self._tray_hint_shown = False

        self._update_checking = False
        self._update_installing = False
        self.grab_runner = None

        try:
            os.makedirs(TEMPLATES_DIR, exist_ok=True)
            os.makedirs(FLOWS_DIR, exist_ok=True)
        except Exception:
            pass
        self.config = load_config()
        saved_hotkey = str(self.config.get('hotkey', '')).upper()
        if saved_hotkey == 'F8' and not self.config.get('hotkey_user_set'):
            # 旧版默认 F8，升级后未手动改过快捷键的统一换成新的默认 DELETE
            saved_hotkey = ''
        self._hotkey_name = saved_hotkey if saved_hotkey in self.HOTKEY_VK else 'DELETE'
        self._hotkey_tid = None
        self._hotkey_ready = threading.Event()
        self.saved_key_sequences = self._load_key_sequences()

        self._setup_ui()
        self._center_window()
        self._setup_hotkey()

        if TRAY_AVAILABLE:
            self._setup_tray()

        QTimer.singleShot(2500, lambda: self._check_update(silent=True))
        QTimer.singleShot(800, self._auto_lock_last_window)
        QTimer.singleShot(1500, self._run_startup_checks)
        self._schedule_timer = QTimer(self.root)
        self._schedule_timer.timeout.connect(self._check_schedules)
        self._schedule_timer.start(1000)

    # ==================== 基础工具 ====================

    def _font(self, size=13, weight='normal'):
        f = QFont(self.FONT_FAMILY)
        f.setPixelSize(int(size))
        if weight == 'bold':
            f.setBold(True)
        return f

    def _mono(self, size=13, weight='normal'):
        f = QFont(self.MONO_FAMILY)
        f.setPixelSize(int(size))
        if weight == 'bold':
            f.setBold(True)
        return f

    def _stylesheet(self):
        C = self.C
        check_svg = resource_path(os.path.join('assets', 'check.svg')).replace('\\', '/')
        return f"""
QMainWindow {{ background: transparent; }}
QWidget#central {{ background: transparent; }}
QFrame#windowRoot {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #121724, stop:0.45 #0d1119, stop:1 #0b0d12);
    border: 1px solid #28303e;
    border-radius: 18px;
}}
QWidget#miniWindow {{ background: transparent; }}
QFrame#miniRoot {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #121724, stop:0.45 #0d1119, stop:1 {C['bg']});
    border: 1px solid #28303e;
    border-radius: 14px;
}}
QFrame#miniHeader {{ background: transparent; border: none; border-bottom: 1px solid #1a202a; }}
QLabel#miniTitle {{ color: {C['fg']}; }}
QPlainTextEdit#miniLog {{
    background-color: {C['log_bg']};
    border: 1px solid {C['border']};
    border-radius: 8px;
    padding: 5px;
    color: #c7cedc;
    font-family: "Consolas";
    font-size: 12px;
}}
QDialog {{ background: {C['bg']}; }}
QMessageBox {{ background: {C['card']}; }}
QLabel {{ color: {C['fg']}; background: transparent; }}
QLabel#cardSubtitle {{ color: {C['faint']}; }}
QLabel#dim {{ color: {C['dim']}; }}
QLabel#faint {{ color: {C['faint']}; }}
QLabel#hint {{ color: {C['faint']}; }}
QLabel#brandTitle {{ color: {C['fg']}; }}
QLabel#version {{ color: {C['faint']}; }}
QLabel#statusMsg {{ color: {C['dim']}; }}

QFrame#header {{ background: transparent; border: none; border-bottom: 1px solid #1a202a; }}
QFrame#headerSep {{ background: #232a36; border: none; }}
QFrame#statusBar {{ background: transparent; border: none; border-top: 1px solid #1a202a; }}
QFrame#logCard {{ background: transparent; border: none; border-top: 1px solid #1a202a; }}
QFrame#tabs {{ background: {C['card']}; border: 1px solid {C['border']}; border-radius: 10px; }}
QFrame#card {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #171c27, stop:1 #131720);
    border: 1px solid {C['border']};
    border-radius: 14px;
}}
QFrame#dialogCard {{ background: {C['card']}; border: 1px solid {C['border']}; border-radius: 14px; }}
QFrame#accentBar {{ background: {C['accent']}; border-radius: 2px; }}
QStackedWidget, QWidget#pageKeys, QWidget#pageFlow {{ background: transparent; }}
QSplitter#mainSplitter {{ background: transparent; }}
QSplitter#mainSplitter::handle {{ background: transparent; }}
QSplitter#mainSplitter::handle:hover {{ background: #1c232e; border-radius: 3px; }}
QLabel#toast {{
    background-color: {C['input_hl']};
    border: 1px solid {C['border_hi']};
    border-radius: 16px;
    padding: 8px 18px;
    color: {C['fg']};
    font-size: 12px;
}}

QPushButton {{
    background-color: {C['input_hl']};
    border: 1px solid {C['border']};
    border-radius: 9px;
    padding: 6px 14px;
    color: {C['fg']};
}}
QPushButton:hover {{ background-color: #252e3d; border-color: {C['border_hi']}; }}
QPushButton:pressed {{ background-color: #161c25; }}
QPushButton:disabled {{ background-color: #171c25; border-color: #1f2530; color: #4b5364; }}

QPushButton#winBtn, QPushButton#winCloseBtn {{
    background-color: transparent;
    border: none;
    border-radius: 7px;
    padding: 0px;
}}
QPushButton#winBtn:hover {{ background-color: {C['input_hl']}; }}
QPushButton#winCloseBtn:hover {{ background-color: {C['danger']}; }}

QPushButton[kind="primary"] {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #f0bd68, stop:0.55 #e5ae52, stop:1 #d99f42);
    border: 1px solid #f3c576;
    color: {C['on_accent']};
    font-weight: bold;
}}
QPushButton[kind="primary"]:hover {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #f7cb7c, stop:1 #e7b159);
    border-color: #f8d48e;
}}
QPushButton[kind="primary"]:pressed {{ background-color: #c99640; }}
QPushButton[kind="primary"]:disabled {{
    background-color: #171c25; border-color: #1f2530; color: #4b5364;
}}

QPushButton[kind="danger"] {{
    background-color: {C['danger']};
    border: 1px solid {C['danger_h']};
    color: #ffffff;
    font-weight: bold;
}}
QPushButton[kind="danger"]:hover {{ background-color: {C['danger_h']}; }}
QPushButton[kind="danger"]:pressed {{ background-color: #c94e4e; }}
QPushButton[kind="danger"]:disabled {{
    background-color: #171c25; border-color: #1f2530; color: #4b5364;
}}

QPushButton#navBtn {{
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 5px 14px;
    color: {C['dim']};
}}
QPushButton#navBtn:hover {{ background-color: #1a202b; color: {C['fg']}; }}
QPushButton#navBtn:checked {{ background-color: {C['input_hl']}; color: {C['accent']}; }}

QPushButton#ghostBtn {{
    background-color: #171c25;
    border: 1px solid {C['border']};
    border-radius: 8px;
    padding: 4px 10px;
    color: #c9cfdb;
}}
QPushButton#ghostBtn:hover {{ background-color: #252e3d; border-color: {C['border_hi']}; color: {C['fg']}; }}

QPushButton#smallBtn {{
    background-color: {C['input_hl']};
    border: 1px solid #2c3646;
    border-radius: 7px;
    padding: 2px 4px;
    color: #d5dae4;
}}
QPushButton#smallBtn:hover {{ background-color: #2a3444; border-color: #3a4658; color: #ffffff; }}

QPushButton#collapseBtn {{
    background-color: #171c25;
    border: 1px solid {C['border']};
    border-radius: 7px;
    padding: 5px 8px;
    color: #b8c0cf;
    text-align: left;
}}
QPushButton#collapseBtn:hover {{ background-color: #252e3d; border-color: {C['border_hi']}; color: {C['fg']}; }}

QPushButton#chip {{
    background-color: {C['card_2']};
    border: 1px solid {C['border']};
    border-radius: 8px;
    padding: 4px 12px;
    color: #c9cfdb;
}}
QPushButton#chip:hover {{ background-color: {C['input_hl']}; border-color: {C['border_hi']}; }}
QPushButton#chip:checked {{
    background-color: {C['accent']}; border-color: {C['accent']}; color: {C['on_accent']};
    font-weight: bold;
}}

QPushButton#stepBtn {{
    background-color: {C['card_2']};
    border: 1px solid {C['border']};
    border-radius: 8px;
    padding: 4px 8px;
    color: {C['fg']};
}}
QPushButton#stepBtn:hover {{ background-color: {C['input_hl']}; border-color: {C['border_hi']}; }}

QLineEdit, QComboBox {{
    background-color: {C['input']};
    border: 1px solid {C['border']};
    border-radius: 9px;
    padding: 6px 10px;
    color: {C['fg']};
    selection-background-color: {C['accent']};
    selection-color: {C['on_accent']};
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {C['accent']}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {C['faint']}; background-color: #10141b; }}
QComboBox QAbstractItemView {{
    background-color: {C['card_2']};
    border: 1px solid {C['border']};
    selection-background-color: {C['input_hl']};
    selection-color: {C['accent']};
    outline: 0;
}}
QComboBox QAbstractItemView::item {{ min-height: 28px; padding: 2px 8px; }}

QCheckBox {{ color: {C['fg']}; spacing: 8px; }}
QCheckBox::indicator {{
    width: 18px; height: 18px; border-radius: 5px;
    border: 1px solid {C['border_hi']}; background-color: {C['input']};
}}
QCheckBox::indicator:hover {{ border-color: {C['accent']}; }}
QCheckBox::indicator:checked {{
    background-color: {C['accent']}; border-color: {C['accent']};
    image: url({check_svg});
}}

QListWidget {{
    background-color: {C['input']};
    border: 1px solid {C['border']};
    border-radius: 10px;
    padding: 4px;
    color: {C['fg']};
    outline: 0;
}}
QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}
QListWidget::item:selected {{ background-color: {C['accent']}; color: {C['on_accent']}; }}

QTableWidget {{
    background-color: {C['input']};
    alternate-background-color: #11161e;
    border: 1px solid {C['border']};
    border-radius: 10px;
    gridline-color: transparent;
    color: {C['fg']};
    selection-background-color: {C['accent']};
    selection-color: {C['on_accent']};
    outline: 0;
}}
QTableWidget::item {{ padding: 4px 6px; border: none; }}
QTableWidget::item:selected {{ background-color: {C['accent']}; color: {C['on_accent']}; }}
QHeaderView::section {{
    background-color: {C['card_2']};
    color: {C['dim']};
    border: none;
    border-bottom: 1px solid {C['border']};
    padding: 7px 8px;
    font-weight: bold;
}}
QTableCornerButton::section {{ background-color: {C['card_2']}; border: none; }}

QTextEdit#logText {{
    background-color: {C['log_bg']};
    border: 1px solid {C['border']};
    border-radius: 10px;
    padding: 6px;
    color: #c7cedc;
    font-family: "Consolas";
    font-size: 12px;
}}
QTextEdit#notesText {{
    background-color: {C['log_bg']};
    border: 1px solid {C['border']};
    border-radius: 10px;
    padding: 8px;
    color: #c7cedc;
}}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2a3342; border-radius: 4px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: #3a4658; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2a3342; border-radius: 4px; min-width: 24px; }}
QScrollBar::handle:horizontal:hover {{ background: #3a4658; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
QToolTip {{ background-color: {C['card_2']}; color: {C['fg']}; border: 1px solid {C['border_hi']}; padding: 4px; }}
"""

    def _label(self, text, size=13, bold=False, color=None, object_name=None):
        lbl = QLabel(text)
        if object_name:
            lbl.setObjectName(object_name)
        lbl.setFont(self._font(size, 'bold' if bold else 'normal'))
        if color:
            lbl.setStyleSheet(f"color: {color};")
        return lbl

    def _btn(self, text, kind='secondary', width=None, height=36, font_size=12,
             bold=False, object_name=None):
        b = QPushButton(text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setProperty('kind', kind)
        if object_name:
            b.setObjectName(object_name)
        b.setFont(self._font(font_size, 'bold' if bold else 'normal'))
        if width is not None:
            b.setFixedWidth(int(width))
        if height is not None:
            b.setFixedHeight(int(height))
        return b

    def _edit_var(self, value='', width=None, height=34, mono=False, bold=False,
                  center=False, object_name=None, placeholder=None):
        var = _Var(str(value))
        edit = QLineEdit(str(value))
        if object_name:
            edit.setObjectName(object_name)
        if width is not None:
            edit.setFixedWidth(int(width))
        if height is not None:
            edit.setFixedHeight(int(height))
        if mono:
            edit.setFont(self._mono(13, 'bold' if bold else 'normal'))
        else:
            edit.setFont(self._font(13, 'bold' if bold else 'normal'))
        if center:
            edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if placeholder:
            edit.setPlaceholderText(placeholder)
        edit.textChanged.connect(var.set)

        def _sync(v):
            if edit.text() != str(v):
                edit.setText(str(v))
        var.trace(_sync)
        return var, edit

    def _combo_var(self, values, value='', height=36, width=None, mono=False, bold=False):
        var = _Var(str(value))
        combo = QComboBox()
        combo.setFont(self._mono(13, 'bold' if bold else 'normal') if mono else self._font(13))
        if height is not None:
            combo.setFixedHeight(int(height))
        if width is not None:
            combo.setFixedWidth(int(width))
        combo.addItems([str(v) for v in values])
        if str(value) in [str(v) for v in values]:
            combo.setCurrentText(str(value))
        else:
            combo.setCurrentIndex(-1)
            combo.setPlaceholderText(str(value))
        combo.currentTextChanged.connect(var.set)

        def _sync(v):
            if combo.currentText() != str(v):
                combo.setCurrentText(str(v))
        var.trace(_sync)
        return var, combo

    def _check_var(self, text, value=False, on_change=None):
        var = _BoolVar(value)
        cb = QCheckBox(text)
        cb.setFont(self._font(12))
        cb.setCursor(Qt.CursorShape.PointingHandCursor)
        cb.setChecked(bool(value))

        def _on_toggle(checked):
            var.set(bool(checked))
            if on_change:
                on_change()
        cb.toggled.connect(_on_toggle)

        def _sync(v):
            if cb.isChecked() != bool(v):
                cb.setChecked(bool(v))
        var.trace(_sync)
        return var, cb

    def _pill(self, text):
        lbl = QLabel()
        lbl.setFont(self._font(11))
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setFixedHeight(28)
        self._style_pill(lbl, text, self.C['dim'])
        return lbl

    def _style_pill(self, label, text, color):
        C = self.C
        label.setText(text)
        label.setStyleSheet(
            f"background-color: {C['card']}; border: 1px solid {C['border']};"
            f"border-radius: 13px; padding: 0px 10px; color: {color};")

    def _add_shadow(self, widget, blur=30, dy=10, alpha=130):
        """给控件加柔和投影，营造层次感"""
        eff = QGraphicsDropShadowEffect(widget)
        eff.setBlurRadius(blur)
        eff.setOffset(0, dy)
        eff.setColor(QColor(0, 0, 0, alpha))
        widget.setGraphicsEffect(eff)

    def _add_glow(self, widget, color=None, blur=34, dy=8):
        """给主按钮加淡金色光晕，返回 effect 以便动态改色"""
        eff = QGraphicsDropShadowEffect(widget)
        eff.setBlurRadius(blur)
        eff.setOffset(0, dy)
        eff.setColor(color or QColor(226, 172, 85, 95))
        widget.setGraphicsEffect(eff)
        return eff

    def _card(self, title, subtitle=None, shadow=False):
        card = QFrame()
        card.setObjectName('card')
        if shadow:
            self._add_shadow(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 12, 18, 14)
        layout.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        bar = QFrame()
        bar.setObjectName('accentBar')
        bar.setFixedSize(3, 14)
        head.addWidget(bar)
        head.addWidget(self._label(title, size=13, bold=True))
        if subtitle:
            head.addWidget(self._label(subtitle, size=11, object_name='cardSubtitle'))
        head.addStretch(1)
        layout.addLayout(head)
        body = QVBoxLayout()
        body.setSpacing(10)
        layout.addLayout(body)
        return card, body

    def _make_collapsible(self, parent_layout, title, default_open=False):
        """可折叠区域：返回 (holder, body_layout, toggle_button)"""
        holder = QWidget()
        vl = QVBoxLayout(holder)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(4)
        btn = self._btn(('▾ ' if default_open else '▸ ') + title,
                        kind='', height=30, font_size=12, object_name='collapseBtn')
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(2, 4, 0, 2)
        bl.setSpacing(6)
        state = {'open': bool(default_open)}
        body.setVisible(state['open'])

        def toggle():
            state['open'] = not state['open']
            body.setVisible(state['open'])
            btn.setText(('▾ ' if state['open'] else '▸ ') + title)
        btn.clicked.connect(toggle)
        vl.addWidget(btn)
        vl.addWidget(body)
        parent_layout.addWidget(holder)
        return holder, bl, btn

    def _nav_btn(self, text, page_name):
        b = QPushButton(text)
        b.setObjectName('navBtn')
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFont(self._font(13, 'bold'))
        b.setFixedHeight(32)
        b.setMinimumWidth(72 if len(text) <= 2 else 96)
        b.clicked.connect(lambda checked=False, n=page_name: self._show_page(n))
        return b

    # ==================== 数据与状态 ====================

    def _load_key_sequences(self):
        """读取按键序列预设，兼容旧版纯字符串格式，统一为 [{'name':..., 'keys':...}]"""
        raw = self.config.get('key_sequences', [])
        result = []
        migrated = False
        for item in raw:
            if isinstance(item, str) and item.strip():
                result.append({'name': item.strip(), 'keys': item.strip()})
                migrated = True
            elif isinstance(item, dict):
                keys = str(item.get('keys', '')).strip()
                if keys:
                    name = str(item.get('name', '')).strip() or keys
                    entry = {'name': name, 'keys': keys}
                    for k in ('interval', 'duration', 'jitter'):
                        if k in item and item[k] not in (None, ''):
                            try:
                                entry[k] = int(item[k])
                            except (TypeError, ValueError):
                                pass
                    result.append(entry)
        if migrated:
            self.config['key_sequences'] = result
            save_config(self.config)
        return result

    def _center_window(self):
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            w, h = self.root.width(), self.root.height()
            x = geo.x() + (geo.width() - w) // 2
            y = geo.y() + (geo.height() - h) // 2
        else:
            x = y = 0
        self.root.move(max(x, 0), max(y, 0))

    # ==================== 全局快捷键 ====================

    def _setup_hotkey(self):
        t = threading.Thread(target=self._hotkey_loop, daemon=True)
        t.start()
        self._hotkey_ready.wait(timeout=2)

    def _hotkey_loop(self):
        self._hotkey_tid = windll.kernel32.GetCurrentThreadId()
        self._register_hotkey()
        self._hotkey_ready.set()
        msg = wintypes.MSG()
        while windll.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                try:
                    self._dispatcher.post(self._toggle_key_press)
                except Exception:
                    break
            elif msg.message == 0x0400:  # WM_USER: 快捷键已更换，重新注册
                self._register_hotkey()
        self._unregister_hotkey()

    def _register_hotkey(self):
        self._unregister_hotkey()
        vk = self.HOTKEY_VK.get(self._hotkey_name, self.HOTKEY_VK['DELETE'])
        if not windll.user32.RegisterHotKey(None, 1, 0x4000, vk):  # MOD_NOREPEAT
            self._log_message(f"警告: 快捷键 {self._hotkey_name} 注册失败，可能被其他程序占用")

    def _unregister_hotkey(self):
        windll.user32.UnregisterHotKey(None, 1)

    def _apply_hotkey(self):
        name = self.hotkey_var.get().upper()
        if name not in self.HOTKEY_VK:
            messagebox.showwarning("警告", f"不支持的快捷键: {name}")
            return
        self._hotkey_name = name
        self.config['hotkey'] = name
        self.config['hotkey_user_set'] = True
        save_config(self.config)
        if self._hotkey_tid:
            windll.user32.PostThreadMessageW(self._hotkey_tid, 0x0400, 0, 0)
        self._style_pill(self.hotkey_badge, f"快捷键 {name}", self.C['dim'])
        if getattr(self, 'hotkey_btn', None) is not None:
            self.hotkey_btn.setText(f"快捷键 {name}")
        if getattr(self, 'mini_hotkey_label', None) is not None:
            self.mini_hotkey_label.setText(name)
        self._log_message(f"全局快捷键已设置: {name}（开始/停止连按）")
        self._toast(f"全局快捷键已设为 {name}", 'success')

    def _toggle_key_press(self):
        if self._countdown_active:
            self._cancel_countdown()
        elif self.auto_key_presser.is_running():
            self._stop_key_press()
        else:
            self._start_key_press()

    # ==================== 系统托盘与退出 ====================

    def _create_tray_image(self):
        try:
            tray_png = resource_path(os.path.join('assets', 'tray.png'))
            if os.path.exists(tray_png):
                return Image.open(tray_png)
        except Exception:
            pass
        width = 64
        height = 64
        image = Image.new('RGB', (width, height), color=(66, 133, 244))
        dc = ImageDraw.Draw(image)
        dc.rectangle([16, 16, 48, 48], outline='white', width=3)
        dc.text((24, 20), "K", fill='white')
        return image

    def _setup_tray(self):
        if not TRAY_AVAILABLE:
            return

        def run_tray():
            try:
                menu = pystray.Menu(
                    pystray.MenuItem("显示窗口", self._show_window, default=True),
                    pystray.MenuItem("退出程序", self._exit_from_tray)
                )
                self.tray_icon = pystray.Icon(
                    "QQ三国连按工具",
                    self._create_tray_image(),
                    "QQ三国键盘连按工具",
                    menu
                )
                self.tray_icon.run()
            except Exception as e:
                print(f"托盘启动失败: {e}")
        self.tray_thread = threading.Thread(target=run_tray, daemon=True)
        self.tray_thread.start()
        time.sleep(0.5)

    def _show_window(self, icon=None, item=None):
        self._dispatcher.post(self._restore_window)

    def _exit_from_tray(self, icon=None, item=None):
        self._dispatcher.post(self._do_exit)

    def _restore_window(self):
        if getattr(self, '_mini_active', False):
            self._expand_to_main()
            self._log_message("窗口已显示")
            return
        if self._mini_win is not None and self._mini_win.isVisible():
            self._mini_win.hide()
        self._mini_active = False
        self.is_window_hidden = False
        self.root.showNormal()
        self.root.raise_()
        self.root.activateWindow()
        self._log_message("窗口已显示")

    def _hide_to_tray(self):
        self.is_window_hidden = True
        if self._mini_win is not None:
            self._mini_win.hide()
        self.root.hide()
        self._log_message("窗口已隐藏到系统托盘，右键托盘图标可退出程序")
        if self.tray_icon and not self._tray_hint_shown:
            self._tray_hint_shown = True
            try:
                self.tray_icon.notify("程序已最小化到托盘，右键图标可退出", "QQ三国键盘连按工具")
            except Exception:
                pass

    def _on_close(self):
        if TRAY_AVAILABLE and self.tray_icon:
            self._hide_to_tray()
        else:
            self._do_exit()

    def _do_exit(self):
        if self._recorder and self._recorder.running:
            try:
                self._recorder.stop()
            except Exception:
                pass
        if self.auto_key_presser.is_running():
            self.auto_key_presser.stop()
        if self._hotkey_tid:
            windll.user32.PostThreadMessageW(self._hotkey_tid, 0x0012, 0, 0)  # WM_QUIT
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        if self._mini_win is not None:
            try:
                self._mini_win.hide()
            except Exception:
                pass
        self.root.hide()
        self.app.quit()

    # ==================== 在线更新 ====================

    def _check_update(self, silent=True):
        if self._update_checking or self._update_installing:
            return
        self._update_checking = True
        if not silent:
            self.update_btn.setEnabled(False)
            self.update_btn.setText('检查中...')
            self._log_message("正在检查更新...")
        threading.Thread(target=self._check_update_worker, args=(silent,),
                         daemon=True).start()

    def _check_update_worker(self, silent):
        manifest = None
        for url in UPDATE_MANIFEST_URLS:
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'qqsg-keypresser'})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    data = parse_manifest(resp.read())
                if isinstance(data, dict) and data.get('version'):
                    if manifest is None or parse_version(data['version']) > parse_version(manifest['version']):
                        manifest = data
            except Exception:
                continue
        self._update_checking = False
        self._dispatcher.post(lambda: (self.update_btn.setEnabled(True),
                                       self.update_btn.setText('检查更新')))

        if not manifest:
            if not silent:
                self._log_message("检查更新失败：无法获取版本信息（不影响使用）")
            return

        latest = str(manifest.get('version', '')).strip()
        if parse_version(latest) <= parse_version(VERSION):
            if not silent:
                self._log_message(f"当前已是最新版本 v{VERSION}")
            return

        notes = manifest.get('notes', '')
        url = manifest.get('download_url', '')
        self._dispatcher.post(lambda: self._show_update_dialog(latest, notes, url))

    def _show_update_dialog(self, latest, notes, url):
        dlg = QDialog(self.root)
        dlg.setWindowTitle("发现新版本")
        dlg.setModal(True)
        dlg.setFixedSize(480, 390)
        vl = QVBoxLayout(dlg)
        vl.setContentsMargins(20, 18, 20, 18)
        vl.setSpacing(10)
        vl.addWidget(self._label(f"发现新版本 v{latest}", size=17, bold=True))
        vl.addWidget(self._label(f"当前版本 v{VERSION}　·　升级后自动重启，暂不升级不影响使用",
                                 size=11, object_name='faint'))
        box = QTextEdit()
        box.setObjectName('notesText')
        box.setReadOnly(True)
        box.setFont(self._font(12))
        box.setPlainText(notes or "（本次更新暂无说明）")
        vl.addWidget(box, 1)
        bar = QHBoxLayout()
        bar.setSpacing(10)
        dl_btn = self._btn("打开下载页", width=104, height=36)
        dl_btn.clicked.connect(lambda: webbrowser.open(RELEASES_PAGE))
        bar.addWidget(dl_btn)
        bar.addStretch(1)
        later_btn = self._btn("暂不升级", width=100, height=36)
        later_btn.clicked.connect(dlg.reject)
        up_btn = self._btn("立即升级", kind='primary', width=112, height=36, bold=True)
        up_btn.clicked.connect(lambda: self._start_update(dlg, url))
        bar.addWidget(later_btn)
        bar.addWidget(up_btn)
        vl.addLayout(bar)
        dlg.exec()

    def _start_update(self, dlg, url):
        dlg.close()
        if not url:
            self._log_message("未提供下载地址，已为你打开下载页")
            webbrowser.open(RELEASES_PAGE)
            return
        if not getattr(sys, 'frozen', False):
            self._log_message("源码运行模式无法自动替换，已打开下载页")
            webbrowser.open(url)
            return
        if self._update_installing:
            return
        self._update_installing = True
        self._log_message("开始下载新版本...")
        threading.Thread(target=self._download_worker, args=(url,), daemon=True).start()

    def _download_worker(self, url):
        new_file = os.path.join(tempfile.gettempdir(), 'qqsg_update_new.exe')
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'qqsg-keypresser'})
            with urllib.request.urlopen(req, timeout=30) as resp, open(new_file, 'wb') as f:
                total = int(resp.headers.get('Content-Length') or 0)
                got, last = 0, -1
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        pct = got * 100 // total
                        if pct >= last + 10:
                            last = pct
                            self._log_message(f"下载中... {pct}%")
        except Exception as e:
            self._update_installing = False
            self._log_message(f"下载失败: {e}")
            self._dispatcher.post(lambda: messagebox.showerror(
                "更新失败", "下载失败，请稍后重试，或点击\"打开下载页\"手动下载。"))
            return
        if os.path.getsize(new_file) < 1024 * 1024:
            self._update_installing = False
            self._log_message("下载文件异常，已取消更新")
            return
        self._log_message("下载完成，正在替换并重启...")
        self._dispatcher.post(lambda: self._apply_update(new_file, sys.executable))

    def _apply_update(self, new_file, target):
        bat = os.path.join(tempfile.gettempdir(), 'qqsg_update.bat')
        pid = os.getpid()
        script = f'''@echo off
:wait
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul
if not errorlevel 1 (
    ping -n 2 127.0.0.1 >nul
    goto wait
)
set n=0
:move
move /y "{new_file}" "{target}" >nul 2>nul
if not errorlevel 1 goto done
set /a n+=1
if %n% geq 20 goto fail
ping -n 2 127.0.0.1 >nul
goto move
:done
start "" "{target}"
:fail
del "%~f0"
'''
        try:
            with open(bat, 'w', encoding='mbcs') as f:
                f.write(script)
            DETACHED_PROCESS = 0x00000008
            CREATE_NO_WINDOW = 0x08000000
            subprocess.Popen(['cmd', '/c', bat],
                             creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW,
                             close_fds=True)
        except Exception as e:
            self._update_installing = False
            self._log_message(f"启动更新脚本失败: {e}")
            return
        self._do_exit()

    # ==================== 主界面 ====================

    def _setup_ui(self):
        C = self.C
        self.root.setStyleSheet(self._stylesheet())
        central = QWidget()
        central.setObjectName('central')
        self.root.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(self.WIN_MARGIN, self.WIN_MARGIN,
                                 self.WIN_MARGIN, self.WIN_MARGIN)
        outer.setSpacing(0)

        # ===== 圆角窗口主体 =====
        shell = QFrame()
        shell.setObjectName('windowRoot')
        self._shell = shell
        self._add_shadow(shell, blur=24, dy=6, alpha=170)
        outer.addWidget(shell)
        sl = QVBoxLayout(shell)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)

        # ===== 自绘顶栏：品牌 + 标签页 + 状态 + 窗口控制 =====
        header = _HeaderBar(self.root)
        header.setObjectName('header')
        header.setFixedHeight(56)
        self.header = header
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 0, 10, 0)
        hl.setSpacing(10)
        try:
            tray_png = resource_path(os.path.join('assets', 'tray.png'))
            if os.path.exists(tray_png):
                pix = QPixmap(tray_png).scaled(
                    26, 26, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
                icon_lbl = QLabel()
                icon_lbl.setPixmap(pix)
                icon_lbl.setFixedSize(26, 26)
                icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                hl.addWidget(icon_lbl)
        except Exception:
            pass
        brand_lbl = self._label("QQ三国键盘连按", size=15, bold=True, object_name='brandTitle')
        brand_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hl.addWidget(brand_lbl)
        ver_lbl = self._label(f"v{VERSION}", size=11, object_name='version')
        ver_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hl.addWidget(ver_lbl)
        hl.addSpacing(8)

        tabs = QFrame()
        tabs.setObjectName('tabs')
        tabs.setFixedHeight(42)
        tl = QHBoxLayout(tabs)
        tl.setContentsMargins(4, 4, 4, 4)
        tl.setSpacing(2)
        self._nav_group = QButtonGroup(self.root)
        self._nav_group.setExclusive(True)
        self.nav_keys_btn = self._nav_btn("连按", 'keys')
        self.nav_flow_btn = self._nav_btn("流程编辑器", 'flow')
        for b in (self.nav_keys_btn, self.nav_flow_btn):
            self._nav_group.addButton(b)
            tl.addWidget(b)
        hl.addWidget(tabs, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addStretch(1)

        self.hotkey_badge = self._pill(f"快捷键 {self._hotkey_name}")
        self.lock_badge = self._pill("● 未锁定窗口")
        self.run_badge = self._pill("● 待机")
        for pill in (self.hotkey_badge, self.lock_badge, self.run_badge):
            hl.addWidget(pill)

        self.update_btn = self._btn("检查更新", kind='', width=76, height=28,
                                    font_size=11, object_name='ghostBtn')
        self.update_btn.clicked.connect(lambda: self._check_update(silent=False))
        hl.addWidget(self.update_btn)
        self.settings_btn = self._btn("设置", kind='', width=54, height=28,
                                      font_size=11, object_name='ghostBtn')
        self.settings_btn.clicked.connect(self._open_settings_dialog)
        hl.addWidget(self.settings_btn)

        hl.addSpacing(2)
        sep = QFrame()
        sep.setObjectName('headerSep')
        sep.setFixedSize(1, 18)
        hl.addWidget(sep)
        hl.addSpacing(2)

        self.min_btn = self._win_btn('min', "缩小为监控小窗（双击小窗标题栏或点「展开」回到主窗口）")
        self.min_btn.clicked.connect(self._enter_mini_mode)
        self.close_btn = self._win_btn('close', "关闭到托盘（右键托盘图标退出）")
        self.close_btn.clicked.connect(self._on_close)
        hl.addWidget(self.min_btn)
        hl.addWidget(self.close_btn)
        sl.addWidget(header)

        # ===== 内容区：页面 + 可拖拽日志区 =====
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(16, 10, 16, 6)
        bl.setSpacing(0)
        sl.addWidget(body, 1)

        # 对话框/隐藏区域共享的变量
        self.hotkey_var = _Var(self._hotkey_name)
        self.auto_switch_var = _BoolVar(bool(self.config.get('auto_switch_input', True)))
        countdown_on = (bool(self.config.get('countdown_enabled', False))
                        if self.config.get('countdown_user_set') else False)
        self.countdown_var = _BoolVar(countdown_on)
        self.auto_lock_last_var = _BoolVar(bool(self.config.get('auto_lock_last', True)))
        self.auto_stop_minutes_var = _Var(str(self.config.get('auto_stop_minutes', 0)))
        self.auto_stop_count_var = _Var(str(self.config.get('auto_stop_count', 0)))
        self.grab_rounds_var = _Var(str(self.config.get('grabline_rounds', 60)))
        self.grab_interval_var = _Var(str(self.config.get('grabline_interval', 300)))
        self.grab_backup_var = _Var(str(self.config.get('grabline_backup', '')))
        self.grab_schedule_var = _Var(str(self.config.get('grabline_schedule', '')))
        self.flow_schedule_var = _Var(str(self.config.get('flow_schedule', '')))

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setObjectName('mainSplitter')
        self.splitter.setHandleWidth(8)
        self.splitter.setChildrenCollapsible(False)

        self.stack = QStackedWidget()
        self.stack.setObjectName('pageStack')
        self.page_keys = QWidget()
        self.page_keys.setObjectName('pageKeys')
        self.page_flow = QWidget()
        self.page_flow.setObjectName('pageFlow')
        self.stack.addWidget(self.page_keys)
        self.stack.addWidget(self.page_flow)
        self.stack.setMinimumHeight(360)
        self.splitter.addWidget(self.stack)

        # ===== 运行日志（固定区域，可拖拽分隔条或收起） =====
        self.log_card = QFrame()
        self.log_card.setObjectName('logCard')
        self.log_card.setMinimumHeight(34)
        ll = QVBoxLayout(self.log_card)
        ll.setContentsMargins(14, 6, 14, 8)
        ll.setSpacing(6)
        lhead = QHBoxLayout()
        lhead.setSpacing(8)
        lbar = QFrame()
        lbar.setObjectName('accentBar')
        lbar.setFixedSize(3, 12)
        lhead.addWidget(lbar)
        lhead.addWidget(self._label("运行日志", size=12, bold=True))
        lhead.addStretch(1)
        clear_btn = self._btn("清空", kind='', width=50, height=24,
                              font_size=11, object_name='ghostBtn')
        clear_btn.clicked.connect(self._clear_log)
        lhead.addWidget(clear_btn)
        self.log_toggle_btn = self._btn("收起", kind='', width=50, height=24,
                                        font_size=11, object_name='ghostBtn')
        self.log_toggle_btn.clicked.connect(self._toggle_log)
        lhead.addWidget(self.log_toggle_btn)
        ll.addLayout(lhead)
        self.log_text = QTextEdit()
        self.log_text.setObjectName('logText')
        self.log_text.setReadOnly(True)
        self.log_text.setFont(self._mono(12))
        self.log_text.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.log_text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.log_text.setMinimumHeight(40)
        ll.addWidget(self.log_text, 1)
        self.splitter.addWidget(self.log_card)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        bl.addWidget(self.splitter, 1)

        self._build_page_keys()
        self._build_page_flow()
        self._log_open = True

        # ===== 底部状态栏 =====
        status_bar = QFrame()
        status_bar.setObjectName('statusBar')
        status_bar.setFixedHeight(26)
        sbl = QHBoxLayout(status_bar)
        sbl.setContentsMargins(18, 0, 14, 0)
        sbl.setSpacing(8)
        self.status_dot = QLabel("●")
        self.status_dot.setFont(self._font(9))
        self.status_dot.setStyleSheet(f"color: {C['dim']};")
        sbl.addWidget(self.status_dot)
        self.status_msg = QLabel("就绪")
        self.status_msg.setObjectName('statusMsg')
        self.status_msg.setFont(self._font(11))
        self.status_msg.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_msg.setStyleSheet(f"color: {C['dim']};")
        sbl.addWidget(self.status_msg, 1)
        sl.addWidget(status_bar)

        # ===== 悬浮提示（Toast） =====
        self._toast_label = QLabel(central)
        self._toast_label.setObjectName('toast')
        self._toast_label.setFont(self._font(12))
        self._toast_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._toast_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._toast_label.hide()
        self._toast_effect = QGraphicsOpacityEffect(self._toast_label)
        self._toast_label.setGraphicsEffect(self._toast_effect)
        self._toast_effect.setOpacity(0.0)
        self._toast_anim = QPropertyAnimation(self._toast_effect, b"opacity", self.root)
        self._toast_anim.setDuration(160)
        self._toast_anim.finished.connect(self._on_toast_anim_finished)
        self._toast_timer = QTimer(self.root)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)
        self._toast_seq = 0

        self.splitter.setSizes([476, 104])
        self._show_page('keys', animate=False)

    # ==================== 自绘窗口控制与拖拽 ====================

    def _win_btn(self, kind, tooltip):
        b = QPushButton()
        b.setObjectName('winCloseBtn' if kind == 'close' else 'winBtn')
        b.setFixedSize(30, 26)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tooltip)
        active = '#ffffff' if kind == 'close' else '#eef1f6'
        b.setIcon(self._make_win_icon(kind, '#8b94a7', active))
        b.setIconSize(QSize(16, 16))
        return b

    def _make_win_icon(self, kind, normal_color, active_color):
        def paint(color):
            pm = QPixmap(32, 32)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = QPen(QColor(color))
            pen.setWidthF(2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            if kind == 'min':
                p.drawLine(9, 17, 23, 17)
            else:
                p.drawLine(10, 10, 22, 22)
                p.drawLine(22, 10, 10, 22)
            p.end()
            return pm
        icon = QIcon()
        icon.addPixmap(paint(normal_color), QIcon.Mode.Normal, QIcon.State.Off)
        icon.addPixmap(paint(active_color), QIcon.Mode.Active, QIcon.State.Off)
        icon.addPixmap(paint(active_color), QIcon.Mode.Selected, QIcon.State.Off)
        return icon

    def _show_page(self, name, animate=True):
        pages = {'keys': self.page_keys, 'flow': self.page_flow}
        target = pages.get(name, self.page_keys)
        btn = {'keys': self.nav_keys_btn, 'flow': self.nav_flow_btn}.get(name)
        if btn:
            btn.setChecked(True)
        current = self.stack.currentWidget()
        if current is target:
            return
        if animate and self.root.isVisible() and current is not None:
            pix = current.grab()
            overlay = QLabel(self.stack)
            overlay.setPixmap(pix)
            overlay.setGeometry(self.stack.rect())
            overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            overlay.show()
            overlay.raise_()
            self.stack.setCurrentWidget(target)
            eff = QGraphicsOpacityEffect(overlay)
            overlay.setGraphicsEffect(eff)
            anim = QPropertyAnimation(eff, b"opacity", self.root)
            anim.setDuration(200)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)
            anim.finished.connect(overlay.deleteLater)
            self._page_anim = anim
            anim.start()
        else:
            self.stack.setCurrentWidget(target)

    def _toggle_log(self):
        self._set_log_open(not self._log_open)

    def _set_log_open(self, open_):
        if self._log_open == open_:
            return
        self._log_open = open_
        self.log_toggle_btn.setText("收起" if open_ else "展开")
        total = max(sum(self.splitter.sizes()), 420)
        if open_:
            self.log_text.setVisible(True)
            self.log_toggle_btn.setStyleSheet("")
            h = max(96, min(self._log_expanded_h or 120, 220))
            self.splitter.setSizes([max(total - h, 320), h])
            sb = self.log_text.verticalScrollBar()
            sb.setValue(sb.maximum())
        else:
            cur = self.log_card.height()
            if cur > 60:
                self._log_expanded_h = cur
            self.log_text.setVisible(False)
            self.splitter.setSizes([max(total - 34, 380), 34])

    def _on_splitter_moved(self, pos, index):
        h = self.log_card.height()
        if h > 60:
            self._log_expanded_h = h
            if not self._log_open:
                self._log_open = True
                self.log_toggle_btn.setText("收起")
                self.log_text.setVisible(True)

    def _clear_log(self):
        self.log_text.clear()
        self._log_history.clear()

    def _toast(self, message, kind='info'):
        colors = {
            'info': (self.C['input_hl'], self.C['border_hi'], self.C['fg']),
            'success': ('#16261f', '#2f7d57', '#8fe8b8'),
            'warn': ('#2a2318', '#7a5a26', '#f0c987'),
            'error': ('#2c1a1c', '#7a3a3a', '#f2a0a0'),
        }
        bg, border, fg = colors.get(kind, colors['info'])
        self._toast_label.setText(message)
        self._toast_label.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; border-radius: 16px;"
            f" padding: 8px 18px; color: {fg}; font-size: 12px;")
        self._toast_label.adjustSize()
        central = self.root.centralWidget()
        if central is not None:
            w = self._toast_label.width()
            x = max(12, (central.width() - w) // 2)
            y = (central.height() - self.WIN_MARGIN - 26 - 10
                 - self._toast_label.height() - self.log_card.height())
            self._toast_label.move(x, max(8, y))
        self._toast_label.raise_()
        self._toast_label.show()
        self._toast_seq += 1
        self._toast_timer.stop()
        self._toast_anim.stop()
        self._toast_anim.setDuration(150)
        self._toast_anim.setStartValue(self._toast_effect.opacity())
        self._toast_anim.setEndValue(1.0)
        self._toast_anim.start()
        self._toast_timer.start(1700)

    def _hide_toast(self):
        self._toast_anim.stop()
        self._toast_anim.setDuration(260)
        self._toast_anim.setStartValue(self._toast_effect.opacity())
        self._toast_anim.setEndValue(0.0)
        self._toast_anim.start()

    def _on_toast_anim_finished(self):
        if self._toast_effect.opacity() <= 0.01:
            self._toast_label.hide()

    def _set_lock_status(self, locked):
        self._lock_locked = bool(locked)
        if locked:
            self._style_pill(self.lock_badge, "● 已锁定窗口", self.C['success'])
        else:
            self._style_pill(self.lock_badge, "● 未锁定窗口", self.C['dim'])
        self._update_mini_status()

    def _set_run_status(self, text, color_key=None):
        self._run_state = (text, color_key)
        color = self.C[color_key] if color_key else self.C['dim']
        self._style_pill(self.run_badge, f"● {text}", color)
        self._update_mini_status()
        self._refresh_mini_controls()

    # ==================== 迷你监控小窗 ====================

    def _set_btn_kind(self, btn, kind):
        if btn.property('kind') == kind:
            return
        btn.setProperty('kind', kind)
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _update_mini_status(self):
        if getattr(self, 'mini_lock_badge', None) is None:
            return
        locked = getattr(self, '_lock_locked', False)
        self._style_pill(self.mini_lock_badge, "● 已锁定" if locked else "● 未锁定",
                         self.C['success'] if locked else self.C['dim'])
        text, color_key = getattr(self, '_run_state', ("待机", None))
        color = self.C[color_key] if color_key else self.C['dim']
        self._style_pill(self.mini_run_badge, f"● {text}", color)
        if getattr(self, 'mini_hotkey_label', None) is not None:
            self.mini_hotkey_label.setText(self._hotkey_name)

    def _update_mini_sequence(self, value):
        if getattr(self, 'mini_seq_label', None) is None:
            return
        text = (value or '').strip() or "（未填写）"
        self.mini_seq_label.setText(text)
        self.mini_seq_label.setToolTip(text)

    def _refresh_mini_controls(self):
        if getattr(self, 'mini_main_btn', None) is None:
            return
        running = self.auto_key_presser.is_running()
        paused = self.auto_key_presser.is_paused() if running else False
        countdown = getattr(self, '_countdown_active', False)
        if running:
            self.mini_main_btn.setText("停止连按")
            self._set_btn_kind(self.mini_main_btn, 'danger')
        elif countdown:
            self.mini_main_btn.setText("取消倒计时")
            self._set_btn_kind(self.mini_main_btn, 'danger')
        else:
            self.mini_main_btn.setText("开始连按")
            self._set_btn_kind(self.mini_main_btn, 'primary')
        self.mini_pause_btn.setEnabled(running)
        self.mini_pause_btn.setText("继续" if paused else "暂停")

    def _build_mini_window(self):
        C = self.C
        win = _MiniWindow(self._on_close)
        win.setObjectName('miniWindow')
        win.setWindowTitle("QQ三国连按监控")
        win.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                           Qt.WindowType.WindowStaysOnTopHint |
                           Qt.WindowType.Tool)
        win.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        win.setStyleSheet(self._stylesheet())
        self.MINI_MARGIN = 7
        outer = QVBoxLayout(win)
        outer.setContentsMargins(self.MINI_MARGIN, self.MINI_MARGIN,
                                 self.MINI_MARGIN, self.MINI_MARGIN)
        outer.setSpacing(0)
        shell = QFrame()
        shell.setObjectName('miniRoot')
        self._add_shadow(shell, blur=14, dy=3, alpha=160)
        outer.addWidget(shell)
        sl = QVBoxLayout(shell)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)

        header = _HeaderBar(win, on_double_click=self._expand_to_main)
        header.setObjectName('miniHeader')
        header.setFixedHeight(38)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(10, 0, 6, 0)
        hl.setSpacing(4)
        try:
            tray_png = resource_path(os.path.join('assets', 'tray.png'))
            if os.path.exists(tray_png):
                pix = QPixmap(tray_png).scaled(18, 18, Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation)
                icon_lbl = QLabel()
                icon_lbl.setPixmap(pix)
                icon_lbl.setFixedSize(18, 18)
                icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                hl.addWidget(icon_lbl)
        except Exception:
            pass
        title_lbl = self._label("连按监控", size=13, bold=True, object_name='miniTitle')
        title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hl.addWidget(title_lbl)
        hl.addStretch(1)
        side_btn = self._btn("换边", kind='', width=44, height=24,
                             font_size=11, object_name='smallBtn')
        side_btn.setToolTip("在游戏窗口左右空白区域之间切换")
        side_btn.clicked.connect(self._toggle_mini_side)
        hl.addWidget(side_btn)
        expand_btn = self._btn("展开", kind='', width=44, height=24,
                               font_size=11, object_name='smallBtn')
        expand_btn.setToolTip("打开主窗口调整设置（双击标题栏也可展开）")
        expand_btn.clicked.connect(self._expand_to_main)
        hl.addWidget(expand_btn)
        close_btn = QPushButton()
        close_btn.setObjectName('winCloseBtn')
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip("关闭到托盘")
        close_btn.setIcon(self._make_win_icon('close', '#8b94a7', '#ffffff'))
        close_btn.setIconSize(QSize(13, 13))
        close_btn.clicked.connect(self._on_close)
        hl.addWidget(close_btn)
        sl.addWidget(header)

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(10, 8, 10, 10)
        bl.setSpacing(10)
        sl.addWidget(body, 1)

        # ===== 运行状态 =====
        card, cbody = self._card("运行状态")
        bl.addWidget(card)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.mini_lock_badge = self._pill("● 未锁定")
        self.mini_lock_badge.setFont(self._font(11))
        self.mini_lock_badge.setFixedHeight(26)
        self.mini_run_badge = self._pill("● 待机")
        self.mini_run_badge.setFont(self._font(11))
        self.mini_run_badge.setFixedHeight(26)
        row.addWidget(self.mini_lock_badge)
        row.addWidget(self.mini_run_badge)
        row.addStretch(1)
        cbody.addLayout(row)
        hk_row = QHBoxLayout()
        hk_row.setSpacing(6)
        hk_row.addWidget(self._label("快捷键", size=11, object_name='dim'))
        self.mini_hotkey_label = self._label(self._hotkey_name, size=12, bold=True)
        hk_row.addWidget(self.mini_hotkey_label)
        hk_row.addStretch(1)
        cbody.addLayout(hk_row)
        cbody.addWidget(self._label("当前序列", size=11, object_name='dim'))
        self.mini_seq_label = QLabel("")
        self.mini_seq_label.setFont(self._mono(13, 'bold'))
        self.mini_seq_label.setStyleSheet(f"color: {C['fg']};")
        self.mini_seq_label.setWordWrap(True)
        self.mini_seq_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cbody.addWidget(self.mini_seq_label)

        # ===== 连按控制 =====
        card, cbody = self._card("连按控制")
        bl.addWidget(card)
        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)
        self.mini_main_btn = self._btn("开始连按", kind='primary', height=40,
                                       font_size=14, bold=True)
        self.mini_main_btn.clicked.connect(self._toggle_key_press)
        self.mini_pause_btn = self._btn("暂停", width=70, height=40, font_size=12)
        self.mini_pause_btn.clicked.connect(self._toggle_pause_key_press)
        self.mini_pause_btn.setEnabled(False)
        ctrl.addWidget(self.mini_main_btn, 1)
        ctrl.addWidget(self.mini_pause_btn)
        cbody.addLayout(ctrl)

        # ===== 运行日志 =====
        log_card = QFrame()
        log_card.setObjectName('card')
        ll = QVBoxLayout(log_card)
        ll.setContentsMargins(14, 10, 14, 12)
        ll.setSpacing(6)
        lhead = QHBoxLayout()
        lhead.setSpacing(6)
        lbar = QFrame()
        lbar.setObjectName('accentBar')
        lbar.setFixedSize(3, 12)
        lhead.addWidget(lbar)
        lhead.addWidget(self._label("运行日志", size=12, bold=True))
        lhead.addStretch(1)
        clear_btn = self._btn("清空", kind='', width=44, height=22,
                              font_size=11, object_name='ghostBtn')
        clear_btn.clicked.connect(self._clear_mini_log)
        lhead.addWidget(clear_btn)
        ll.addLayout(lhead)
        self.mini_log_text = QPlainTextEdit()
        self.mini_log_text.setObjectName('miniLog')
        self.mini_log_text.setReadOnly(True)
        self.mini_log_text.setMaximumBlockCount(300)
        self.mini_log_text.setFont(self._mono(12))
        self.mini_log_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.mini_log_text.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.mini_log_text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ll.addWidget(self.mini_log_text, 1)
        bl.addWidget(log_card, 1)

        self._mini_win = win
        self._update_mini_status()
        self.keys_var.trace(lambda v: self._update_mini_sequence(v))
        self._update_mini_sequence(self.keys_var.get())
        if self._log_history:
            for ts, message, _color in self._log_history[-120:]:
                self.mini_log_text.appendPlainText(f"{ts}  {message}")
            sb = self.mini_log_text.verticalScrollBar()
            sb.setValue(sb.maximum())
        self._refresh_mini_controls()

    def _clear_mini_log(self):
        if getattr(self, 'mini_log_text', None) is not None:
            self.mini_log_text.clear()

    def _get_game_window_rect(self):
        """获取游戏窗口屏幕矩形 (left, top, width, height)，已换算为 Qt 逻辑坐标"""
        hwnd = self.auto_key_presser.window_manager.target_hwnd
        if not hwnd:
            try:
                pattern = self.window_pattern_var.get().strip() or 'QQ三国.*线'
                found = get_all_windows_by_title(pattern)
                if found:
                    hwnd = found[0][0]
            except Exception:
                hwnd = None
        if hwnd:
            try:
                left, top, w, h = get_window_rect(hwnd)
                if w > 100 and h > 100:
                    screen = QApplication.primaryScreen()
                    dpr = screen.devicePixelRatio() if screen is not None else 1.0
                    if dpr and abs(dpr - 1.0) > 0.01:
                        left = int(left / dpr)
                        top = int(top / dpr)
                        w = int(w / dpr)
                        h = int(h / dpr)
                    return left, top, w, h
            except Exception:
                pass
        return None

    def _position_mini_window(self):
        """把监控小窗贴到游戏窗口左侧或右侧的桌面空白区域，并填满该空白条"""
        win = self._mini_win
        if win is None:
            return
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        rect = self._get_game_window_rect()
        margin = getattr(self, 'MINI_MARGIN', 7)
        edge = 2
        if rect:
            gx, gy, gw, gh = rect
            left_space = max(0, gx - geo.left())
            right_space = max(0, geo.right() - (gx + gw))
            if self.config.get('mini_side_user_set'):
                prefer = str(self.config.get('mini_side', 'left'))
            else:
                prefer = 'left'
            side = 'right' if prefer == 'right' else 'left'
            if side == 'left' and left_space < 200 and right_space > left_space:
                side = 'right'
            elif side == 'right' and right_space < 200 and left_space > right_space:
                side = 'left'
            space = left_space if side == 'left' else right_space
            if space >= 200:
                total_w = max(236, min(space - edge * 2, 396))
            else:
                total_w = 294
            ref_h = getattr(self, '_mini_ref_height', None) or self.root.height()
            total_h = min(ref_h, geo.height() - 4)
            if side == 'left':
                x = gx - total_w - edge
                if x < geo.left() + edge:
                    x = geo.left() + edge
            else:
                x = gx + gw + edge
                if x + total_w > geo.right() - edge:
                    x = geo.right() - total_w - edge
            ref_y = getattr(self, '_mini_ref_y', None)
            if ref_y is None:
                ref_y = geo.top() + (geo.height() - total_h) // 2
            y = max(geo.top() + edge, min(ref_y, geo.bottom() - total_h - edge))
            if y + total_h > geo.bottom() - edge:
                y = max(geo.top() + edge, geo.bottom() - total_h - edge)
        else:
            total_w = 314
            total_h = min(getattr(self, '_mini_ref_height', None) or self.root.height(),
                          geo.height() - 4)
            side = 'left'
            x = geo.left() + 8
            ref_y = getattr(self, '_mini_ref_y', None)
            if ref_y is None:
                ref_y = geo.top() + (geo.height() - total_h) // 2
            y = max(geo.top() + edge, min(ref_y, geo.bottom() - total_h - edge))
        self._mini_docked_side = side
        win.setFixedSize(int(total_w), int(total_h))
        win.move(int(x), int(y))

    def _toggle_mini_side(self):
        current = getattr(self, '_mini_docked_side', 'left')
        self.config['mini_side'] = 'left' if current == 'right' else 'right'
        self.config['mini_side_user_set'] = True
        self._position_mini_window()
        self.config['mini_side'] = getattr(self, '_mini_docked_side', self.config['mini_side'])
        save_config(self.config)

    def _enter_mini_mode(self):
        if self._mini_win is None:
            self._build_mini_window()
        fg = self.root.frameGeometry()
        self._mini_ref_height = fg.height()
        self._mini_ref_y = fg.y()
        self._mini_active = True
        self.root.hide()
        win = self._mini_win
        self._position_mini_window()
        win.show()
        win.raise_()
        win.activateWindow()
        self._refresh_mini_controls()
        self._update_mini_status()
        self._log_message("已切换到迷你监控小窗（双击标题栏或点「展开」回到主窗口）")

    def _expand_to_main(self):
        if self._mini_win is not None:
            self._mini_win.hide()
        self._mini_active = False
        self.is_window_hidden = False
        self.root.showNormal()
        self.root.raise_()
        self.root.activateWindow()

    # ==================== 设置弹窗 ====================

    def _bind_check(self, var, text):
        cb = QCheckBox(text)
        cb.setFont(self._font(12))
        cb.setCursor(Qt.CursorShape.PointingHandCursor)
        cb.setChecked(bool(var.get()))
        cb.toggled.connect(lambda checked: var.set(bool(checked)))
        var.trace(lambda v: cb.setChecked(bool(v)) if cb.isChecked() != bool(v) else None)
        return cb

    def _bind_edit(self, var, width=None, height=34, mono=False, center=False):
        edit = QLineEdit(str(var.get()))
        if width is not None:
            edit.setFixedWidth(int(width))
        if height is not None:
            edit.setFixedHeight(int(height))
        edit.setFont(self._mono(13, 'bold') if mono else self._font(13))
        if center:
            edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        edit.textChanged.connect(var.set)
        var.trace(lambda v: edit.setText(str(v)) if edit.text() != str(v) else None)
        return edit

    def _persist_settings(self):
        self.config['auto_switch_input'] = bool(self.auto_switch_var.get())
        self.config['countdown_enabled'] = bool(self.countdown_var.get())
        self.config['auto_lock_last'] = bool(self.auto_lock_last_var.get())
        self.config['auto_stop_minutes'] = self.auto_stop_minutes_var.get().strip()
        self.config['auto_stop_count'] = self.auto_stop_count_var.get().strip()
        self.config['grabline_backup'] = self.grab_backup_var.get().strip()
        self.config['grabline_schedule'] = self.grab_schedule_var.get().strip()
        self.config['flow_schedule'] = self.flow_schedule_var.get().strip()
        self.config['grabline_rounds'] = self.grab_rounds_var.get().strip()
        self.config['grabline_interval'] = self.grab_interval_var.get().strip()
        self.config['grabline_target'] = self.grab_line_var.get().strip()
        self.config['window_pattern'] = self.window_pattern_var.get().strip()
        save_config(self.config)

    def _open_settings_dialog(self):
        C = self.C
        dlg = QDialog(self.root)
        dlg.setWindowTitle("设置")
        dlg.setModal(True)
        dlg.setFixedWidth(460)
        vl = QVBoxLayout(dlg)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)
        vl.addWidget(self._label("设置", size=16, bold=True))

        def section(title):
            f = QFrame()
            f.setObjectName('dialogCard')
            lay = QVBoxLayout(f)
            lay.setContentsMargins(16, 12, 16, 14)
            lay.setSpacing(10)
            lay.addWidget(self._label(title, size=12, bold=True, color=C['accent']))
            vl.addWidget(f)
            return lay

        # 全局快捷键
        sec = section("全局快捷键")
        r = QHBoxLayout()
        r.setSpacing(8)
        combo = QComboBox()
        combo.setFont(self._mono(13, 'bold'))
        combo.setFixedHeight(34)
        combo.setFixedWidth(120)
        combo.addItems(self.HOTKEY_CHOICES)
        combo.setCurrentText(self.hotkey_var.get())
        combo.currentTextChanged.connect(self.hotkey_var.set)
        self.hotkey_var.trace(
            lambda v: combo.setCurrentText(str(v)) if combo.currentText() != str(v) else None)
        r.addWidget(combo)
        apply_btn = self._btn("应用", width=72, height=34)
        apply_btn.clicked.connect(self._apply_hotkey)
        r.addWidget(apply_btn)
        r.addStretch(1)
        sec.addLayout(r)
        sec.addWidget(self._label("在游戏窗口内也能按此键开始 / 停止连按", size=11, object_name='faint'))

        # 连按
        sec = section("连按")
        sec.addWidget(self._bind_check(self.auto_switch_var, "自动切换英文输入法"))
        cb_countdown = self._bind_check(self.countdown_var, "开始前 3 秒倒计时（默认关闭，开启后方便切回游戏窗口）")
        cb_countdown.toggled.connect(lambda _c: self.config.__setitem__('countdown_user_set', True))
        sec.addWidget(cb_countdown)
        sec.addWidget(self._bind_check(self.auto_lock_last_var, "启动时自动查找并锁定上次窗口"))
        r = QHBoxLayout()
        r.setSpacing(8)
        r.addWidget(self._label("限时停止(分钟)", size=12, object_name='dim'))
        r.addWidget(self._bind_edit(self.auto_stop_minutes_var, width=56, height=32, mono=True, center=True))
        r.addSpacing(10)
        r.addWidget(self._label("定次停止(次)", size=12, object_name='dim'))
        r.addWidget(self._bind_edit(self.auto_stop_count_var, width=56, height=32, mono=True, center=True))
        r.addWidget(self._label("0 = 不限", size=11, object_name='faint'))
        r.addStretch(1)
        sec.addLayout(r)

        # 抢线
        sec = section("抢线")
        r = QHBoxLayout()
        r.setSpacing(8)
        r.addWidget(self._label("最大轮数", size=12, object_name='dim'))
        r.addWidget(self._bind_edit(self.grab_rounds_var, width=66, height=32, mono=True, center=True))
        r.addSpacing(10)
        r.addWidget(self._label("每轮间隔(ms)", size=12, object_name='dim'))
        r.addWidget(self._bind_edit(self.grab_interval_var, width=66, height=32, mono=True, center=True))
        r.addStretch(1)
        sec.addLayout(r)
        r = QHBoxLayout()
        r.setSpacing(8)
        r.addWidget(self._label("备选线路", size=12, object_name='dim'))
        backup_edit = self._bind_edit(self.grab_backup_var, width=96, height=32, mono=True, center=True)
        backup_edit.setPlaceholderText("如 7,9")
        r.addWidget(backup_edit)
        r.addSpacing(10)
        r.addWidget(self._label("定时开始", size=12, object_name='dim'))
        sched_edit = self._bind_edit(self.grab_schedule_var, width=64, height=32, mono=True, center=True)
        sched_edit.setPlaceholderText("HH:MM")
        r.addWidget(sched_edit)
        r.addWidget(self._label("留空关闭", size=11, object_name='faint'))
        r.addStretch(1)
        sec.addLayout(r)
        r = QHBoxLayout()
        r.setSpacing(8)
        test_btn = self._btn("测试识别", width=84, height=30, font_size=11)
        test_btn.clicked.connect(self._test_grab_ocr)
        r.addWidget(test_btn)
        r.addWidget(self._label("截图并显示 OCR 识别结果，便于适配分辨率", size=11, object_name='faint'))
        r.addStretch(1)
        sec.addLayout(r)

        # 流程
        sec = section("流程")
        r = QHBoxLayout()
        r.setSpacing(8)
        r.addWidget(self._label("定时执行", size=12, object_name='dim'))
        fsched_edit = self._bind_edit(self.flow_schedule_var, width=64, height=32, mono=True, center=True)
        fsched_edit.setPlaceholderText("HH:MM")
        r.addWidget(fsched_edit)
        r.addWidget(self._label("到点执行流程编辑器当前加载的流程，留空关闭", size=11, object_name='faint'))
        r.addStretch(1)
        sec.addLayout(r)

        # 配置
        sec = section("配置")
        r = QHBoxLayout()
        r.setSpacing(8)
        exp_btn = self._btn("导出配置", width=88, height=32, font_size=11)
        exp_btn.clicked.connect(self._export_config)
        r.addWidget(exp_btn)
        imp_btn = self._btn("导入配置", width=88, height=32, font_size=11)
        imp_btn.clicked.connect(self._import_config)
        r.addWidget(imp_btn)
        r.addWidget(self._label("备份/迁移按键序列与全部设置", size=11, object_name='faint'))
        r.addStretch(1)
        sec.addLayout(r)

        bar = QHBoxLayout()
        bar.addStretch(1)
        done_btn = self._btn("完成", kind='primary', width=92, height=34, bold=True)
        done_btn.clicked.connect(dlg.accept)
        bar.addWidget(done_btn)
        vl.addLayout(bar)
        dlg.adjustSize()
        dlg.exec()
        self._persist_settings()

    # ==================== 配置导入导出 ====================

    def _export_config(self):
        self._persist_settings()
        filepath = filedialog.asksaveasfilename(
            title="导出配置", initialdir=APP_DIR,
            defaultextension=".json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not filepath:
            return
        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
            self._log_message(f"配置已导出: {filepath}")
            self._toast("配置已导出", 'success')
        except Exception as e:
            messagebox.showerror("错误", f"导出失败: {e}")

    def _import_config(self):
        filepath = filedialog.askopenfilename(
            title="导入配置", initialdir=APP_DIR,
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not filepath:
            return
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("配置文件格式不正确")
        except Exception as e:
            messagebox.showerror("错误", f"读取配置失败: {e}")
            return
        if not messagebox.askyesno("确认", "导入配置将覆盖当前配置，是否继续？"):
            return
        if not save_config(data):
            messagebox.showerror("错误", "写入配置失败，请检查程序目录权限")
            return
        self._apply_imported_config(data)
        self._log_message(f"配置已导入: {filepath}")
        self._toast("配置已导入并生效", 'success')

    def _apply_imported_config(self, data):
        self.config = data
        self.saved_key_sequences = self._load_key_sequences()
        self._seq_selected_name = None
        self._render_seq_chips()
        saved_hotkey = str(self.config.get('hotkey', '')).upper()
        if saved_hotkey == 'F8' and not self.config.get('hotkey_user_set'):
            saved_hotkey = ''
        name = saved_hotkey if saved_hotkey in self.HOTKEY_VK else 'DELETE'
        self._hotkey_name = name
        self.hotkey_var.set(name)
        if self._hotkey_tid:
            windll.user32.PostThreadMessageW(self._hotkey_tid, 0x0400, 0, 0)
        self._style_pill(self.hotkey_badge, f"快捷键 {name}", self.C['dim'])
        self.auto_switch_var.set(bool(self.config.get('auto_switch_input', True)))
        countdown_on = (bool(self.config.get('countdown_enabled', False))
                        if self.config.get('countdown_user_set') else False)
        self.countdown_var.set(countdown_on)
        self.auto_lock_last_var.set(bool(self.config.get('auto_lock_last', True)))
        self.auto_stop_minutes_var.set(str(self.config.get('auto_stop_minutes', 0)))
        self.auto_stop_count_var.set(str(self.config.get('auto_stop_count', 0)))
        self.background_var.set(bool(self.config.get('background_mode', False)))
        self.grab_bg_var.set(bool(self.config.get('grabline_background', False)))
        self.grab_rounds_var.set(str(self.config.get('grabline_rounds', 60)))
        self.grab_interval_var.set(str(self.config.get('grabline_interval', 300)))
        self.grab_backup_var.set(str(self.config.get('grabline_backup', '')))
        self.grab_schedule_var.set(str(self.config.get('grabline_schedule', '')))
        self.flow_schedule_var.set(str(self.config.get('flow_schedule', '')))
        self.window_pattern_var.set(str(self.config.get('window_pattern', 'QQ三国.*线')))
        try:
            line = int(self.config.get('grabline_target', 1))
        except (TypeError, ValueError):
            line = 1
        if 1 <= line <= 16:
            self.grab_line_combo.setCurrentIndex(line - 1)
        if getattr(self, 'hotkey_btn', None) is not None:
            self.hotkey_btn.setText(f"快捷键 {name}")
        self._update_mini_status()
        self._update_mini_sequence(self.keys_var.get())

    # ==================== 启动自检 / 自动锁定 / 定时任务 ====================

    def _auto_lock_last_window(self):
        if not self.auto_lock_last_var.get():
            return
        pattern = self.window_pattern_var.get().strip()
        if not pattern:
            return
        try:
            found = get_all_windows_by_title(pattern)
        except Exception:
            return
        if not found:
            self._log_message("启动自检：暂未检测到游戏窗口，可稍后手动查找")
            return
        saved = str(self.config.get('last_window_title', ''))
        titles = [t for _, t in found]
        pick = saved if saved in titles else titles[0]
        self.found_windows = found
        self.window_combo.blockSignals(True)
        self.window_combo.clear()
        self.window_combo.addItems(titles)
        self.window_combo.setCurrentIndex(titles.index(pick))
        self.window_combo.blockSignals(False)
        self.window_combo_var.set(pick)
        self._log_message(f"启动自检：自动锁定窗口 {pick}")
        self._lock_window(silent=True)

    def _run_startup_checks(self):
        warnings = []
        if not _is_admin():
            warnings.append("未以管理员权限运行，游戏前台时全局热键可能无效")
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            if self.root.width() > geo.width() or self.root.height() > geo.height():
                warnings.append("屏幕分辨率较小，窗口可能超出屏幕范围")
        if warnings:
            for w in warnings:
                self._log_message(f"启动自检警告: {w}")
        else:
            self._log_message("启动自检通过：管理员权限与屏幕适配正常")
        threading.Thread(target=self._check_ocr_env, daemon=True).start()

    def _check_ocr_env(self):
        try:
            ps = ('[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null; '
                  '$langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | '
                  'ForEach-Object { $_.LanguageTag }; Write-Output ($langs -join ",")')
            out = subprocess.run(['powershell', '-NoProfile', '-Command', ps],
                                 capture_output=True, text=True, timeout=8,
                                 creationflags=0x08000000)
            tags = (out.stdout or '').strip().lower()
            if 'zh-hans' in tags or 'zh-cn' in tags:
                self._log_message("启动自检：Windows 中文 OCR 语言包正常")
            else:
                self._log_message("启动自检警告: 未检测到中文 OCR 语言包，抢线功能可能不可用")
        except Exception:
            pass

    def _check_schedules(self):
        now = time.strftime('%H:%M')
        today = time.strftime('%Y-%m-%d')

        def _norm(text):
            text = (text or '').strip()
            m = re.match(r'^(\d{1,2}):(\d{2})$', text)
            if not m:
                return ''
            hh, mm = int(m.group(1)), int(m.group(2))
            if not (0 <= hh <= 23 and 0 <= mm <= 59):
                return ''
            return f"{hh:02d}:{mm:02d}"

        grab_t = _norm(self.grab_schedule_var.get())
        if grab_t and now == grab_t and self._sched_grab_last != today:
            self._sched_grab_last = today
            if not (self.grab_runner and self.grab_runner.running):
                self._log_message(f"定时任务触发：开始抢线（{grab_t}）")
                self._start_grab()

        flow_t = _norm(self.flow_schedule_var.get())
        if flow_t and now == flow_t and self._sched_flow_last != today:
            self._sched_flow_last = today
            if not self.flow_engine.is_running():
                if self.flow_steps:
                    self._log_message(f"定时任务触发：执行流程（{flow_t}）")
                    self._start_flow()
                else:
                    self._log_message("定时流程：当前没有加载流程，已跳过")

    # ==================== 抢线成功通知与 OCR 测试 ====================

    def _notify_grab_success(self, line):
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            try:
                QApplication.beep()
            except Exception:
                pass
        if self.tray_icon:
            try:
                self.tray_icon.notify(f"已成功进入 {line} 线", "抢线成功")
            except Exception:
                pass

    def _test_grab_ocr(self):
        hwnd = self.auto_key_presser.window_manager.target_hwnd
        if not hwnd:
            messagebox.showwarning("警告", "请先锁定游戏窗口后再测试识别!")
            return
        ocr = None
        used_bg = False
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self.app.processEvents()
            runner = GrabLineRunner(self._log_message)
            runner.target_hwnd = hwnd
            runner.background = bool(self.grab_bg_var.get())
            img, used_bg = runner._capture()
            if img is not None:
                ocr = runner._ocr(img, runner._choose_scale(img))
        except Exception as e:
            QApplication.restoreOverrideCursor()
            messagebox.showerror("错误", f"测试识别失败: {e}")
            return
        finally:
            try:
                QApplication.restoreOverrideCursor()
            except Exception:
                pass
        lines = []
        if img is None:
            lines.append("截图失败：请确认游戏窗口未最小化，且窗口标题匹配正确")
        elif not ocr or not ocr.get('ok'):
            lines.append(f"OCR 失败: {ocr.get('error') if ocr else '无结果'}")
        else:
            lines.append(f"截图尺寸: {ocr.get('size')}，模式: {'后台截图' if used_bg else '前台截图'}")
            lines.append(f"选线面板: {'是' if _ocr_panel_alive(ocr) else '否'}　"
                         f"繁忙弹窗: {'是' if _ocr_busy_popup(ocr) else '否'}")
            try:
                cur_line = int(self.grab_line_var.get())
            except ValueError:
                cur_line = 1
            pos = _find_target_line(ocr, cur_line)
            lines.append(f"目标 {cur_line} 线定位: {pos if pos else '未找到'}")
            lines.append("-" * 40)
            for i, item in enumerate(ocr.get('lines', [])[:30], 1):
                cx, cy = _ocr_center(item)
                lines.append(f"{i:02d}. {item.get('text', '')}  @({cx},{cy})")
        text = '\n'.join(lines)
        self._log_message("OCR 测试识别完成")
        dlg = QDialog(self.root)
        dlg.setWindowTitle("OCR 测试识别结果")
        dlg.setModal(True)
        dlg.setFixedSize(540, 430)
        vl = QVBoxLayout(dlg)
        vl.setContentsMargins(16, 14, 16, 14)
        vl.setSpacing(10)
        vl.addWidget(self._label("OCR 测试识别结果", size=14, bold=True))
        box = QTextEdit()
        box.setObjectName('notesText')
        box.setReadOnly(True)
        box.setFont(self._mono(12))
        box.setPlainText(text)
        vl.addWidget(box, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        close_btn = self._btn("关闭", kind='primary', width=88, height=32, bold=True)
        close_btn.clicked.connect(dlg.accept)
        bar.addWidget(close_btn)
        vl.addLayout(bar)
        dlg.exec()

    # ==================== 页面：连按（含抢线） ====================

    def _build_page_keys(self):
        page = self.page_keys
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 3)
        grid.setRowStretch(0, 5)
        grid.setRowStretch(1, 4)

        # ===== 左上：按键序列 =====
        card, body = self._card("按键序列", "选一个已保存序列，或直接输入", shadow=True)
        grid.addWidget(card, 0, 0)

        self._seq_selected_name = None
        self.seq_chips_area = QScrollArea()
        self.seq_chips_area.setWidgetResizable(True)
        self.seq_chips_area.setFixedHeight(46)
        self.seq_chips_area.setFrameShape(QFrame.Shape.NoFrame)
        self.seq_chips_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.seq_chips_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.seq_chips_area.setStyleSheet(
            "QScrollArea { background-color: #0e1219; border: 1px solid #232a36; border-radius: 10px; }")
        self.seq_chips_container = QWidget()
        self.seq_chips_container.setStyleSheet("background: transparent;")
        self.seq_chips_layout = QHBoxLayout(self.seq_chips_container)
        self.seq_chips_layout.setContentsMargins(8, 4, 8, 4)
        self.seq_chips_layout.setSpacing(6)
        self.seq_chips_area.setWidget(self.seq_chips_container)
        body.addWidget(self.seq_chips_area)
        self._render_seq_chips()

        self.keys_var, self.keys_entry = self._edit_var(
            "", height=64, placeholder="例如 A,B,C 或 A,wait:200,B")
        self.keys_entry.setFont(self._mono(28, 'bold'))
        self.keys_entry.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.keys_entry)

        row = QHBoxLayout()
        row.setSpacing(8)
        save_btn = self._btn("保存为预设", width=112, height=34, bold=True)
        save_btn.clicked.connect(self._save_key_sequence)
        del_btn = self._btn("删除所选", kind='', width=88, height=34, object_name='ghostBtn')
        del_btn.clicked.connect(self._delete_key_sequence)
        row.addWidget(save_btn)
        row.addWidget(del_btn)
        row.addStretch(1)
        row.addWidget(self._label("逗号分隔；wait:200 表示等待 200ms", size=11, object_name='hint'))
        body.addLayout(row)
        body.addStretch(1)

        # ===== 左下：连按控制 =====
        card, body = self._card("连按控制", "开始后可用全局快捷键随时停止", shadow=True)
        grid.addWidget(card, 1, 0)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.start_btn = self._btn("开始连按", kind='primary', height=58, font_size=17, bold=True)
        self.start_btn.clicked.connect(self._start_key_press)
        self._add_glow(self.start_btn)
        self.pause_btn = self._btn("暂停", width=84, height=58, font_size=13)
        self.pause_btn.clicked.connect(self._toggle_pause_key_press)
        self.pause_btn.setEnabled(False)
        self.stop_btn = self._btn("停止连按", kind='danger', width=150, height=58,
                                  font_size=17, bold=True)
        self.stop_btn.clicked.connect(self._stop_key_press)
        self.stop_btn.setEnabled(False)
        btns.addWidget(self.start_btn, 1)
        btns.addWidget(self.pause_btn)
        btns.addWidget(self.stop_btn)
        body.addLayout(btns)

        params = QHBoxLayout()
        params.setSpacing(6)
        self.interval_var, e1 = self._edit_var("20", width=64, height=34, mono=True,
                                               bold=True, center=True)
        self.duration_var, e2 = self._edit_var("10", width=64, height=34, mono=True,
                                               bold=True, center=True)
        self.jitter_var, e3 = self._edit_var("10", width=64, height=34, mono=True,
                                             bold=True, center=True)
        for lbl_text, edit in (("按键间隔", e1), ("按键时长", e2), ("随机抖动", e3)):
            params.addWidget(self._label(lbl_text, size=12, object_name='dim'))
            params.addWidget(edit)
            params.addWidget(self._label("ms", size=11, object_name='faint'))
        params.addStretch(1)
        self.hotkey_btn = self._btn(f"快捷键 {self._hotkey_name}", width=104, height=32,
                                    font_size=11)
        self.hotkey_btn.setToolTip("点击修改全局快捷键（F6–F12 / HOME / END / INSERT / DELETE）")
        self.hotkey_btn.clicked.connect(self._open_settings_dialog)
        params.addWidget(self.hotkey_btn)
        body.addLayout(params)
        body.addStretch(1)

        # ===== 右上：游戏窗口 =====
        card, body = self._card("游戏窗口", shadow=True)
        grid.addWidget(card, 0, 1)
        r1 = QHBoxLayout()
        r1.setSpacing(8)
        self.window_pattern_var, self.window_pattern_entry = self._edit_var(
            str(self.config.get('window_pattern', 'QQ三国.*线')), height=36,
            placeholder="窗口标题匹配")
        r1.addWidget(self.window_pattern_entry, 1)
        self.find_btn = self._btn("查找", width=60, height=36)
        self.find_btn.clicked.connect(self._find_windows)
        r1.addWidget(self.find_btn)
        body.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(8)
        self.window_combo_var = _Var("")
        self.window_combo = QComboBox()
        self.window_combo.setFont(self._font(13))
        self.window_combo.setFixedHeight(36)
        self.window_combo.setPlaceholderText("查找后选择窗口")
        self.window_combo.currentTextChanged.connect(self._on_window_text_changed)
        r2.addWidget(self.window_combo, 1)
        self.lock_btn = self._btn("锁定窗口", kind='primary', width=88, height=36, bold=True)
        self.lock_btn.clicked.connect(self._on_lock_btn_clicked)
        r2.addWidget(self.lock_btn)
        body.addLayout(r2)
        self.found_windows = []
        body.addStretch(1)
        self.window_status_label = self._label("未锁定 · 找到窗口后自动锁定", size=11, object_name='faint')
        body.addWidget(self.window_status_label)

        # ===== 右下：抢线 =====
        card, body = self._card("抢线", "选好线路，一键开始", shadow=True)
        grid.addWidget(card, 1, 1)
        r = QHBoxLayout()
        r.setSpacing(8)
        init_line = int(self.config.get('grabline_target', 1))
        if not (1 <= init_line <= 16):
            init_line = 1
        self.grab_line_var = _Var(str(init_line))
        self.grab_line_combo = QComboBox()
        self.grab_line_combo.setFont(self._mono(14, 'bold'))
        self.grab_line_combo.setFixedHeight(38)
        self.grab_line_combo.setFixedWidth(100)
        self.grab_line_combo.addItems([f"{i} 线" for i in range(1, 17)])
        self.grab_line_combo.setCurrentIndex(init_line - 1)

        def _on_grab_line_changed(idx):
            if idx >= 0:
                self.grab_line_var.set(str(idx + 1))
        self.grab_line_combo.currentIndexChanged.connect(_on_grab_line_changed)
        self.grab_status_label = self._label("待机", size=11, object_name='dim')
        self.grab_btn = self._btn("开始抢线", kind='primary', width=120, height=38, bold=True)
        self.grab_btn.clicked.connect(self._on_grab_btn_clicked)
        self._grab_glow = self._add_glow(self.grab_btn, blur=24, dy=4)
        r.addWidget(self.grab_line_combo)
        r.addWidget(self.grab_status_label)
        r.addStretch(1)
        r.addWidget(self.grab_btn)
        body.addLayout(r)

        r2 = QHBoxLayout()
        r2.setSpacing(8)
        self.grab_bg_var, grab_bg_cb = self._check_var(
            "后台模式", bool(self.config.get('grabline_background', False)),
            on_change=self._on_grab_bg_toggle)
        r2.addWidget(grab_bg_cb)
        r2.addWidget(self._label("不抢前台，被遮挡也能抢线", size=11, object_name='faint'))
        r2.addStretch(1)
        body.addLayout(r2)
        body.addStretch(1)
        body.addWidget(self._label("ESC 开菜单 → 识别选线 → 点击目标线路 → 自动重试", size=11, object_name='faint'))

    def _render_seq_chips(self):
        layout = getattr(self, 'seq_chips_layout', None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        if not self.saved_key_sequences:
            layout.addWidget(self._label("暂无已保存序列，输入按键后点「保存为预设」",
                                         size=12, object_name='faint'))
            layout.addStretch(1)
            return
        for preset in self.saved_key_sequences:
            name = preset['name']
            active = (name == self._seq_selected_name)
            b = self._btn(name, kind='', height=28, font_size=12, bold=active, object_name='chip')
            b.setCheckable(True)
            b.setFixedWidth(self._chip_width(name))
            b.setChecked(active)
            if active:
                b.setStyleSheet(
                    "QPushButton { background-color: #e2ac55; border: 1px solid #f0bd68;"
                    " color: #1a1408; font-weight: bold; border-radius: 8px; padding: 4px 12px; }")
            b.clicked.connect(lambda checked=False, n=name: self._on_seq_preset_selected(n))
            layout.addWidget(b)
        layout.addStretch(1)

    # ==================== 页面：流程编辑器 ====================

    def _build_page_flow(self):
        page = self.page_flow
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        # ===== 流程工具栏 =====
        bar = QFrame()
        bar.setObjectName('card')
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 7, 12, 7)
        bl.setSpacing(8)
        for text, cmd, primary in (("新建", self._new_flow, False),
                                   ("打开", self._load_flow, False),
                                   ("保存", self._save_flow, True),
                                   ("清空", self._clear_flow, False)):
            b = self._btn(text, kind='primary' if primary else 'secondary',
                          width=68, height=32, bold=primary)
            b.clicked.connect(cmd)
            bl.addWidget(b)
        self.record_btn = self._btn("录制", kind='', width=68, height=32,
                                    font_size=11, object_name='ghostBtn')
        self.record_btn.setToolTip("录制键盘与鼠标点击，自动生成流程步骤（需先锁定游戏窗口）")
        self.record_btn.clicked.connect(self._toggle_record_flow)
        bl.addWidget(self.record_btn)
        bl.addStretch(1)
        for text, cmd in (("模板目录", self._open_templates_dir),
                          ("流程目录", self._open_flows_dir)):
            b = self._btn(text, kind='', width=78, height=32, font_size=11, object_name='ghostBtn')
            b.clicked.connect(cmd)
            bl.addWidget(b)
        outer.addWidget(bar)

        # ===== 添加步骤（单行） =====
        add_card = QFrame()
        add_card.setObjectName('card')
        al = QHBoxLayout(add_card)
        al.setContentsMargins(12, 7, 12, 7)
        al.setSpacing(6)
        abar = QFrame()
        abar.setObjectName('accentBar')
        abar.setFixedSize(3, 12)
        al.addWidget(abar)
        al.addWidget(self._label("添加步骤", size=12, bold=True))
        al.addSpacing(4)
        step_buttons = [
            ("图像点击", FlowStep.TYPE_IMAGE_CLICK), ("图像判断", FlowStep.TYPE_IMAGE_CHECK),
            ("键盘按键", FlowStep.TYPE_KEYBOARD), ("鼠标移动", FlowStep.TYPE_MOUSE_MOVE),
            ("鼠标点击", FlowStep.TYPE_MOUSE_CLICK), ("延迟", FlowStep.TYPE_DELAY),
            ("循环开始", FlowStep.TYPE_LOOP_START), ("循环结束", FlowStep.TYPE_LOOP_END),
            ("条件判断", FlowStep.TYPE_CONDITION), ("多分支", FlowStep.TYPE_BRANCH),
        ]
        for text, st in step_buttons:
            b = self._btn(text, kind='', width=74, height=30, font_size=11, object_name='stepBtn')
            b.clicked.connect(lambda checked=False, t=st: self._add_step(t))
            al.addWidget(b)
        al.addStretch(1)
        outer.addWidget(add_card)

        # ===== 流程步骤 =====
        card, body = self._card("流程步骤", "双击编辑")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        outer.addWidget(card, 1)
        self.step_table = _StepTable(0, 4)
        self.step_table.setHorizontalHeaderLabels(['序号', '类型', '描述', '状态'])
        self.step_table.setFont(self._font(12))
        self.step_table.verticalHeader().setVisible(False)
        self.step_table.verticalHeader().setDefaultSectionSize(32)
        self.step_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.step_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.step_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.step_table.setShowGrid(False)
        self.step_table.setAlternatingRowColors(True)
        self.step_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hh = self.step_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.step_table.setColumnWidth(0, 54)
        self.step_table.setColumnWidth(1, 108)
        self.step_table.setColumnWidth(3, 74)
        hh.setHighlightSections(False)
        self.step_table.doubleClicked.connect(self._edit_step)
        self.step_table.rowDropped.connect(self._on_step_row_dropped)
        body.addWidget(self.step_table, 1)

        op = QHBoxLayout()
        op.setSpacing(8)
        for text, cmd in (("上移", self._move_step_up), ("下移", self._move_step_down),
                          ("编辑", self._edit_selected_step), ("复制", self._copy_step),
                          ("粘贴", self._paste_step), ("删除", self._delete_step),
                          ("启用 / 禁用", self._toggle_step_enabled)):
            b = self._btn(text, width=None, height=28, font_size=11)
            b.setMinimumWidth(56)
            b.clicked.connect(cmd)
            op.addWidget(b)
        op.addStretch(1)
        body.addLayout(op)

        # ===== 流程控制（底部工具条） =====
        ctrl = QFrame()
        ctrl.setObjectName('card')
        cl = QVBoxLayout(ctrl)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        row_w = QWidget()
        row = QHBoxLayout(row_w)
        row.setContentsMargins(12, 7, 12, 7)
        row.setSpacing(8)
        self.flow_start_btn = self._btn("执行流程", kind='primary', width=128, height=36, bold=True)
        self.flow_start_btn.clicked.connect(self._start_flow)
        self._add_glow(self.flow_start_btn, blur=24, dy=4)
        self.flow_stop_btn = self._btn("停止流程", kind='danger', width=128, height=36, bold=True)
        self.flow_stop_btn.clicked.connect(self._stop_flow)
        self.flow_stop_btn.setEnabled(False)
        row.addWidget(self.flow_start_btn)
        row.addWidget(self.flow_stop_btn)
        row.addSpacing(6)
        self.background_var, bg_cb = self._check_var(
            "后台模式", bool(self.config.get('background_mode', False)),
            on_change=self._on_background_toggle)
        row.addWidget(bg_cb)
        row.addWidget(self._label("不抢前台，被遮挡也能识别点击", size=11, object_name='faint'))
        row.addStretch(1)
        self._flow_adv_open = False
        self.flow_adv_btn = self._btn("高级选项 ▸", kind='', width=112, height=28,
                                      font_size=11, object_name='ghostBtn')
        self.flow_adv_btn.clicked.connect(self._toggle_flow_adv)
        row.addWidget(self.flow_adv_btn)
        cl.addWidget(row_w)

        self.flow_adv_panel = QWidget()
        al2 = QHBoxLayout(self.flow_adv_panel)
        al2.setContentsMargins(12, 0, 12, 8)
        al2.setSpacing(8)
        al2.addWidget(self._label("默认置信度", size=11, object_name='dim'))
        self.flow_confidence_var, e = self._edit_var("0.8", width=66, height=30,
                                                     mono=True, center=True)
        al2.addWidget(e)
        al2.addSpacing(10)
        al2.addWidget(self._label("循环次数", size=11, object_name='dim'))
        self.flow_loop_count_var, e = self._edit_var("1", width=66, height=30,
                                                     mono=True, center=True)
        al2.addWidget(e)
        al2.addStretch(1)
        self.flow_adv_panel.setVisible(False)
        cl.addWidget(self.flow_adv_panel)
        outer.addWidget(ctrl)

    def _toggle_flow_adv(self):
        self._flow_adv_open = not self._flow_adv_open
        self.flow_adv_panel.setVisible(self._flow_adv_open)
        self.flow_adv_btn.setText("高级选项 ▾" if self._flow_adv_open else "高级选项 ▸")

    def _log_message(self, message):
        def update():
            if any(k in message for k in ('错误', '失败', '异常', '未找到')):
                color = self.C['danger']
                kind = 'error'
            elif '警告' in message:
                color = self.C['warn']
                kind = 'warn'
            elif any(k in message for k in ('已锁定', '已加载', '已保存', '成功', '开始执行', '找到图像', '已点击')):
                color = self.C['success']
                kind = 'success'
            else:
                color = '#c7cedc'
                kind = 'info'
            ts = time.strftime('%H:%M:%S')
            safe = html.escape(message).replace('\n', '<br>')
            self.log_text.append(
                f'<span style="color:#586074">{ts}</span>&nbsp;&nbsp;'
                f'<span style="color:{color}">{safe}</span>')
            self._log_history.append((ts, message, color))
            if len(self._log_history) > 500:
                self._log_history = self._log_history[-500:]
            sb = self.log_text.verticalScrollBar()
            sb.setValue(sb.maximum())
            if getattr(self, 'mini_log_text', None) is not None:
                try:
                    self.mini_log_text.appendPlainText(f"{ts}  {message}")
                    msb = self.mini_log_text.verticalScrollBar()
                    msb.setValue(msb.maximum())
                except Exception:
                    pass
            first_line = message.split('\n')[0]
            self.status_msg.setText(first_line)
            self.status_msg.setToolTip(message)
            bar_color = color if kind != 'info' else self.C['dim']
            self.status_msg.setStyleSheet(f"color: {bar_color};")
            self.status_dot.setStyleSheet(f"color: {bar_color};")
            if not self._log_open and kind in ('error', 'warn'):
                self.log_toggle_btn.setStyleSheet(f"color: {color};")
        self._dispatcher.post(update)

    def _find_windows(self):
        pattern = self.window_pattern_var.get()
        if not pattern:
            messagebox.showwarning("警告", "请输入窗口标题模式!")
            return
        self.found_windows = get_all_windows_by_title(pattern)
        self.window_combo.blockSignals(True)
        self.window_combo.clear()
        if not self.found_windows:
            self.window_combo.blockSignals(False)
            self.window_combo_var.set("")
            self.window_status_label.setText("未找到匹配窗口，请确认游戏已启动")
            self.window_status_label.setStyleSheet(f"color: {self.C['warn']};")
            messagebox.showwarning("警告", f"未找到匹配'{pattern}'的窗口!\n请确保游戏已启动。")
            return
        window_titles = [title for _, title in self.found_windows]
        self.window_combo.addItems(window_titles)
        if len(self.found_windows) == 1:
            self.window_combo.setCurrentIndex(0)
            self.window_combo.blockSignals(False)
            self.window_combo_var.set(window_titles[0])
            self._log_message(f"找到 1 个窗口，自动锁定: {window_titles[0]}")
            self._lock_window()
        else:
            self.window_combo.setCurrentIndex(-1)
            self.window_combo.setPlaceholderText(f"请选择窗口 (找到 {len(self.found_windows)} 个)")
            self.window_combo.blockSignals(False)
            self.window_combo_var.set(f"请选择窗口 (找到 {len(self.found_windows)} 个)")
            self.window_status_label.setText(f"找到 {len(self.found_windows)} 个窗口，请选择后锁定")
            self.window_status_label.setStyleSheet(f"color: {self.C['warn']};")
            self._log_message(f"找到 {len(self.found_windows)} 个窗口，请选择一个后点击锁定")

    def _on_window_text_changed(self, text):
        self.window_combo_var.set(text)
        self._on_window_selected()

    def _on_window_selected(self, event=None):
        selected_title = self.window_combo_var.get()
        if selected_title and not selected_title.startswith("请选择"):
            self._log_message(f"已选择窗口: {selected_title}")

    def _on_lock_btn_clicked(self):
        if self.auto_key_presser.window_manager.target_hwnd:
            self._unlock_window()
        else:
            self._lock_window()

    def _lock_window(self, silent=False):
        selected_title = self.window_combo_var.get()
        if not selected_title or selected_title.startswith("请选择"):
            if not silent:
                messagebox.showwarning("警告", "请先查找并选择一个窗口!")
            return
        hwnd = None
        for h, title in self.found_windows:
            if title == selected_title:
                hwnd = h
                break
        if hwnd:
            self.auto_key_presser.window_manager.target_hwnd = hwnd
            self.auto_key_presser.window_manager.target_title = selected_title
            self.flow_engine.target_hwnd = hwnd
            self.lock_btn.setText("解锁窗口")
            self.find_btn.setEnabled(False)
            self.window_combo.setEnabled(False)
            self._set_lock_status(True)
            self.window_status_label.setText(f"已锁定：{selected_title}")
            self.window_status_label.setStyleSheet(f"color: {self.C['success']};")
            self.config['last_window_title'] = selected_title
            self.config['window_pattern'] = self.window_pattern_var.get().strip()
            save_config(self.config)
            self._log_message(f"已锁定窗口: {selected_title}")
            self._toast(f"已锁定窗口：{selected_title}", 'success')
        else:
            if not silent:
                messagebox.showerror("错误", "无法锁定窗口，请重新查找")

    def _unlock_window(self):
        self.auto_key_presser.window_manager.target_hwnd = None
        self.auto_key_presser.window_manager.target_title = None
        self.flow_engine.target_hwnd = None
        self.lock_btn.setText("锁定窗口")
        self.find_btn.setEnabled(True)
        self.window_combo.setEnabled(True)
        self._set_lock_status(False)
        self.window_status_label.setText("未锁定 · 找到窗口后自动锁定")
        self.window_status_label.setStyleSheet(f"color: {self.C['faint']};")
        self._log_message("已解锁窗口")
        self._toast("已解锁窗口")

    # ==================== 按键序列预设 ====================

    def _parse_sequence(self, keys_str):
        """解析序列：普通按键 或 wait:200（等待毫秒），返回 (steps, 无效token)"""
        if not keys_str or not keys_str.strip():
            return [], None
        steps = []
        for tok in re.split(r'[,;\s]+', keys_str.strip()):
            if not tok:
                continue
            low = tok.lower()
            if low.startswith(('wait:', 'w:', 'delay:')):
                try:
                    ms = int(low.split(':', 1)[1])
                    if ms < 0 or ms > 600000:
                        raise ValueError
                except ValueError:
                    return [], tok
                steps.append(('wait', ms))
                continue
            try:
                get_vk_code(tok)
            except ValueError:
                return [], tok
            steps.append(('key', tok.upper()))
        return steps, None

    def _parse_keys(self, keys_str: str) -> list:
        steps, invalid = self._parse_sequence(keys_str)
        if invalid:
            return []
        return [v for k, v in steps if k == 'key']

    def _seq_preset_names(self):
        return [p['name'] for p in self.saved_key_sequences]

    def _find_sequence_by_name(self, name):
        for p in self.saved_key_sequences:
            if p['name'] == name:
                return p
        return None

    def _chip_width(self, text):
        w = sum(13 if ord(ch) > 127 else 8 for ch in text)
        return max(56, w + 28)

    def _refresh_seq_presets(self, selected=None):
        names = self._seq_preset_names()
        if selected and selected in names:
            self._seq_selected_name = selected
        elif self._seq_selected_name not in names:
            self._seq_selected_name = None
        self._render_seq_chips()

    def _store_key_sequence(self, name, keys, interval=None, duration=None, jitter=None):
        """保存或更新一条按键序列预设，返回 (成功, 错误信息)"""
        name = (name or '').strip()
        keys = (keys or '').strip()
        if not name or not keys:
            return False, '名称和按键序列不能为空'
        entry = {'name': name, 'keys': keys}
        if interval is not None:
            entry['interval'] = int(interval)
        if duration is not None:
            entry['duration'] = int(duration)
        if jitter is not None:
            entry['jitter'] = int(jitter)
        existing = self._find_sequence_by_name(name)
        if existing:
            existing.clear()
            existing.update(entry)
            self._log_message(f"已更新按键序列: {name} = {keys}")
        else:
            self.saved_key_sequences.append(entry)
            self._log_message(f"已保存按键序列: {name} = {keys}")
        self.config['key_sequences'] = self.saved_key_sequences
        if not save_config(self.config):
            return False, '无法写入配置文件，请检查程序目录权限'
        self._refresh_seq_presets(name)
        self._toast(f"已保存序列：{name}", 'success')
        return True, None

    def _save_key_sequence(self):
        steps, invalid = self._parse_sequence(self.keys_var.get().strip())
        if invalid:
            steps = []
        dlg = QDialog(self.root)
        dlg.setWindowTitle("编辑按键序列")
        dlg.setModal(True)
        dlg.setFixedWidth(480)
        vl = QVBoxLayout(dlg)
        vl.setContentsMargins(18, 16, 18, 16)
        vl.setSpacing(10)
        vl.addWidget(self._label("编辑按键序列", size=15, bold=True))

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_row.addWidget(self._label("名称", size=12, object_name='dim'))
        name_edit = QLineEdit("")
        name_edit.setFixedHeight(34)
        name_edit.setFont(self._font(13))
        name_edit.setPlaceholderText("给序列起个名字，如：卡莲花 / 团战")
        if self._seq_selected_name and self._seq_selected_name in self._seq_preset_names():
            name_edit.setText(self._seq_selected_name)
        name_row.addWidget(name_edit, 1)
        vl.addLayout(name_row)

        vl.addWidget(self._label("按键步骤（选中后可上移 / 下移 / 删除）", size=11, object_name='faint'))
        step_list = QListWidget()
        step_list.setFixedHeight(150)
        step_list.setFont(self._mono(13, 'bold'))
        vl.addWidget(step_list)

        def refresh_steps(select=None):
            step_list.clear()
            for st in steps:
                if st[0] == 'wait':
                    step_list.addItem(f"等待 {st[1]} ms")
                else:
                    step_list.addItem(f"按键  {st[1]}")
            if select is not None and 0 <= select < len(steps):
                step_list.setCurrentRow(select)
        refresh_steps(0 if steps else None)

        def move_step(delta):
            idx = step_list.currentRow()
            new_idx = idx + delta
            if idx < 0 or not (0 <= new_idx < len(steps)):
                return
            steps[idx], steps[new_idx] = steps[new_idx], steps[idx]
            refresh_steps(new_idx)

        def remove_step():
            idx = step_list.currentRow()
            if 0 <= idx < len(steps):
                steps.pop(idx)
                refresh_steps(min(idx, len(steps) - 1))

        r = QHBoxLayout()
        r.setSpacing(8)
        for text, fn in (("上移", lambda: move_step(-1)),
                         ("下移", lambda: move_step(1)),
                         ("删除", remove_step)):
            b = self._btn(text, width=64, height=28, font_size=11)
            b.clicked.connect(fn)
            r.addWidget(b)
        r.addStretch(1)
        vl.addLayout(r)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        key_edit = QLineEdit()
        key_edit.setFixedWidth(72)
        key_edit.setFixedHeight(32)
        key_edit.setFont(self._mono(13, 'bold'))
        key_edit.setPlaceholderText("如 A")
        add_row.addWidget(key_edit)
        add_key_btn = self._btn("添加按键", width=74, height=32, font_size=11)
        add_row.addWidget(add_key_btn)
        add_row.addSpacing(8)
        wait_edit = QLineEdit()
        wait_edit.setFixedWidth(64)
        wait_edit.setFixedHeight(32)
        wait_edit.setFont(self._mono(13))
        wait_edit.setPlaceholderText("200")
        add_row.addWidget(wait_edit)
        add_wait_btn = self._btn("添加延时(ms)", width=92, height=32, font_size=11)
        add_row.addWidget(add_wait_btn)
        add_row.addStretch(1)
        vl.addLayout(add_row)

        def add_key():
            text = key_edit.text().strip()
            if not text:
                return
            try:
                get_vk_code(text)
            except ValueError:
                messagebox.showwarning("提示", f"无效的按键: {text}", parent=dlg)
                return
            steps.append(('key', text.upper()))
            key_edit.clear()
            refresh_steps(len(steps) - 1)

        def add_wait():
            text = wait_edit.text().strip()
            try:
                ms = int(text)
                if ms < 0 or ms > 600000:
                    raise ValueError
            except ValueError:
                messagebox.showwarning("提示", "请输入有效的延时毫秒数（0-600000）", parent=dlg)
                return
            steps.append(('wait', ms))
            wait_edit.clear()
            refresh_steps(len(steps) - 1)

        add_key_btn.clicked.connect(add_key)
        add_wait_btn.clicked.connect(add_wait)
        key_edit.returnPressed.connect(add_key)
        wait_edit.returnPressed.connect(add_wait)

        params_row = QHBoxLayout()
        params_row.setSpacing(6)
        for lbl_text, default_val, width in (("间隔(ms)", self.interval_var.get(), 56),
                                             ("时长(ms)", self.duration_var.get(), 56),
                                             ("抖动(ms)", self.jitter_var.get(), 56)):
            params_row.addWidget(self._label(lbl_text, size=11, object_name='dim'))
            e = QLineEdit(str(default_val))
            e.setFixedWidth(width)
            e.setFixedHeight(32)
            e.setFont(self._mono(12, 'bold'))
            e.setAlignment(Qt.AlignmentFlag.AlignCenter)
            params_row.addWidget(e)
            params_row.addSpacing(6)
            if lbl_text.startswith("间隔"):
                interval_edit = e
            elif lbl_text.startswith("时长"):
                duration_edit = e
            else:
                jitter_edit = e
        params_row.addStretch(1)
        vl.addLayout(params_row)
        vl.addWidget(self._label("保存后可点上方名称胶囊快速调用，并自动带出该序列的参数", size=11, object_name='faint'))

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addStretch(1)

        def on_ok():
            name = name_edit.text().strip()
            if not name:
                messagebox.showwarning("提示", "请输入名称", parent=dlg)
                return
            if not steps:
                messagebox.showwarning("提示", "请至少添加一个按键步骤", parent=dlg)
                return
            try:
                interval = int(interval_edit.text().strip() or 20)
                duration = int(duration_edit.text().strip() or 10)
                jitter = int(jitter_edit.text().strip() or 0)
            except ValueError:
                messagebox.showwarning("提示", "参数格式错误，请填写数字", parent=dlg)
                return
            if interval < 10 or duration < 10 or jitter < 0:
                messagebox.showwarning("提示", "按键间隔/时长必须 >= 10ms，抖动 >= 0", parent=dlg)
                return
            keys_str = ','.join(f"wait:{v}" if k == 'wait' else str(v) for k, v in steps)
            ok, err = self._store_key_sequence(name, keys_str, interval, duration, jitter)
            if not ok:
                messagebox.showerror("保存失败", err, parent=dlg)
                return
            self.keys_var.set(keys_str)
            self.interval_var.set(str(interval))
            self.duration_var.set(str(duration))
            self.jitter_var.set(str(jitter))
            dlg.accept()

        ok_btn = self._btn("保存", kind='primary', width=90, height=34, bold=True)
        ok_btn.clicked.connect(on_ok)
        cancel_btn = self._btn("取消", width=90, height=34)
        cancel_btn.clicked.connect(dlg.reject)
        bar.addWidget(ok_btn)
        bar.addWidget(cancel_btn)
        vl.addLayout(bar)
        dlg.adjustSize()
        dlg.exec()

    def _delete_key_sequence(self):
        name = self._seq_selected_name
        preset = self._find_sequence_by_name(name) if name else None
        if not preset:
            messagebox.showinfo("提示", "请先点击选择一个已保存的序列")
            return
        self.saved_key_sequences.remove(preset)
        self.config['key_sequences'] = self.saved_key_sequences
        save_config(self.config)
        self._log_message(f"已删除按键序列: {name}")
        self._toast(f"已删除序列：{name}")
        self._seq_selected_name = None
        self._refresh_seq_presets()

    def _on_seq_preset_selected(self, value):
        preset = self._find_sequence_by_name(value)
        if preset:
            self._seq_selected_name = value
            self.keys_var.set(preset['keys'])
            for key, var in (('interval', self.interval_var),
                             ('duration', self.duration_var),
                             ('jitter', self.jitter_var)):
                if key in preset and preset[key] not in (None, ''):
                    var.set(str(preset[key]))
            self._render_seq_chips()
            self._log_message(f"已选择序列: {value} -> {preset['keys']}")

    # ==================== 连按控制 ====================

    def _start_key_press(self):
        if self.auto_key_presser.is_running() or self._countdown_active:
            return
        if not self.auto_key_presser.window_manager.target_hwnd:
            messagebox.showwarning("警告", "请先锁定游戏窗口!")
            return
        try:
            keys_str = self.keys_var.get()
            steps, invalid = self._parse_sequence(keys_str)
            if invalid:
                messagebox.showerror("错误", f"无效的按键或格式: {invalid}")
                return
            if not steps or not any(k == 'key' for k, _ in steps):
                messagebox.showerror("错误", "请输入至少一个按键!")
                return
            ok, invalid_key = self.auto_key_presser.set_sequence(steps)
            if not ok:
                messagebox.showerror("错误", f"无效的按键: {invalid_key}")
                return
            interval = int(self.interval_var.get())
            duration = int(self.duration_var.get())
            auto_switch = self.auto_switch_var.get()
            jitter = int(self.jitter_var.get())
            if not self.auto_key_presser.set_interval(interval):
                messagebox.showerror("错误", "按键间隔必须 >= 10ms")
                return
            if not self.auto_key_presser.set_press_duration(duration):
                messagebox.showerror("错误", "按键时长必须 >= 10ms")
                return
            try:
                minutes = max(0, int(self.auto_stop_minutes_var.get() or 0))
                max_count = max(0, int(self.auto_stop_count_var.get() or 0))
            except ValueError:
                minutes, max_count = 0, 0
            self.auto_key_presser.set_auto_switch_input(auto_switch)
            self.auto_key_presser.set_jitter(jitter)
            self.auto_key_presser.set_limits(minutes * 60, max_count)
            self.config['auto_switch_input'] = bool(auto_switch)
            self.config['auto_stop_minutes'] = minutes
            self.config['auto_stop_count'] = max_count
            save_config(self.config)
            limit_txt = ''
            if minutes:
                limit_txt += f", 限时={minutes}分钟"
            if max_count:
                limit_txt += f", 定次={max_count}次"
            self._log_message(f"准备启动: 按键序列={keys_str}, 间隔={interval}ms, 时长={duration}ms, 抖动={jitter}ms{limit_txt}")
            if self.countdown_var.get():
                self._begin_countdown(3)
            else:
                self._do_start_key_press()
        except ValueError as e:
            messagebox.showerror("错误", f"参数错误: {e}")

    def _begin_countdown(self, seconds):
        self._countdown_active = True
        self._countdown_left = int(seconds)
        self.start_btn.setEnabled(False)
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._countdown_tick()

    def _countdown_tick(self):
        if not self._countdown_active:
            return
        if self._countdown_left <= 0:
            self._countdown_active = False
            self.start_btn.setText("开始连按")
            self._do_start_key_press()
            return
        left = self._countdown_left
        self.start_btn.setText(f"倒计时 {left}")
        self._set_run_status(f"倒计时 {left}", 'warn')
        self._toast(f"{left} 秒后开始连按…", 'warn')
        self._countdown_left -= 1
        QTimer.singleShot(1000, self._countdown_tick)

    def _cancel_countdown(self):
        if not self._countdown_active:
            return False
        self._countdown_active = False
        self.start_btn.setText("开始连按")
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self._set_run_status("待机")
        self._log_message("已取消启动倒计时")
        return True

    def _do_start_key_press(self):
        self.start_btn.setText("开始连按")
        if self.auto_key_presser.start():
            self.start_btn.setEnabled(False)
            self.pause_btn.setEnabled(True)
            self.pause_btn.setText("暂停")
            self.stop_btn.setEnabled(True)
            self._set_run_status("连按中", 'success')
            self._toast(f"开始连按：{self.keys_var.get()}", 'success')
            self._poll_key_status()
        else:
            self.start_btn.setEnabled(True)
            self.pause_btn.setEnabled(False)
            self.stop_btn.setEnabled(False)
            messagebox.showerror("错误", "启动失败!")

    def _poll_key_status(self):
        if self.auto_key_presser.is_running():
            QTimer.singleShot(300, self._poll_key_status)
        elif not self._countdown_active:
            self.start_btn.setEnabled(True)
            self.start_btn.setText("开始连按")
            self.pause_btn.setEnabled(False)
            self.pause_btn.setText("暂停")
            self.stop_btn.setEnabled(False)
            self._set_run_status("待机")
            reason = getattr(self.auto_key_presser, 'stop_reason', '')
            if reason:
                self._log_message(reason)
                self._toast(reason, 'warn')
                self.auto_key_presser.stop_reason = ''

    def _toggle_pause_key_press(self):
        if not self.auto_key_presser.is_running():
            return
        if self.auto_key_presser.is_paused():
            self.auto_key_presser.resume()
            self.pause_btn.setText("暂停")
            self._set_run_status("连按中", 'success')
            self._toast("已继续连按")
        else:
            self.auto_key_presser.pause()
            self.pause_btn.setText("继续")
            self._set_run_status("已暂停", 'warn')
            self._toast("已暂停连按", 'warn')

    def _stop_key_press(self):
        if self._countdown_active:
            self._cancel_countdown()
            return
        self.auto_key_presser.stop_reason = ''
        self.auto_key_presser.stop()
        self.start_btn.setEnabled(True)
        self.start_btn.setText("开始连按")
        self.pause_btn.setEnabled(False)
        self.pause_btn.setText("暂停")
        self.stop_btn.setEnabled(False)
        self._set_run_status("待机")
        self._toast("已停止连按")

    # ==================== 流程编辑 ====================

    def _new_flow(self):
        if self.flow_steps:
            result = messagebox.askyesnocancel("确认", "当前流程未保存，是否继续？")
            if result is None or not result:
                return
        self.flow_steps = []
        self._refresh_step_list()
        self._log_message("已新建流程")

    def _load_flow(self):
        try:
            os.makedirs(FLOWS_DIR, exist_ok=True)
        except Exception:
            pass
        filepath = filedialog.askopenfilename(
            title="选择流程文件",
            initialdir=FLOWS_DIR,
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")]
        )
        if filepath:
            success, error = self.flow_engine.load_flow_from_file(filepath)
            if success:
                self.flow_steps = self.flow_engine.steps
                self._refresh_step_list()
                self._log_message(f"已加载流程: {filepath}")
            else:
                messagebox.showerror("错误", f"加载流程失败: {error}")

    def _save_flow(self):
        if not self.flow_steps:
            messagebox.showwarning("警告", "流程为空，无法保存")
            return
        try:
            os.makedirs(FLOWS_DIR, exist_ok=True)
        except Exception:
            pass
        filepath = filedialog.asksaveasfilename(
            title="保存流程文件",
            initialdir=FLOWS_DIR,
            defaultextension=".json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")]
        )
        if filepath:
            self.flow_engine.set_steps(self.flow_steps)
            success, error = self.flow_engine.save_flow_to_file(filepath)
            if success:
                self._log_message(f"流程已保存: {filepath}")
                messagebox.showinfo("成功", "流程已保存")
            else:
                messagebox.showerror("错误", f"保存失败: {error}")

    def _clear_flow(self):
        result = messagebox.askyesno("确认", "是否清空当前流程？")
        if result:
            self.flow_steps = []
            self._refresh_step_list()
            self._log_message("流程已清空")

    def _open_flows_dir(self):
        try:
            os.makedirs(FLOWS_DIR, exist_ok=True)
            os.startfile(FLOWS_DIR)
            self._log_message(f"已打开流程目录: {FLOWS_DIR}")
        except Exception as e:
            messagebox.showerror("错误", f"无法打开流程目录: {e}")

    def _open_templates_dir(self):
        try:
            os.makedirs(TEMPLATES_DIR, exist_ok=True)
            os.startfile(TEMPLATES_DIR)
            self._log_message(f"已打开模板目录: {TEMPLATES_DIR}")
        except Exception as e:
            messagebox.showerror("错误", f"无法打开模板目录: {e}")

    def _add_step(self, step_type):
        step = FlowStep(step_type)
        if step_type == FlowStep.TYPE_IMAGE_CLICK:
            step.params = {
                'template_path': '', 'button': 'left', 'clicks': 1,
                'confidence': 0.8, 'delay_before': 0, 'delay_after': 0.5,
                'on_fail': 'continue'
            }
        elif step_type == FlowStep.TYPE_IMAGE_CHECK:
            step.params = {
                'template_path': '', 'confidence': 0.8, 'condition': 'exists',
                'if_true_goto': None, 'if_false_goto': None
            }
        elif step_type == FlowStep.TYPE_KEYBOARD:
            step.params = {
                'key': 'A', 'press_count': 1, 'press_duration': 50, 'interval': 100
            }
        elif step_type == FlowStep.TYPE_MOUSE_MOVE:
            step.params = {'x': 0, 'y': 0, 'duration': 0.2}
        elif step_type == FlowStep.TYPE_MOUSE_CLICK:
            step.params = {'x': 0, 'y': 0, 'button': 'left', 'clicks': 1, 'delay_after': 0.1}
        elif step_type == FlowStep.TYPE_DELAY:
            step.params = {'duration': 1.0}
        elif step_type == FlowStep.TYPE_LOOP_START:
            step.params = {
                'loop_count': 1, 'loop_until_image': '',
                'loop_until_image_confidence': 0.8
            }
        elif step_type == FlowStep.TYPE_LOOP_END:
            step.params = {}
        elif step_type == FlowStep.TYPE_CONDITION:
            step.params = {
                'condition_type': 'image_exists', 'template_path': '',
                'confidence': 0.8, 'true_steps': [], 'false_steps': []
            }
        elif step_type == FlowStep.TYPE_BRANCH:
            step.params = {'branches': [], 'default_steps': []}

        self.flow_steps.append(step)
        self._refresh_step_list()
        self._log_message(f"已添加步骤: {self._get_step_type_name(step_type)}")
        self._edit_step_dialog(len(self.flow_steps) - 1)

    def _get_step_type_name(self, step_type):
        names = {
            FlowStep.TYPE_IMAGE_CLICK: "图像点击",
            FlowStep.TYPE_IMAGE_CHECK: "图像判断",
            FlowStep.TYPE_KEYBOARD: "键盘按键",
            FlowStep.TYPE_MOUSE_MOVE: "鼠标移动",
            FlowStep.TYPE_MOUSE_CLICK: "鼠标点击",
            FlowStep.TYPE_DELAY: "延迟",
            FlowStep.TYPE_LOOP_START: "循环开始",
            FlowStep.TYPE_LOOP_END: "循环结束",
            FlowStep.TYPE_CONDITION: "条件判断",
            FlowStep.TYPE_BRANCH: "多分支"
        }
        return names.get(step_type, step_type)

    def _refresh_step_list(self):
        table = self.step_table
        current = table.currentRow()
        table.setRowCount(len(self.flow_steps))
        for i, step in enumerate(self.flow_steps):
            type_name = self._get_step_type_name(step.step_type)
            desc = self._get_step_description(step)
            status = "启用" if step.enabled else "禁用"
            values = (str(i + 1), type_name, desc, status)
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                if col in (0, 1, 3):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                else:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                if not step.enabled:
                    item.setForeground(QColor(self.C['faint']))
                table.setItem(i, col, item)
        if 0 <= current < len(self.flow_steps):
            table.selectRow(current)

    def _get_step_description(self, step):
        params = step.params
        if step.step_type == FlowStep.TYPE_IMAGE_CLICK:
            path = params.get('template_path', '')
            filename = os.path.basename(path) if path else '未设置'
            return f"点击图像: {filename}"
        elif step.step_type == FlowStep.TYPE_IMAGE_CHECK:
            path = params.get('template_path', '')
            filename = os.path.basename(path) if path else '未设置'
            condition = params.get('condition', 'exists')
            return f"判断图像{'存在' if condition == 'exists' else '不存在'}: {filename}"
        elif step.step_type == FlowStep.TYPE_KEYBOARD:
            key = params.get('key', '')
            count = params.get('press_count', 1)
            return f"按键: {key} ({count}次)"
        elif step.step_type == FlowStep.TYPE_MOUSE_MOVE:
            x = params.get('x', 0)
            y = params.get('y', 0)
            return f"移动到: ({x}, {y})"
        elif step.step_type == FlowStep.TYPE_MOUSE_CLICK:
            x = params.get('x', 0)
            y = params.get('y', 0)
            button = params.get('button', 'left')
            btn_txt = {'left': '左键', 'right': '右键', 'middle': '中键'}.get(button, button)
            return f"点击{btn_txt}: ({x}, {y})"
        elif step.step_type == FlowStep.TYPE_DELAY:
            duration = params.get('duration', 0)
            return f"等待: {duration}秒"
        elif step.step_type == FlowStep.TYPE_LOOP_START:
            count = params.get('loop_count', 1)
            until_image = params.get('loop_until_image', '')
            if until_image:
                return f"循环直到图像: {os.path.basename(until_image)}"
            return f"循环: {count}次"
        elif step.step_type == FlowStep.TYPE_LOOP_END:
            return "循环结束"
        elif step.step_type == FlowStep.TYPE_CONDITION:
            path = params.get('template_path', '')
            filename = os.path.basename(path) if path else '未设置'
            return f"条件判断: {filename}"
        elif step.step_type == FlowStep.TYPE_BRANCH:
            branches = params.get('branches', [])
            return f"多分支: {len(branches)}个分支"
        return ""

    def _edit_step(self, index=None):
        if index is not None and hasattr(index, 'row'):
            row = index.row()
        else:
            row = self.step_table.currentRow()
        if 0 <= row < len(self.flow_steps):
            self._edit_step_dialog(row)

    def _edit_selected_step(self):
        row = self.step_table.currentRow()
        if row < 0:
            messagebox.showwarning("警告", "请先选择要编辑的步骤")
            return
        self._edit_step_dialog(row)

    def _edit_step_dialog(self, index):
        if index < 0 or index >= len(self.flow_steps):
            return
        step = self.flow_steps[index]
        dialog = QDialog(self.root)
        dialog.setWindowTitle(f"编辑步骤 - {self._get_step_type_name(step.step_type)}")
        dialog.setModal(True)
        self._dialog_vars = []
        vl = QVBoxLayout(dialog)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(12)
        form_frame = QFrame()
        form_frame.setObjectName('dialogCard')
        form = QGridLayout(form_frame)
        form.setContentsMargins(14, 12, 14, 12)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setColumnStretch(1, 1)
        row = 0

        if step.step_type == FlowStep.TYPE_IMAGE_CLICK:
            self._add_entry(form, row, "模板图像:", step.params, 'template_path', is_file=True); row += 1
            self._add_combo(form, row, step.params, 'button', ['left', 'right', 'middle'], label="鼠标按钮:"); row += 1
            self._add_entry(form, row, "点击次数:", step.params, 'clicks', kind='int'); row += 1
            self._add_entry(form, row, "置信度:", step.params, 'confidence', kind='float'); row += 1
            self._add_entry(form, row, "前置延迟(秒):", step.params, 'delay_before', kind='float'); row += 1
            self._add_entry(form, row, "后置延迟(秒):", step.params, 'delay_after', kind='float'); row += 1
            self._add_combo(form, row, step.params, 'on_fail', ['continue', 'break'], label="失败时:")
        elif step.step_type == FlowStep.TYPE_IMAGE_CHECK:
            self._add_entry(form, row, "模板图像:", step.params, 'template_path', is_file=True); row += 1
            self._add_entry(form, row, "置信度:", step.params, 'confidence', kind='float'); row += 1
            self._add_combo(form, row, step.params, 'condition', ['exists', 'not_exists'], label="条件:"); row += 1
            self._add_entry(form, row, "真时跳转索引:", step.params, 'if_true_goto', kind='int_or_none'); row += 1
            self._add_entry(form, row, "假时跳转索引:", step.params, 'if_false_goto', kind='int_or_none')
        elif step.step_type == FlowStep.TYPE_KEYBOARD:
            self._add_entry(form, row, "按键:", step.params, 'key'); row += 1
            self._add_entry(form, row, "按键次数:", step.params, 'press_count', kind='int'); row += 1
            self._add_entry(form, row, "按键时长(ms):", step.params, 'press_duration', kind='int'); row += 1
            self._add_entry(form, row, "按键间隔(ms):", step.params, 'interval', kind='int')
        elif step.step_type == FlowStep.TYPE_MOUSE_MOVE:
            self._add_entry(form, row, "X坐标:", step.params, 'x', kind='int'); row += 1
            self._add_entry(form, row, "Y坐标:", step.params, 'y', kind='int'); row += 1
            self._add_entry(form, row, "移动时长(秒):", step.params, 'duration', kind='float')
        elif step.step_type == FlowStep.TYPE_MOUSE_CLICK:
            self._add_entry(form, row, "客户区X:", step.params, 'x', kind='int'); row += 1
            self._add_entry(form, row, "客户区Y:", step.params, 'y', kind='int'); row += 1
            self._add_combo(form, row, step.params, 'button', ['left', 'right', 'middle'], label="鼠标按钮:"); row += 1
            self._add_entry(form, row, "点击次数:", step.params, 'clicks', kind='int'); row += 1
            self._add_entry(form, row, "后置延迟(秒):", step.params, 'delay_after', kind='float')
        elif step.step_type == FlowStep.TYPE_DELAY:
            self._add_entry(form, row, "延迟时长(秒):", step.params, 'duration', kind='float')
        elif step.step_type == FlowStep.TYPE_LOOP_START:
            self._add_entry(form, row, "循环次数(0=无限):", step.params, 'loop_count', kind='int'); row += 1
            self._add_entry(form, row, "循环直到图像:", step.params, 'loop_until_image', is_file=True); row += 1
            self._add_entry(form, row, "图像置信度:", step.params, 'loop_until_image_confidence', kind='float')
        elif step.step_type == FlowStep.TYPE_LOOP_END:
            lbl = self._label("循环结束标记，无需配置", size=13, object_name='dim')
            form.addWidget(lbl, 0, 0, 1, 3)
        elif step.step_type == FlowStep.TYPE_CONDITION:
            self._add_entry(form, row, "模板图像:", step.params, 'template_path', is_file=True); row += 1
            self._add_combo(form, row, step.params, 'condition_type', ['image_exists', 'image_not_exists'], label="条件类型:"); row += 1
            self._add_entry(form, row, "置信度:", step.params, 'confidence', kind='float'); row += 1
            lbl = self._label("真/假分支需在高级编辑器中配置", size=12, object_name='faint')
            form.addWidget(lbl, row, 0, 1, 3)
        elif step.step_type == FlowStep.TYPE_BRANCH:
            lbl = self._label("多分支需在高级编辑器中配置", size=13, object_name='dim')
            form.addWidget(lbl, 0, 0, 1, 3)
        vl.addWidget(form_frame)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch(1)

        def on_ok():
            for key, var, kind in self._dialog_vars:
                raw = str(var.get()).strip()
                try:
                    if kind == 'int':
                        step.params[key] = int(raw)
                    elif kind == 'float':
                        step.params[key] = float(raw)
                    elif kind == 'int_or_none':
                        step.params[key] = int(raw) if raw else None
                    else:
                        step.params[key] = raw
                except ValueError:
                    pass
            dialog.accept()
            self._refresh_step_list()
            self._log_message(f"已更新步骤: {self._get_step_type_name(step.step_type)}")

        ok_btn = self._btn("确定", kind='primary', width=110, height=34, bold=True)
        ok_btn.clicked.connect(on_ok)
        cancel_btn = self._btn("取消", width=110, height=34)
        cancel_btn.clicked.connect(dialog.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        vl.addLayout(btn_row)
        dialog.setMinimumWidth(540)
        dialog.adjustSize()
        dialog.exec()

    def _add_entry(self, layout, row, label, params, key, is_file=False, kind='str'):
        layout.addWidget(self._label(label, size=13), row, 0)
        var = _Var('' if params.get(key) is None else str(params.get(key, '')))
        if is_file:
            images = list_template_images()
            combo = QComboBox()
            combo.setEditable(True)
            combo.setFont(self._font(13))
            combo.setFixedHeight(32)
            combo.addItems(images or [''])
            combo.setCurrentText(var.get())
            combo.currentTextChanged.connect(var.set)
            var.trace(lambda v, c=combo: c.setCurrentText(str(v)) if c.currentText() != str(v) else None)
            layout.addWidget(combo, row, 1)
            refresh_btn = self._btn("刷新", width=56, height=32)

            def refresh():
                cur = combo.currentText()
                combo.blockSignals(True)
                combo.clear()
                combo.addItems(list_template_images() or [''])
                combo.setCurrentText(cur)
                combo.blockSignals(False)
                self._log_message("已刷新模板图片列表")

            refresh_btn.clicked.connect(refresh)
            layout.addWidget(refresh_btn, row, 2)
        else:
            edit = QLineEdit(var.get())
            edit.setFixedHeight(32)
            edit.setFont(self._font(13))
            edit.textChanged.connect(var.set)
            var.trace(lambda v, e=edit: e.setText(str(v)) if e.text() != str(v) else None)
            layout.addWidget(edit, row, 1)
        self._dialog_vars.append((key, var, kind))

    def _add_combo(self, layout, row, params, key, values, label=""):
        layout.addWidget(self._label(label, size=13), row, 0)
        var = _Var(str(params.get(key, values[0])))
        combo = QComboBox()
        combo.setFont(self._font(13))
        combo.setFixedHeight(32)
        combo.addItems([str(v) for v in values])
        combo.setCurrentText(str(params.get(key, values[0])))
        combo.currentTextChanged.connect(var.set)
        var.trace(lambda v, c=combo: c.setCurrentText(str(v)) if c.currentText() != str(v) else None)
        layout.addWidget(combo, row, 1)
        self._dialog_vars.append((key, var, 'str'))

    def _copy_step(self):
        index = self.step_table.currentRow()
        if not (0 <= index < len(self.flow_steps)):
            messagebox.showwarning("警告", "请先选择要复制的步骤")
            return
        self._step_clipboard = copy.deepcopy(self.flow_steps[index].to_dict())
        self._log_message(f"已复制步骤 {index + 1}")
        self._toast(f"已复制步骤 {index + 1}")

    def _paste_step(self):
        if not self._step_clipboard:
            messagebox.showinfo("提示", "剪贴板为空，请先复制步骤")
            return
        step = FlowStep.from_dict(copy.deepcopy(self._step_clipboard))
        index = self.step_table.currentRow()
        insert_at = index + 1 if 0 <= index < len(self.flow_steps) else len(self.flow_steps)
        self.flow_steps.insert(insert_at, step)
        self._refresh_step_list()
        self.step_table.selectRow(insert_at)
        self._log_message(f"已粘贴步骤到第 {insert_at + 1} 位")
        self._toast("已粘贴步骤")

    def _on_step_row_dropped(self, src, dst):
        if src == dst:
            return
        if not (0 <= src < len(self.flow_steps)) or not (0 <= dst < len(self.flow_steps)):
            return
        step = self.flow_steps.pop(src)
        self.flow_steps.insert(dst, step)
        self._refresh_step_list()
        self.step_table.selectRow(dst)
        self._log_message(f"已移动步骤 {src + 1} → {dst + 1}")

    def _move_step_up(self):
        index = self.step_table.currentRow()
        if 0 < index < len(self.flow_steps):
            self.flow_steps[index], self.flow_steps[index - 1] = \
                self.flow_steps[index - 1], self.flow_steps[index]
            self._refresh_step_list()
            self.step_table.selectRow(index - 1)

    def _move_step_down(self):
        index = self.step_table.currentRow()
        if 0 <= index < len(self.flow_steps) - 1:
            self.flow_steps[index], self.flow_steps[index + 1] = \
                self.flow_steps[index + 1], self.flow_steps[index]
            self._refresh_step_list()
            self.step_table.selectRow(index + 1)

    def _delete_step(self):
        index = self.step_table.currentRow()
        if 0 <= index < len(self.flow_steps):
            result = messagebox.askyesno("确认", f"是否删除步骤 {index + 1}？")
            if result:
                self.flow_steps.pop(index)
                self._refresh_step_list()
                self._log_message(f"已删除步骤 {index + 1}")

    def _toggle_step_enabled(self):
        index = self.step_table.currentRow()
        if 0 <= index < len(self.flow_steps):
            self.flow_steps[index].enabled = not self.flow_steps[index].enabled
            self._refresh_step_list()
            status = "启用" if self.flow_steps[index].enabled else "禁用"
            self._log_message(f"步骤 {index + 1} 已{status}")

    # ==================== 流程执行 ====================

    def _start_flow(self):
        if self.flow_engine.is_running():
            return
        if not self.flow_steps:
            messagebox.showwarning("警告", "流程为空，请先添加步骤!")
            return
        try:
            confidence = float(self.flow_confidence_var.get())
            loop_count = int(self.flow_loop_count_var.get())
        except ValueError:
            messagebox.showerror("错误", "参数格式错误")
            return
        self.flow_engine = FlowEngine(confidence_threshold=confidence)
        self.flow_engine.set_debug_callback(self._log_message)
        self.flow_engine.set_step_callback(self._on_flow_step)
        self.flow_engine.set_steps(self.flow_steps)
        self.flow_engine.background_mode = bool(self.background_var.get())
        if self.auto_key_presser.window_manager.target_hwnd:
            self.flow_engine.target_hwnd = self.auto_key_presser.window_manager.target_hwnd
        if self.flow_engine.background_mode and not self.flow_engine.target_hwnd:
            self._log_message("警告: 后台模式需要先锁定游戏窗口，将按前台模式执行")
            self.flow_engine.background_mode = False
        if self.flow_engine.start(loop_count=loop_count):
            self.flow_start_btn.setEnabled(False)
            self.flow_stop_btn.setEnabled(True)
            self._set_run_status("流程执行中", 'accent')
            self._log_message(f"流程开始执行，循环次数: {loop_count if loop_count > 0 else '无限'}")
            self._set_log_open(True)
            self._toast("开始执行流程", 'success')
            self._poll_flow_status()
        else:
            messagebox.showerror("错误", "流程启动失败!")

    def _on_flow_step(self, idx):
        def update():
            if 0 <= idx < self.step_table.rowCount():
                self.step_table.selectRow(idx)
                item = self.step_table.item(idx, 0)
                if item is not None:
                    self.step_table.scrollToItem(item)
                self._set_run_status(f"流程执行中 · 步骤 {idx + 1}", 'accent')
            elif idx < 0:
                self.step_table.clearSelection()
        self._dispatcher.post(update)

    def _poll_flow_status(self):
        if self.flow_engine.is_running():
            QTimer.singleShot(500, self._poll_flow_status)
        else:
            self.flow_start_btn.setEnabled(True)
            self.flow_stop_btn.setEnabled(False)
            self.step_table.clearSelection()
            self._set_run_status("待机")

    def _stop_flow(self):
        self.flow_engine.stop()
        self.flow_start_btn.setEnabled(True)
        self.flow_stop_btn.setEnabled(False)
        self.step_table.clearSelection()
        self._set_run_status("待机")
        self._log_message("流程已停止")
        self._toast("流程已停止")

    # ==================== 流程录制 ====================

    def _toggle_record_flow(self):
        if self._recorder and self._recorder.running:
            self._stop_record_flow()
        else:
            self._start_record_flow()

    def _start_record_flow(self):
        hwnd = self.auto_key_presser.window_manager.target_hwnd
        if not hwnd:
            messagebox.showwarning("警告", "录制前请先在「连按」页锁定游戏窗口!")
            return
        geo = self.root.frameGeometry()
        ignore = (geo.x(), geo.y(), geo.width(), geo.height())
        self._recorder = FlowRecorder(hwnd, ignore_rect=ignore)
        self._recorder.start()
        self.record_btn.setText("停止录制")
        self.record_btn.setProperty('kind', 'danger')
        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)
        self._set_run_status("录制中", 'danger')
        self._log_message("开始录制：切到游戏窗口操作，完成后点「停止录制」")
        self._toast("开始录制，操作完成后回来点停止", 'warn')

    def _stop_record_flow(self):
        if not self._recorder:
            return
        events = self._recorder.stop()
        steps = self._recorder.events_to_steps(events)
        self._recorder = None
        self.record_btn.setText("录制")
        self.record_btn.setProperty('kind', '')
        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)
        self._set_run_status("待机")
        if steps:
            self.flow_steps.extend(steps)
            self._refresh_step_list()
            self._log_message(f"录制完成，已添加 {len(steps)} 个步骤")
            self._toast(f"录制完成，共 {len(steps)} 步", 'success')
        else:
            self._log_message("录制结束，未记录到操作")
            self._toast("未记录到操作")

    # ==================== 抢线 ====================

    def _on_grab_btn_clicked(self):
        if self.grab_runner and self.grab_runner.running:
            self._stop_grab()
        else:
            self._start_grab()

    def _set_grab_btn_state(self, running):
        if running:
            self.grab_btn.setText("停止抢线")
            self.grab_btn.setProperty('kind', 'danger')
            self._grab_glow.setColor(QColor(228, 92, 92, 85))
        else:
            self.grab_btn.setText("开始抢线")
            self.grab_btn.setProperty('kind', 'primary')
            self._grab_glow.setColor(QColor(226, 172, 85, 95))
        self.grab_btn.style().unpolish(self.grab_btn)
        self.grab_btn.style().polish(self.grab_btn)

    def _on_grab_bg_toggle(self):
        self.config['grabline_background'] = bool(self.grab_bg_var.get())
        save_config(self.config)

    def _on_background_toggle(self):
        enabled = bool(self.background_var.get())
        self.config['background_mode'] = enabled
        save_config(self.config)
        if enabled:
            self._log_message("已开启后台模式：流程执行时不切换前台窗口")
        else:
            self._log_message("已关闭后台模式：流程执行时使用前台模式")

    def _start_grab(self):
        if self.grab_runner and self.grab_runner.running:
            return
        hwnd = self.auto_key_presser.window_manager.target_hwnd
        if not hwnd:
            messagebox.showwarning("警告", "请先在「连按」页锁定游戏窗口!")
            return
        try:
            target_line = int(self.grab_line_var.get())
            max_rounds = int(self.grab_rounds_var.get())
            interval_ms = int(self.grab_interval_var.get())
            if not (1 <= target_line <= 16):
                raise ValueError("线路范围 1-16")
            if max_rounds < 1 or interval_ms < 0:
                raise ValueError("参数无效")
            backup_lines = []
            for part in re.split(r'[,;\s]+', (self.grab_backup_var.get() or '').strip()):
                if not part:
                    continue
                n = int(part)
                if not (1 <= n <= 16):
                    raise ValueError("备选线路范围 1-16")
                if n != target_line and n not in backup_lines:
                    backup_lines.append(n)
        except ValueError as e:
            messagebox.showerror("错误", f"参数格式错误: {e}")
            return
        self.config['grabline_target'] = target_line
        self.config['grabline_rounds'] = max_rounds
        self.config['grabline_interval'] = interval_ms
        self.config['grabline_background'] = bool(self.grab_bg_var.get())
        self.config['grabline_backup'] = (self.grab_backup_var.get() or '').strip()
        save_config(self.config)
        self.grab_runner = GrabLineRunner(self._log_message)
        self.grab_runner.start(hwnd, target_line, max_rounds, interval_ms,
                               self.grab_bg_var.get(), backup_lines=backup_lines)
        self._set_grab_btn_state(True)
        self.grab_status_label.setText("抢线中...")
        self.grab_status_label.setStyleSheet(f"color: {self.C['accent']};")
        self._set_run_status("抢线中", 'accent')
        self._set_log_open(True)
        self._toast(f"开始抢线：{target_line} 线", 'success')
        self._poll_grab_status()

    def _poll_grab_status(self):
        if self.grab_runner and self.grab_runner.running:
            QTimer.singleShot(300, self._poll_grab_status)
        else:
            self._set_grab_btn_state(False)
            runner = self.grab_runner
            if runner is not None and getattr(runner, 'success', False):
                line = getattr(runner, 'success_line', None) or self.grab_line_var.get()
                self.grab_status_label.setText(f"成功：{line} 线")
                self.grab_status_label.setStyleSheet(f"color: {self.C['success']};")
                self._toast(f"抢线成功：已进入 {line} 线", 'success')
                self._notify_grab_success(line)
            else:
                self.grab_status_label.setText("待机")
                self.grab_status_label.setStyleSheet(f"color: {self.C['dim']};")
            self._set_run_status("待机")

    def _stop_grab(self):
        if self.grab_runner:
            self.grab_runner.stop()
        self.grab_status_label.setText("停止中...")
        self.grab_status_label.setStyleSheet(f"color: {self.C['dim']};")
        self._toast("已停止抢线")

    def run(self):
        self.root.show()
        self.app.exec()


def _is_admin():
    try:
        return bool(windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _relaunch_as_admin():
    """以管理员权限重启当前脚本；返回 True 表示新进程已启动，当前进程应退出"""
    try:
        script = os.path.abspath(sys.argv[0])
        ret = windll.shell32.ShellExecuteW(None, 'runas', sys.executable,
                                           f'"{script}" --no-admin', None, 1)
        return ret > 32
    except Exception:
        return False


_SINGLE_INSTANCE_MUTEX = None


def _acquire_single_instance():
    """命名互斥锁：避免重复启动导致全局热键冲突"""
    global _SINGLE_INSTANCE_MUTEX
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, 'Local\\QQSG_KeyPresser_SingleInstance')
        if not handle:
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            return False
        _SINGLE_INSTANCE_MUTEX = handle
        return True
    except Exception:
        return True


if __name__ == "__main__":
    if "--no-admin" not in sys.argv and not _is_admin():
        if _relaunch_as_admin():
            sys.exit()
    if not _acquire_single_instance():
        try:
            windll.user32.MessageBoxW(
                None, "程序已在运行中，请查看任务栏或右下角托盘图标。",
                "QQ三国键盘连按", 0x40)
        except Exception:
            pass
        sys.exit(0)
    app = KeyPresserGUI()
    app.run()
