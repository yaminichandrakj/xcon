"""
XCon Utility - test, remap and drive Windows with an Xbox-style controller. Fully offline.

Zero dependencies: Python 3.9+ standard library only.
  * Reads XInput controllers (Xbox and anything that presents as one) via ctypes.
  * Drives the mouse and keyboard through the Win32 SendInput API.
  * Serves a local control panel on http://127.0.0.1:47821 (opened in an
    Edge/Chrome app window) for button mapping and tuning.

Usage:
  pythonw xcon.py            start engine + open the control panel
  pythonw xcon.py --no-ui    start engine only (e.g. at sign-in)
  python  xcon.py --demo     simulated controller, sends no real input
Running it again while it is already running just reopens the control panel.
"""

import collections
import copy
import ctypes
import json
import math
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import re
import urllib.request
import webbrowser
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def start_fresh(argv):
    """Start an XCon.exe as a program of its own. Without this, an exe started by another XCon
    counts as part of it and shares its temporary files, which vanish when the first one closes."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env["XCON_FRESH"] = "1"
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen(argv, close_fds=True, env=env, cwd=os.path.dirname(os.path.abspath(argv[0])),
                     creationflags=0x00000008)      # DETACHED_PROCESS


if getattr(sys, "frozen", False) and "--after-update" in sys.argv and "XCON_FRESH" not in os.environ:
    start_fresh([sys.executable] + sys.argv[1:])    # updated by 4.7.0 or 4.8.0, which got this wrong
    os._exit(0)

try:
    import devices as devices_mod
except Exception:  # identification is optional
    devices_mod = None

APP_NAME = "XCon"
VERSION = "4.8.3"
REPO_URL = "https://github.com/yaminichandrakj/xcon"
PORT = int(os.environ.get("XCON_PORT", "47821"))   # override for side-by-side testing
FROZEN = getattr(sys, "frozen", False)   # running as the packaged XCon.exe
# RES: bundled read-only files (ui/). HERE: where settings live (next to the .exe or script).
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
UI_FILE = os.path.join(RES, "ui", "index.html")
ASSET_DIR = os.path.join(RES, "ui", "assets")
ICON_FILE = os.path.join(ASSET_DIR, "xcon.ico")
# Settings live in the registry (HKCU\Software\XCon), so XCon never creates files.
REG_KEY = os.environ.get("XCON_REG_KEY", r"Software\XCon")   # tests point this elsewhere
REG_VALUE = "Settings"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
SETTINGS_WHERE = "HKEY_CURRENT_USER\\" + REG_KEY


def _legacy_config_files():
    """Settings files written by older versions (Padkit / PadPilot / PadPointer / early XCon)."""
    dirs = [HERE, os.path.dirname(os.path.abspath(__file__)),
            os.path.join(os.environ.get("APPDATA") or HERE, "XCon")]
    names = ("xcon_config.json", "padkit_config.json", "padpilot_config.json", "padpointer_config.json")
    seen, out = set(), []
    for d in dirs:
        for n in names:
            fp = os.path.normcase(os.path.join(d, n))
            if fp not in seen and os.path.isfile(fp):
                seen.add(fp)
                out.append(os.path.join(d, n))
    out.sort(key=lambda fp: os.path.getmtime(fp), reverse=True)   # newest first
    return out


# --------------------------------------------------------------------------
# Defaults
# --------------------------------------------------------------------------

BUTTON_IDS = ["A", "B", "X", "Y", "LB", "RB", "LT", "RT", "BACK", "START",
              "GUIDE", "L3", "R3", "DUP", "DDOWN", "DLEFT", "DRIGHT"]

DEFAULT_PROFILE = {
    "leftStick": {"mode": "cursor", "deadzone": 0.14, "outer": 0.95,
                  "invertX": False, "invertY": False},
    "rightStick": {"mode": "scroll", "deadzone": 0.18, "outer": 0.95,
                   "invertX": False, "invertY": False},
    "pointer": {"speed": 1500, "curve": 2.2, "accel": 1.6, "accelRamp": 0.7,
                "precision": 0.3, "turbo": 2.2},
    "scroll": {"speed": 14, "curve": 1.6, "smooth": True, "invertY": False,
               "horizontal": True, "invertX": False},
    "triggerThreshold": 0.35,
    "buttons": {
        "A": {"type": "mouse", "button": "left"},
        "B": {"type": "mouse", "button": "right"},
        "X": {"type": "mouse", "button": "middle"},
        "Y": {"type": "system", "command": "osk"},
        "LB": {"type": "mouse", "button": "x1"},
        "RB": {"type": "mouse", "button": "x2"},
        "LT": {"type": "speed", "mode": "precision"},
        "RT": {"type": "speed", "mode": "turbo"},
        "BACK": {"type": "key", "keys": ["WIN", "TAB"], "repeat": False},
        "START": {"type": "key", "keys": ["WIN"], "repeat": False},
        "GUIDE": {"type": "none"},
        "L3": {"type": "key", "keys": ["ESC"], "repeat": False},
        "R3": {"type": "key", "keys": ["MEDIA_PLAY_PAUSE"], "repeat": False},
        "DUP": {"type": "key", "keys": ["UP"], "repeat": True},
        "DDOWN": {"type": "key", "keys": ["DOWN"], "repeat": True},
        "DLEFT": {"type": "key", "keys": ["LEFT"], "repeat": True},
        "DRIGHT": {"type": "key", "keys": ["RIGHT"], "repeat": True},
    },
}

DEFAULT_CONFIG = {
    "version": 1,
    "activeProfile": "Default",
    "settings": {
        "startEnabled": True,
        "toggleCombo": ["BACK", "START"],
        "toggleHoldMs": 600,
        "rumble": True,
        "controllerSlot": "auto",
        "uiTheme": "windows",       # windows (follows light/dark), win-dark, win-light, xcon
        "checkUpdates": True,
        "hideFromWindows": False,   # Windows' own shell ignores the controller (needs HidHide)
        "pauseInGames": True,       # PC control steps aside while a full-screen game is in front
        "keyboardStyle": "xcon",    # "xcon" (own keyboard) or "windows" (Windows touch keyboard)
        "slotProfiles": {},         # player slot -> profile name, for controllers with their own
        "moveMethod": "absolute",
        "pollHz": 250,
        "deviceNames": {},
        "bodyColor": "carbon",
        "hotkey": "CTRL+ALT+X",
        "autoKeyboard": True,        # open the controller keyboard when a text box gets focus
        "keyboardAutoHide": True,    # hide it when you type or click with a real keyboard/mouse
    },
    "profiles": {"Default": DEFAULT_PROFILE},
}


def deep_fill(target, defaults):
    """Fill keys missing from target with defaults (recursively). Returns target."""
    for k, v in defaults.items():
        if k not in target or type(target[k]) is not type(v) and not (
                isinstance(v, (int, float)) and isinstance(target[k], (int, float))):
            target[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and k != "buttons":
            deep_fill(target[k], v)
    return target


def normalize_config(cfg):
    if not isinstance(cfg, dict):
        cfg = {}
    cfg = deep_fill(cfg, {k: v for k, v in DEFAULT_CONFIG.items() if k != "profiles"})
    profiles = cfg.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        profiles = {"Default": copy.deepcopy(DEFAULT_PROFILE)}
    clean = {}
    for name, prof in profiles.items():
        if not isinstance(prof, dict):
            prof = {}
        prof = deep_fill(prof, DEFAULT_PROFILE)
        btns = prof.get("buttons") if isinstance(prof.get("buttons"), dict) else {}
        for bid in BUTTON_IDS:
            a = btns.get(bid)
            if not isinstance(a, dict) or "type" not in a:
                btns[bid] = copy.deepcopy(DEFAULT_PROFILE["buttons"][bid])
            elif a["type"] == "macro":  # renamed: "sequence" avoids confusion with pads' own macro buttons
                a["type"] = "sequence"
        prof["buttons"] = {bid: btns[bid] for bid in BUTTON_IDS}
        clean[str(name)[:40] or "Profile"] = prof
    cfg["profiles"] = clean
    if cfg["activeProfile"] not in clean:
        cfg["activeProfile"] = next(iter(clean))
    sp = cfg["settings"].get("slotProfiles")
    cfg["settings"]["slotProfiles"] = {str(k): v for k, v in sp.items()
                                       if str(k) in ("0", "1", "2", "3") and v in clean} \
        if isinstance(sp, dict) else {}
    return cfg


def _read_reg():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
            return winreg.QueryValueEx(k, REG_VALUE)[0]
    except OSError:
        return None


def load_config():
    raw = _read_reg()
    if raw:
        try:
            return normalize_config(json.loads(raw))
        except ValueError:
            pass
    # First run of this version: bring over settings an older version saved to a file.
    for fp in _legacy_config_files():
        try:
            with open(fp, "r", encoding="utf-8") as f:
                cfg = normalize_config(json.load(f))
        except (OSError, ValueError):
            continue
        save_config(cfg)
        if _read_reg():   # saved safely, so the old files are no longer needed
            for old in _legacy_config_files():
                try:
                    os.remove(old)
                except OSError:
                    pass
            try:
                os.rmdir(os.path.join(os.environ.get("APPDATA") or HERE, "XCon"))  # only if empty
            except OSError:
                pass
        return cfg
    return normalize_config(copy.deepcopy(DEFAULT_CONFIG))


def save_config(cfg):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
        winreg.SetValueEx(k, REG_VALUE, 0, winreg.REG_SZ, json.dumps(cfg, separators=(",", ":")))


# --------------------------------------------------------------------------
# Win32: XInput
# --------------------------------------------------------------------------

class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [("wButtons", wintypes.WORD), ("bLeftTrigger", ctypes.c_ubyte),
                ("bRightTrigger", ctypes.c_ubyte), ("sThumbLX", ctypes.c_short),
                ("sThumbLY", ctypes.c_short), ("sThumbRX", ctypes.c_short),
                ("sThumbRY", ctypes.c_short)]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", XINPUT_GAMEPAD)]


class XINPUT_VIBRATION(ctypes.Structure):
    _fields_ = [("wLeftMotorSpeed", wintypes.WORD), ("wRightMotorSpeed", wintypes.WORD)]


class XINPUT_BATTERY_INFORMATION(ctypes.Structure):
    _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]


XI_BITS = {
    "DUP": 0x0001, "DDOWN": 0x0002, "DLEFT": 0x0004, "DRIGHT": 0x0008,
    "START": 0x0010, "BACK": 0x0020, "L3": 0x0040, "R3": 0x0080,
    "LB": 0x0100, "RB": 0x0200, "GUIDE": 0x0400,
    "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
}
BATTERY_TYPES = {0: "disconnected", 1: "wired", 2: "alkaline", 3: "nimh", 0xFF: "unknown"}


class PadState:
    __slots__ = ("buttons", "lt", "rt", "lx", "ly", "rx", "ry", "raw", "packet")

    def __init__(self, buttons=frozenset(), lt=0.0, rt=0.0, lx=0.0, ly=0.0, rx=0.0, ry=0.0,
                 raw=None, packet=0):
        self.buttons, self.lt, self.rt = buttons, lt, rt
        self.lx, self.ly, self.rx, self.ry = lx, ly, rx, ry
        self.raw, self.packet = raw, packet


class XINPUT_CAPABILITIES(ctypes.Structure):
    _fields_ = [("Type", ctypes.c_ubyte), ("SubType", ctypes.c_ubyte), ("Flags", wintypes.WORD),
                ("Gamepad", XINPUT_GAMEPAD), ("Vibration", XINPUT_VIBRATION)]


class XINPUT_CAPABILITIES_EX(ctypes.Structure):
    _fields_ = [("Capabilities", XINPUT_CAPABILITIES), ("VendorId", wintypes.WORD),
                ("ProductId", wintypes.WORD), ("ProductVersion", wintypes.WORD),
                ("unk1", wintypes.WORD), ("unk2", wintypes.DWORD)]


SUBTYPES = {1: "Gamepad", 2: "Wheel", 3: "Arcade stick", 4: "Flight stick", 5: "Dance pad",
            6: "Guitar", 7: "Guitar", 8: "Drum kit", 11: "Bass guitar", 19: "Arcade pad"}


def _axis(v):
    return max(-1.0, v / 32767.0)


class XInputPad:
    """Reads the first connected (or a chosen) XInput controller."""

    def __init__(self):
        self.dll = None
        for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                self.dll = ctypes.WinDLL(name)
                break
            except OSError:
                continue
        if self.dll is None:
            raise RuntimeError("XInput is not available on this system")
        self._get = self.dll.XInputGetState
        try:  # undocumented XInputGetStateEx (ordinal 100) also reports the Guide button
            self._get = self.dll[100]
        except (AttributeError, OSError):
            pass
        self._get.argtypes = [wintypes.DWORD, ctypes.POINTER(XINPUT_STATE)]
        self._get.restype = wintypes.DWORD
        self._set = self.dll.XInputSetState
        self._set.argtypes = [wintypes.DWORD, ctypes.POINTER(XINPUT_VIBRATION)]
        self._set.restype = wintypes.DWORD
        self._batt = getattr(self.dll, "XInputGetBatteryInformation", None)
        if self._batt is not None:
            self._batt.argtypes = [wintypes.DWORD, ctypes.c_ubyte,
                                   ctypes.POINTER(XINPUT_BATTERY_INFORMATION)]
            self._batt.restype = wintypes.DWORD
        self._capsex = None
        try:
            self._capsex = self.dll[108]  # XInputGetCapabilitiesEx (xinput1_4): vendor/product IDs
            self._capsex.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                     ctypes.POINTER(XINPUT_CAPABILITIES_EX)]
            self._capsex.restype = wintypes.DWORD
        except (AttributeError, OSError):
            pass
        self._caps = self.dll.XInputGetCapabilities
        self._caps.argtypes = [wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(XINPUT_CAPABILITIES)]
        self._caps.restype = wintypes.DWORD
        self.slot = None
        self._next_scan = 0.0
        self._live = set()
        self._st = XINPUT_STATE()

    def _poll(self, i):
        if self._get(i, ctypes.byref(self._st)) != 0:
            return None
        g = self._st.Gamepad
        btn = frozenset(n for n, bit in XI_BITS.items() if g.wButtons & bit)
        return PadState(btn, g.bLeftTrigger / 255.0, g.bRightTrigger / 255.0,
                        _axis(g.sThumbLX), _axis(g.sThumbLY),
                        _axis(g.sThumbRX), _axis(g.sThumbRY),
                        (g.sThumbLX, g.sThumbLY, g.sThumbRX, g.sThumbRY,
                         g.bLeftTrigger, g.bRightTrigger, g.wButtons),
                        self._st.dwPacketNumber)

    def read(self, pref="auto"):
        if pref != "auto":
            try:
                want = int(pref)
            except (TypeError, ValueError):
                want = 0
            st = self._poll(want)
            self.slot = want if st else None
            return st
        if self.slot is not None:
            st = self._poll(self.slot)
            if st:
                return st
            self.slot = None
        now = time.perf_counter()
        if now >= self._next_scan:  # probing empty slots is slow, so throttle it
            self._next_scan = now + 1.0
            for i in range(4):
                st = self._poll(i)
                if st:
                    self.slot = i
                    return st
        return None

    def read_all(self):
        """State of every connected controller, {slot: PadState}. Connected slots are read each
        call; empty slots are probed once a second because probing them is slow."""
        now = time.perf_counter()
        scan = now >= self._next_scan
        if scan:
            self._next_scan = now + 1.0
        out = {}
        for i in range(4):
            if i in self._live or scan:
                st = self._poll(i)
                if st:
                    out[i] = st
        self._live = set(out)
        return out

    def rumble(self, strength, seconds, right=None, slot=None):
        slot = self.slot if slot is None else slot
        if slot is None:
            return
        lv = int(65535 * max(0.0, min(1.0, strength)))
        rv = lv if right is None else int(65535 * max(0.0, min(1.0, right)))

        def run():
            self._set(slot, ctypes.byref(XINPUT_VIBRATION(lv, rv)))
            time.sleep(seconds)
            self._set(slot, ctypes.byref(XINPUT_VIBRATION(0, 0)))
        threading.Thread(target=run, daemon=True).start()

    def caps(self, slot):
        out = {}
        if self._capsex is not None:
            c = XINPUT_CAPABILITIES_EX()
            if self._capsex(1, slot, 0, ctypes.byref(c)) == 0:
                out.update(vid=f"{c.VendorId:04X}", pid=f"{c.ProductId:04X}",
                           version=f"{c.ProductVersion:04X}")
                base = c.Capabilities
            else:
                base = None
        else:
            base = None
        if base is None:
            c2 = XINPUT_CAPABILITIES()
            if self._caps(slot, 0, ctypes.byref(c2)) != 0:
                return None
            base = c2
        f = base.Flags
        out.update(subtype=SUBTYPES.get(base.SubType, f"Type {base.SubType}"),
                   wireless=bool(f & 0x0008), ffb=bool(f & 0x0004), voice=bool(f & 0x0001),
                   rumble=bool(base.Vibration.wLeftMotorSpeed or base.Vibration.wRightMotorSpeed))
        return out

    def battery(self, slot=None):
        slot = self.slot if slot is None else slot
        if slot is None or self._batt is None:
            return None
        info = XINPUT_BATTERY_INFORMATION()
        if self._batt(slot, 0, ctypes.byref(info)) != 0:
            return None
        return {"type": BATTERY_TYPES.get(info.BatteryType, "unknown"),
                "level": int(info.BatteryLevel)}


class DemoPad:
    """Simulated controller for previewing the UI without hardware."""
    slot = 0
    SEQ = ["A", "B", "X", "Y", "LB", "RB", "DUP", "DRIGHT", "DDOWN", "DLEFT",
           "BACK", "START", "L3", "R3"]

    def __init__(self):
        self.t0 = time.perf_counter()

    def read(self, pref="auto"):
        t = time.perf_counter() - self.t0
        btn = {self.SEQ[int(t / 0.7) % len(self.SEQ)]} if (t % 0.7) < 0.35 else set()
        lt, rt = max(0.0, math.sin(t * 0.9)), max(0.0, math.sin(t * 0.9 + 3.1))
        lx, ly = 0.95 * math.cos(t * 1.3), 0.95 * math.sin(t * 1.3)
        rx, ry = 0.6 * math.sin(t * 0.5), 0.7 * math.cos(t * 0.37)
        raw = tuple(int(v * 32767) for v in (lx, ly, rx, ry)) + (int(lt * 255), int(rt * 255),
                                                                  sum(XI_BITS[b] for b in btn))
        return PadState(frozenset(btn), lt, rt, lx, ly, rx, ry, raw, int(t * 250))

    def read_all(self):
        st = self.read()
        t = time.perf_counter() - self.t0
        lx, ly = 0.5 * math.sin(t * 0.7), 0.0
        second = PadState(frozenset(), 0.0, 0.0, lx, ly, 0.0, 0.0,
                          (int(lx * 32767), 0, 0, 0, 0, 0, 0), int(t * 125))
        return {0: st, 1: second}

    def rumble(self, strength, seconds, right=None, slot=None):
        pass

    def caps(self, slot):
        if slot not in (0, 1):
            return None
        return {"vid": "045E", "pid": "028E", "version": "0114", "subtype": "Gamepad",
                "wireless": slot == 1, "ffb": False, "voice": False, "rumble": True}

    def battery(self, slot=None):
        return {"type": "wired", "level": 3} if not slot else {"type": "alkaline", "level": 2}


# --------------------------------------------------------------------------
# Win32: SendInput
# --------------------------------------------------------------------------

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSE_FLAGS = {
    "left": (0x0002, 0x0004, 0), "right": (0x0008, 0x0010, 0),
    "middle": (0x0020, 0x0040, 0), "x1": (0x0080, 0x0100, 1), "x2": (0x0080, 0x0100, 2),
}
MOUSEEVENTF_MOVE, MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0001, 0x0800, 0x1000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004

VK = {
    "CTRL": 0xA2, "SHIFT": 0xA0, "ALT": 0xA4, "WIN": 0x5B, "APPS": 0x5D,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "INSERT": 0x2D, "DELETE": 0x2E, "ENTER": 0x0D, "ESC": 0x1B, "SPACE": 0x20,
    "TAB": 0x09, "BACKSPACE": 0x08, "CAPSLOCK": 0x14, "PRINTSCREEN": 0x2C,
    "MINUS": 0xBD, "EQUALS": 0xBB, "LBRACKET": 0xDB, "RBRACKET": 0xDD,
    "BACKSLASH": 0xDC, "SEMICOLON": 0xBA, "QUOTE": 0xDE, "COMMA": 0xBC,
    "PERIOD": 0xBE, "SLASH": 0xBF, "BACKTICK": 0xC0,
    "MEDIA_PLAY_PAUSE": 0xB3, "MEDIA_NEXT": 0xB0, "MEDIA_PREV": 0xB1, "MEDIA_STOP": 0xB2,
    "VOLUME_UP": 0xAF, "VOLUME_DOWN": 0xAE, "VOLUME_MUTE": 0xAD,
    "BROWSER_BACK": 0xA6, "BROWSER_FORWARD": 0xA7, "BROWSER_REFRESH": 0xA8,
}
VK.update({chr(c): c for c in range(ord("A"), ord("Z") + 1)})
VK.update({str(d): 0x30 + d for d in range(10)})
VK.update({f"F{n}": 0x6F + n for n in range(1, 25)})
EXTENDED_VKS = {0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x2D, 0x2E, 0x5B, 0x5D,
                0xA6, 0xA7, 0xA8, 0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}
MODIFIER_NAMES = ("CTRL", "SHIFT", "ALT", "WIN")


class WinOutput:
    def __init__(self):
        u = ctypes.WinDLL("user32", use_last_error=True)
        self._send = u.SendInput
        self._send.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self._send.restype = wintypes.UINT
        self._getpos, self._setpos = u.GetCursorPos, u.SetCursorPos
        self._getpos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        self._setpos.argtypes = [ctypes.c_int, ctypes.c_int]
        self._mapvk = u.MapVirtualKeyW
        self._mapvk.argtypes = [wintypes.UINT, wintypes.UINT]
        self._mapvk.restype = wintypes.UINT

    def _mouse(self, flags, data=0, dx=0, dy=0):
        inp = INPUT(type=INPUT_MOUSE)
        inp.u.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        self._send(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def move(self, dx, dy, absolute):
        if absolute:
            p = wintypes.POINT()
            if self._getpos(ctypes.byref(p)):
                self._setpos(p.x + dx, p.y + dy)
                return
        self._mouse(MOUSEEVENTF_MOVE, 0, dx, dy)

    def button(self, name, down):
        f = MOUSE_FLAGS.get(name)
        if f:
            self._mouse(f[0] if down else f[1], f[2])

    def wheel(self, delta, horizontal=False):
        if delta:
            self._mouse(MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL, int(delta))

    def key(self, vk, down):
        flags = 0 if down else KEYEVENTF_KEYUP
        if vk in EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.u.ki = KEYBDINPUT(vk, self._mapvk(vk, 0) & 0xFFFF, flags, 0, 0)
        self._send(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


    def text(self, s):
        """Type text as Unicode characters, independent of keyboard layout."""
        data = s.encode("utf-16-le")
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i:i + 2], "little")
            for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                inp = INPUT(type=INPUT_KEYBOARD)
                inp.u.ki = KEYBDINPUT(0, unit, flags, 0, 0)
                self._send(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


class NullOutput:
    def text(self, *a): pass
    def move(self, *a): pass
    def button(self, *a): pass
    def wheel(self, *a, **k): pass
    def key(self, *a): pass


def toggle_onscreen_keyboard():
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW("OSKMainClass", None)
    if hwnd:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        return
    windir = os.environ.get("WINDIR", r"C:\Windows")
    # 32-bit Python is redirected away from System32; Sysnative reaches the real one.
    for sub in ("Sysnative", "System32"):
        path = os.path.join(windir, sub, "osk.exe")
        if os.path.exists(path):
            try:
                os.startfile(path)
            except OSError:
                pass
            return


class RateMeter(threading.Thread):
    """Measures the controller's real report rate while the tester is open.

    XInput gives every new input report a packet number. This thread watches it far faster than
    1000 times a second and times the gap between reports; the rate is 1 / the median gap while
    a stick is moving. It only spins while reports are arriving, so an idle tester costs nothing.
    (Web testers sample once per screen refresh, so they can never show more than 60-144 Hz.)"""

    def __init__(self, engine):
        super().__init__(daemon=True)
        self.engine = engine
        self.gaps = collections.deque(maxlen=600)
        self.last_change = 0.0
        self.result = None      # (hz, median_ms, samples)
        self._st = XINPUT_STATE()

    def run(self):
        eng = self.engine
        pad = eng.pad
        get = getattr(pad, "_get", None)
        if get is None:   # demo pad: nothing to measure
            return
        last_pkt, last_t, idle_since = None, 0.0, time.perf_counter()
        while eng.running:
            now = time.perf_counter()
            slot = getattr(pad, "slot", None)
            if now >= eng.tester_until or slot is None:
                last_pkt = None
                time.sleep(0.05)
                continue
            if get(slot, ctypes.byref(self._st)) != 0:
                last_pkt = None
                time.sleep(0.01)
                continue
            pkt = self._st.dwPacketNumber
            if pkt != last_pkt:
                if last_pkt is not None:
                    gap = now - last_t
                    if gap < 0.05:            # only gaps inside continuous movement
                        self.gaps.append(gap)
                        self.last_change = now
                last_pkt, last_t = pkt, now
            if now - self.last_change < 0.4:
                time.sleep(0)                 # spinning: sub-millisecond resolution
            else:
                time.sleep(0.001)
            if len(self.gaps) >= 40 and now - self.last_change < 2.0:
                g = sorted(self.gaps)
                med = g[len(g) // 2]
                self.result = (round(1.0 / med), med * 1000, len(g))
            elif now - self.last_change > 4.0:
                self.gaps.clear()
                self.result = None


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _tick():
    return ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF


def _last_input_tick():
    li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
    return li.dwTime & 0xFFFFFFFF


def keyboard_auto_open(engine, kb):
    """Open the controller keyboard when a text box gets focus, if the controller was the last
    thing used; close it again when focus leaves the text box (only if it opened itself)."""
    try:
        import textfocus
        tf = textfocus.TextFocus()
    except Exception as e:
        print("text box detection unavailable:", e, file=sys.stderr)
        tf = None
    try:
        import screenstate
        ss = screenstate.ScreenState()
    except Exception as e:
        print("screen state unavailable:", e, file=sys.stderr)
        ss = None
    watching, pending = False, 0
    while engine.running:
        time.sleep(0.25)
        s = engine.cfg["settings"]
        kb.hide_on_real_input = bool(s.get("keyboardAutoHide", True))
        if ss is not None:
            try:
                engine.os_kb = ss.touch_keyboard_visible()
                engine.set_game(bool(s.get("pauseInGames", True)) and ss.fullscreen_app())
            except Exception:
                pass
        if engine.os_kb or engine.game_active:
            pending = 0
            if kb.visible:
                kb.hide()
            continue
        if pending:     # a text box got focus a moment ago and Windows didn't open its own keyboard
            pending = 0
            if not kb.visible:
                if s.get("keyboardStyle") == "windows":
                    engine.toggle_keyboard()
                else:
                    kb.show(auto=True)
            continue
        if tf is None:
            continue
        now = _tick()
        since_pad = (now - engine.last_pad_tick) & 0xFFFFFFFF
        # Windows' last-input time includes real keyboard/mouse but not the controller; XCon's
        # own simulated input happens together with controller activity. So if it is more than
        # a moment newer than the controller's, a real keyboard or mouse was used since.
        gap = (_last_input_tick() - engine.last_pad_tick) & 0xFFFFFFFF
        pad_was_last = gap < 700 or gap > 0x80000000
        active = (s.get("autoKeyboard", True) and engine.enabled and engine.connected
                  and since_pad < 15000 and pad_was_last) or (kb.visible and kb.auto)
        if not active:
            watching = False
            continue
        try:
            changed, text = tf.poll()
        except Exception:
            continue
        if not watching:          # just started watching: take the current focus as the baseline
            watching = True
            continue
        if not changed:
            continue
        if text and not kb.visible and pad_was_last and s.get("autoKeyboard", True):
            pending = 1         # open on the next check, unless Windows opens its keyboard first
        elif not text and kb.visible and kb.auto:
            kb.hide()


# --------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------

def stick_vector(x, y, sc):
    """Apply invert + radial deadzone. Returns (unit_x, unit_y, magnitude 0..1)."""
    if sc.get("invertX"):
        x = -x
    if sc.get("invertY"):
        y = -y
    mag = math.hypot(x, y)
    dz = float(sc.get("deadzone", 0.15))
    outer = max(dz + 0.05, float(sc.get("outer", 0.95)))
    if mag <= dz or mag == 0:
        return 0.0, 0.0, 0.0
    m = min(1.0, (mag - dz) / (outer - dz))
    return x / mag, y / mag, m


class HeldKeys:
    """Keyboard keys held down by the engine, with optional typematic repeat."""
    DELAY, RATE = 0.38, 0.035

    def __init__(self, out):
        self.out = out
        self.held = {}  # owner -> (vks, repeat_vk or None, next_time)

    def press(self, owner, names, repeat, now):
        vks = [VK[n] for n in names if n in VK]
        if not vks:
            return
        mods = [v for n, v in zip(names, vks) if n in MODIFIER_NAMES]
        main = [v for n, v in zip(names, vks) if n not in MODIFIER_NAMES]
        ordered = mods + main
        for v in ordered:
            self.out.key(v, True)
        rv = main[-1] if (repeat and main) else None
        self.held[owner] = (ordered, rv, now + self.DELAY)

    def release(self, owner):
        entry = self.held.pop(owner, None)
        if entry:
            for v in reversed(entry[0]):
                self.out.key(v, False)

    def tick(self, now):
        for owner, (vks, rv, nxt) in list(self.held.items()):
            if rv is not None and now >= nxt:
                self.out.key(rv, True)
                self.held[owner] = (vks, rv, now + self.RATE)

    def release_all(self):
        for owner in list(self.held):
            self.release(owner)


class Engine(threading.Thread):
    def __init__(self, pad, out, cfg):
        super().__init__(daemon=True)
        self.pad, self.out = pad, out
        self.lock = threading.Lock()
        self.cfg = cfg
        self.enabled = bool(cfg["settings"]["startEnabled"])
        self.suspended_until = 0.0  # UI "identify a button" mode
        self.running = True
        self.keys = HeldKeys(out)
        self.active = {}           # button id -> action (currently held)
        self.scroll_hold = {}      # button id -> [dir, next_time]
        self.macros = {}           # button id -> stop Event of a running macro
        self.prev = frozenset()
        self.deferred, self.deferred_cancel = set(), set()
        self.combo_t0, self.combo_fired = None, False
        self.acc = [0.0, 0.0]      # sub-pixel cursor remainder
        self.sacc = [0.0, 0.0]     # scroll remainder (notches)
        self.accel_t = 0.0
        self.stick_dirs = {"leftStick": frozenset(), "rightStick": frozenset()}
        self.connected = False
        self.active_slot = None     # the controller driving the PC right now
        self.slot_prev = {}         # last buttons seen on every controller, to spot who is in use
        self.want_slot = None       # a controller picked in the UI
        self.pads = []              # slots of every connected controller
        self.demo = False           # demo mode: no effects outside XCon's own window
        self.game_active = False    # a full-screen game/app is in front
        self.auto_paused = False    # PC control was turned off by XCon for that game
        self.os_kb = False          # Windows' touch keyboard is showing
        self.update_version = None  # newer release on GitHub, shown by an open window
        self.goto = [0, ""]         # page the open window should switch to: [counter, page]
        self.shell_blind = False    # HidHide keeps the controller from Windows' shell and keyboard
        self.battery = None
        self._next_batt = 0.0
        self.snapshot = {}
        self.on_profile_change = None
        self.tester_until = 0.0     # UI tester page open: poll fast for accurate readings
        self._last_packet = None
        self._packet_times = collections.deque()
        self.kb = None              # XCon's controller keyboard (padkeys.PadKeyboard), if available
        self.last_pad_tick = 0      # GetTickCount() of the last real controller activity

    # -- config -------------------------------------------------------------
    def set_config(self, cfg):
        with self.lock:
            if self.profile_name(cfg) != self.profile_name():
                self._release_everything()
            self.cfg = cfg

    def profile_name(self, cfg=None):
        """The profile in use: the active controller's own one if it has one, else the main one."""
        cfg = cfg or self.cfg
        own = (cfg["settings"].get("slotProfiles") or {}).get(str(self.active_slot))
        return own if own in cfg["profiles"] else cfg["activeProfile"]

    def profile(self):
        return self.cfg["profiles"][self.profile_name()]

    def set_enabled(self, on, feedback=True, auto=False):
        on = bool(on)
        if not auto:
            self.auto_paused = False      # the user decided: don't undo it when the game closes
        if on == self.enabled:
            return
        self.enabled = on
        if not on:
            self._release_everything()
            if self.kb is not None and self.kb.visible:
                self.kb.hide()
        if feedback and self.cfg["settings"].get("rumble", True):
            if on:
                self.pad.rumble(0.45, 0.09)
                threading.Timer(0.16, lambda: self.pad.rumble(0.45, 0.09)).start()
            else:
                self.pad.rumble(0.3, 0.22)

    def set_game(self, active):
        """Step aside while a full-screen game is in front, and come back when it leaves.
        Turning PC control on by hand during the game is respected."""
        if active == self.game_active:
            return
        self.game_active = active
        if active:
            if self.enabled:
                self.set_enabled(False, feedback=False, auto=True)
                self.auto_paused = True
                if self.kb is not None and self.kb.visible:
                    self.kb.hide()
        elif self.auto_paused:
            self.set_enabled(True, feedback=False, auto=True)
            self.auto_paused = False

    def toggle_keyboard(self):
        """The keyboard button: XCon's keyboard, or Windows' touch keyboard if that's the
        chosen style or it is already showing."""
        if self.demo:          # the demo's pretend controller must never open real keyboards
            return
        if self.os_kb or self.cfg["settings"].get("keyboardStyle") == "windows" or self.kb is None:
            def run():
                try:
                    import screenstate
                    screenstate._ole.CoInitialize(None)
                    if screenstate.ScreenState.toggle_touch_keyboard():
                        return
                except Exception:
                    pass
                toggle_onscreen_keyboard()
            threading.Thread(target=run, daemon=True).start()
        else:
            self.kb.toggle()

    def _release_everything(self):
        for bid in list(self.active):
            self._release(bid)
        self.keys.release_all()
        self.scroll_hold.clear()
        for ev in self.macros.values():
            ev.set()
        self.macros.clear()
        self.stick_dirs = {"leftStick": frozenset(), "rightStick": frozenset()}
        self.deferred.clear()

    # -- actions ------------------------------------------------------------
    def _press(self, bid, action, now):
        t = action.get("type")
        if t == "none":
            return
        self.active[bid] = action
        if t == "mouse":
            self.out.button(action.get("button", "left"), True)
        elif t == "double_click":
            b = action.get("button", "left")
            for d in (True, False, True, False):
                self.out.button(b, d)
        elif t == "key":
            self.keys.press(("btn", bid), list(action.get("keys", [])),
                            bool(action.get("repeat")), now)
        elif t == "scroll":
            self._scroll_notch(action.get("dir", "down"))
            self.scroll_hold[bid] = [action.get("dir", "down"), now + 0.35]
        elif t in ("sequence", "macro"):
            self._start_macro(bid, action)
        elif t == "system":
            cmd = action.get("command")
            if cmd == "toggle":
                self.set_enabled(not self.enabled)
            elif cmd == "osk":
                self.active.pop(bid, None)
                self._release_everything()   # let go of held clicks/keys before typing
                self.toggle_keyboard()
            elif cmd == "profile_next":
                self._cycle_profile()

    def _release(self, bid):
        action = self.active.pop(bid, None)
        if not action:
            return
        t = action.get("type")
        if t == "mouse":
            self.out.button(action.get("button", "left"), False)
        elif t == "key":
            self.keys.release(("btn", bid))
        elif t == "scroll":
            self.scroll_hold.pop(bid, None)
        elif t in ("sequence", "macro") and action.get("mode") == "repeat":
            ev = self.macros.pop(bid, None)
            if ev:
                ev.set()

    # -- macros -------------------------------------------------------------
    MACRO_STEP_LIMIT = 64

    def _start_macro(self, bid, action):
        old = self.macros.pop(bid, None)
        if old:  # pressing again while a macro runs restarts it
            old.set()
        steps = [st for st in action.get("steps", []) if isinstance(st, dict)][:self.MACRO_STEP_LIMIT]
        if not steps:
            return
        stop = threading.Event()
        self.macros[bid] = stop
        repeat = action.get("mode") == "repeat"
        threading.Thread(target=self._run_macro, args=(bid, steps, stop, repeat), daemon=True).start()

    def _run_macro(self, bid, steps, stop, repeat):
        out = self.out
        try:
            while not stop.is_set() and self.running:
                for st in steps:
                    if stop.is_set() or not self.running:
                        return
                    kind = st.get("t")
                    if kind == "key":
                        names = [n for n in st.get("keys", []) if n in VK]
                        mods = [VK[n] for n in names if n in MODIFIER_NAMES]
                        main = [VK[n] for n in names if n not in MODIFIER_NAMES]
                        for v in mods + main:
                            out.key(v, True)
                        time.sleep(0.012)
                        for v in reversed(mods + main):
                            out.key(v, False)
                    elif kind == "text":
                        out.text(str(st.get("text", ""))[:500])
                    elif kind == "click":
                        b = st.get("button", "left")
                        for _ in range(2 if st.get("double") else 1):
                            out.button(b, True)
                            out.button(b, False)
                    elif kind == "scroll":
                        for _ in range(max(1, min(20, int(st.get("notches", 1))))):
                            self._scroll_notch(st.get("dir", "down"))
                    elif kind == "wait":
                        stop.wait(max(0, min(10000, float(st.get("ms", 100)))) / 1000)
                        continue
                    time.sleep(0.015)  # let the target app keep up between steps
                if not repeat:
                    break
                stop.wait(0.03)
        except Exception as e:
            print("macro error:", e, file=sys.stderr)
        finally:
            with self.lock:
                if self.macros.get(bid) is stop:
                    del self.macros[bid]

    def _tap(self, bid, action, now):
        self._press(bid, action, now)
        self._release(bid)

    def _scroll_notch(self, direction, amount=120):
        s = self.profile()["scroll"]
        if direction in ("up", "down"):
            d = amount if direction == "up" else -amount
            self.out.wheel(-d if s.get("invertY") else d)
        else:
            d = amount if direction == "right" else -amount
            self.out.wheel(-d if s.get("invertX") else d, True)

    def _cycle_profile(self):
        names = list(self.cfg["profiles"])
        if len(names) < 2:
            return
        cur = self.profile_name()
        new = copy.deepcopy(self.cfg)
        nxt = names[(names.index(cur) + 1) % len(names)]
        own = new["settings"].get("slotProfiles") or {}
        if str(self.active_slot) in own:     # this controller has its own profile: cycle that
            own[str(self.active_slot)] = nxt
        else:
            new["activeProfile"] = nxt
        self._release_everything()
        self.cfg = new
        self.pad.rumble(0.35, 0.08)
        if self.on_profile_change:
            self.on_profile_change(new)

    def speed_mult(self):
        p = self.profile()["pointer"]
        m = 1.0
        for a in self.active.values():
            if a.get("type") == "speed":
                m *= float(p["precision"]) if a.get("mode") == "precision" else float(p["turbo"])
        return m

    # -- main loop ----------------------------------------------------------
    def run(self):
        last = time.perf_counter()
        while self.running:
            now = time.perf_counter()
            dt = min(0.05, now - last)
            last = now
            with self.lock:
                hz = int(self.cfg["settings"].get("pollHz", 250))
                if now < self.tester_until:
                    hz = 1000
                try:
                    self._frame(now, dt)
                except Exception as e:  # keep the engine alive no matter what
                    print("engine error:", e, file=sys.stderr)
            spent = time.perf_counter() - now
            time.sleep(max(0.001, 1.0 / max(30, min(1000, hz)) - spent))

    def _frame(self, now, dt):
        settings = self.cfg["settings"]
        st = self._pick_pad(settings.get("controllerSlot", "auto"))
        if st is None:
            if self.connected:
                self._release_everything()
            self.connected = False
            self.prev = frozenset()
            self._publish(None)
            return
        if not self.connected:
            self._next_batt = 0.0
            self._packet_times.clear()
            self._last_packet = None
        self.connected = True
        if st.packet != self._last_packet:
            if self._last_packet is not None:
                self._packet_times.append(now)
            self._last_packet = st.packet
        while self._packet_times and now - self._packet_times[0] > 1.0:
            self._packet_times.popleft()
        if now >= self._next_batt:
            self._next_batt = now + 5.0
            self.battery = self.pad.battery()

        prof = self.profile()
        thr = float(prof.get("triggerThreshold", 0.35))
        buttons = set(st.buttons)
        if st.lt >= thr:
            buttons.add("LT")
        if st.rt >= thr:
            buttons.add("RT")
        buttons = frozenset(buttons)
        pressed, released = buttons - self.prev, self.prev - buttons
        self.prev = buttons
        if pressed or max(abs(st.lx), abs(st.ly), abs(st.rx), abs(st.ry)) > 0.35:
            self.last_pad_tick = _tick()

        if now < self.suspended_until:  # UI is listening for a button: no output
            self._publish(st, buttons)
            return

        # Windows' touch keyboard is up: it reads the controller itself, so send nothing
        # (no clicks landing behind it). The keyboard button still closes it.
        if self.os_kb and not self.shell_blind:
            if self.kb is not None and self.kb.visible:
                self.kb.hide()
            if self.enabled and any(prof["buttons"].get(b, {}).get("command") == "osk" for b in pressed):
                self.toggle_keyboard()
            self._release_everything()
            self.combo_t0 = None
            self._publish(st, buttons)
            return

        # XCon keyboard open: the whole controller drives it.
        if self.kb is not None and self.kb.visible:
            close = {b for b, a in prof["buttons"].items()
                     if a.get("type") == "system" and a.get("command") == "osk"}
            # It can open by itself while a button is still down (the A press that selected the
            # text box): let go of that click or key when the button comes up, not never.
            for b in [b for b in self.active if b not in buttons]:
                self._release(b)
            self.deferred -= released
            self.deferred_cancel -= released
            for key, dirs in self.stick_dirs.items():       # the sticks move the keyboard's focus now
                for k in dirs:
                    self.keys.release((key, k))
                self.stick_dirs[key] = frozenset()
            self.kb.update(pressed, released, buttons, st, now, close)
            self.combo_t0 = None
            self._publish(st, buttons)
            return

        # Toggle combo (held). Its buttons fire as taps on release instead.
        combo = frozenset(b for b in settings.get("toggleCombo", []) if b in BUTTON_IDS)
        use_combo = len(combo) >= 2
        if use_combo and combo <= buttons:
            if self.combo_t0 is None:
                self.combo_t0, self.combo_fired = now, False
                self.deferred_cancel |= combo
                for b in combo:
                    self._release(b)
            elif not self.combo_fired and (now - self.combo_t0) * 1000 >= settings.get("toggleHoldMs", 600):
                self.combo_fired = True
                self.set_enabled(not self.enabled)
        else:
            self.combo_t0 = None
        actions = prof["buttons"]
        for b in released:
            if b in self.deferred:
                self.deferred.discard(b)
                if b not in self.deferred_cancel and self.enabled:
                    self._tap(b, actions.get(b, {"type": "none"}), now)
            self.deferred_cancel.discard(b)
            self._release(b)
        for b in pressed:
            a = actions.get(b, {"type": "none"})
            is_toggle = a.get("type") == "system" and a.get("command") == "toggle"
            if not self.enabled and not is_toggle:
                continue
            if use_combo and b in combo:
                if b not in self.deferred_cancel:
                    self.deferred.add(b)
                continue
            self._press(b, a, now)

        if self.enabled:
            self._sticks(st, prof, now, dt)
            self.keys.tick(now)
            for bid, hold in list(self.scroll_hold.items()):
                if now >= hold[1]:
                    self._scroll_notch(hold[0])
                    rate = max(2.0, float(prof["scroll"]["speed"]))
                    hold[1] = now + 1.0 / rate
        self._publish(st, buttons)

    def _pick_pad(self, pref):
        """Read every controller and return the state of the one that drives the PC.

        "auto": whichever controller was used last; pressing a button or pushing a stick on
        another one hands control to it (that press counts). A number pins one player slot."""
        if not hasattr(self.pad, "read_all"):       # simple single-controller pads (tests)
            st = self.pad.read(pref)
            self.active_slot = getattr(self.pad, "slot", 0) if st else None
            self.pads = [self.active_slot] if st else []
            return st
        states = self.pad.read_all()
        self.pads = sorted(states)
        cur = {}
        for slot, st in states.items():
            b = set(st.buttons)
            if st.lt >= 0.35:
                b.add("LT")
            if st.rt >= 0.35:
                b.add("RT")
            if max(abs(st.lx), abs(st.ly), abs(st.rx), abs(st.ry)) > 0.5:
                b.add("_STICK")     # counts once, when pushed, not while it's held
            cur[slot] = frozenset(b)
        new, handoff = self.active_slot, False
        if pref != "auto":
            try:
                new = int(pref)
            except (TypeError, ValueError):
                new = 0
        else:
            if new not in states:
                new = None
            if self.want_slot in states:
                new, self.want_slot = self.want_slot, None
            for slot, st in states.items():
                if slot == new or slot not in self.slot_prev:   # first sight is a baseline
                    continue
                if cur[slot] - self.slot_prev[slot]:
                    new, handoff = slot, True
                    break
            if new is None and states:
                new = min(states)
        if new != self.active_slot:
            if self.active_slot is not None:
                self._release_everything()
                if self.kb is not None and self.kb.visible:
                    self.kb.hide()
            self.active_slot = new
            # Let the press that picked this controller act; otherwise start from what's held.
            self.prev = (self.slot_prev.get(new, frozenset()) if handoff else cur.get(new, frozenset())) - {"_STICK"}
            self.combo_t0 = None
            self._next_batt = 0.0
            self._packet_times.clear()
            self._last_packet = None
        self.slot_prev = cur
        self.pad.slot = new if new in states else None
        return states.get(new)

    def _sticks(self, st, prof, now, dt):
        mult = self.speed_mult()
        p, s = prof["pointer"], prof["scroll"]
        vx = vy = 0.0
        svx = svy = 0.0
        full = False
        for key, (x, y) in (("leftStick", (st.lx, st.ly)), ("rightStick", (st.rx, st.ry))):
            sc = prof[key]
            mode = sc.get("mode", "none")
            ux, uy, m = stick_vector(x, y, sc)
            if mode == "cursor" and m > 0:
                sp = float(p["speed"]) * (m ** float(p["curve"]))
                vx += ux * sp
                vy -= uy * sp
                full = full or m >= 0.92
            elif mode == "scroll" and m > 0:
                sp = float(s["speed"]) * (m ** float(s["curve"]))
                ax, ay = abs(ux), abs(uy)
                if ay >= ax * 0.4:
                    svy += uy * sp
                if ax >= ay * 0.4 and s.get("horizontal", True):
                    svx += ux * sp
            dirs = frozenset()
            if mode in ("arrows", "wasd") and m > 0.25:
                names = {"arrows": ("UP", "DOWN", "LEFT", "RIGHT"),
                         "wasd": ("W", "S", "A", "D")}[mode]
                d = set()
                if uy > 0.38: d.add(names[0])
                if uy < -0.38: d.add(names[1])
                if ux < -0.38: d.add(names[2])
                if ux > 0.38: d.add(names[3])
                dirs = frozenset(d)
            old = self.stick_dirs[key]
            for k in old - dirs:
                self.keys.release((key, k))
            for k in dirs - old:
                self.keys.press((key, k), [k], True, now)
            self.stick_dirs[key] = dirs

        # pointer with hold-at-edge acceleration
        self.accel_t = self.accel_t + dt if full else 0.0
        ramp = max(0.05, float(p.get("accelRamp", 0.7)))
        boost = 1.0 + (float(p.get("accel", 1.0)) - 1.0) * min(1.0, self.accel_t / ramp)
        if vx or vy:
            self.acc[0] += vx * dt * mult * boost
            self.acc[1] += vy * dt * mult * boost
            ix, iy = int(self.acc[0]), int(self.acc[1])
            if ix or iy:
                self.acc[0] -= ix
                self.acc[1] -= iy
                self.out.move(ix, iy, self.cfg["settings"].get("moveMethod") == "absolute")
        else:
            self.acc = [0.0, 0.0]

        # scrolling (in notches; 120 units each)
        smult = min(mult, 1.0) if mult < 1 else 1.0 + (mult - 1.0) * 0.5
        for axis, v, inv in ((1, svy, s.get("invertY")), (0, svx, s.get("invertX"))):
            if not v:
                self.sacc[axis] = 0.0
                continue
            self.sacc[axis] += (-v if inv else v) * dt * smult
            step = 1 / 8 if s.get("smooth", True) else 1.0
            if abs(self.sacc[axis]) >= step:
                n = int(self.sacc[axis] / step) * step
                self.sacc[axis] -= n
                self.out.wheel(int(round(n * 120)), axis == 0)

    def _publish(self, st, buttons=frozenset()):
        snap = {
            "connected": st is not None,
            "slot": getattr(self.pad, "slot", None),
            "pads": list(self.pads),
            "battery": self.battery if st is not None else None,
            "enabled": self.enabled,
            "gamePaused": self.auto_paused,
            "osKeyboard": self.os_kb,
            "goto": self.goto,
            "updateVersion": self.update_version,
            "profile": self.profile_name(),
            "mainProfile": self.cfg["activeProfile"],
            "listening": time.perf_counter() < self.suspended_until,
            "comboProgress": 0.0,
            "precision": False, "turbo": False,
        }
        if self.combo_t0 is not None and not self.combo_fired:
            hold = max(1, self.cfg["settings"].get("toggleHoldMs", 600))
            snap["comboProgress"] = min(1.0, (time.perf_counter() - self.combo_t0) * 1000 / hold)
        for a in self.active.values():
            if a.get("type") == "speed":
                snap[a.get("mode", "precision")] = True
        if st is not None:
            meter = getattr(self, "meter", None)
            res = meter.result if meter else None
            snap.update(raw=st.raw, packet=st.packet, rate=res[0] if res else None,
                        rateMs=round(res[1], 2) if res else None, rateN=res[2] if res else 0,
                        pollHz=1000 if time.perf_counter() < self.tester_until
                        else int(self.cfg["settings"].get("pollHz", 250)))
            snap.update(buttons=sorted(buttons), lt=round(st.lt, 3), rt=round(st.rt, 3),
                        lx=round(st.lx, 3), ly=round(st.ly, 3),
                        rx=round(st.rx, 3), ry=round(st.ry, 3))
        self.snapshot = snap


# --------------------------------------------------------------------------
# Startup shortcut
# --------------------------------------------------------------------------

def _startup_command():
    if FROZEN:
        return f'"{sys.executable}" --no-ui'
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(w):
        exe = w
    return f'"{exe}" "{os.path.abspath(__file__)}" --no-ui'


def _old_startup_file():
    return os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")


def get_startup():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, APP_NAME)[0])
    except OSError:
        return False


def set_startup(on):
    """Start with Windows via the standard Run registry entry (no shortcut files)."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _startup_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass
    return get_startup()


def migrate_startup():
    """Older versions put a .cmd in the Startup folder: switch it to the Run entry and remove it.
    If the Run entry points at an older copy of XCon.exe, point it at this one."""
    for name in ("XCon.cmd", "Padkit.cmd", "PadPilot.cmd", "PadPointer.cmd"):
        fp = os.path.join(_old_startup_file(), name)
        if os.path.isfile(fp):
            try:
                os.remove(fp)
                set_startup(True)
            except OSError:
                pass
    if FROZEN and get_startup():
        set_startup(True)


# --------------------------------------------------------------------------
# Local web server for the control panel
# --------------------------------------------------------------------------

class App:
    def __init__(self, engine, cfg, demo):
        self.engine, self.cfg, self.demo = engine, cfg, demo
        self._dev_cache, self._dev_time = None, 0.0
        self._dev_lock = threading.Lock()
        self.token = secrets.token_urlsafe(24)
        self.cfg_lock = threading.Lock()
        self.server = None
        self.tray = None
        self.update = None          # newer release found on GitHub, if any
        self.updater = None
        self.hider = None
        engine.on_profile_change = self._profile_changed_by_pad

    def devices(self):
        """Controllers Windows knows about + which one each XInput slot is."""
        with self._dev_lock:
            now = time.perf_counter()
            if self._dev_cache is None or now - self._dev_time > 2.5:
                if self.demo:
                    devs = [{"title": "Demo Controller", "maker": "XCon", "vid": "045E",
                             "pid": "028E", "vendorName": "Microsoft", "match": "Xbox 360 Controller",
                             "family": "xbox360", "emulates": True, "xinput": True, "bus": "usb",
                             "driver": "xusb22", "names": ["Controller"], "instance": "DEMO",
                             "usb": {"usbVersion": "2.0", "bcdDevice": "1.10",
                                     "manufacturer": "Demo Controller", "product": "Controller"}}]
                elif devices_mod is not None:
                    try:
                        devs = devices_mod.enumerate_controllers()
                    except Exception as e:  # identification is best-effort
                        print("device scan failed:", e, file=sys.stderr)
                        devs = []
                else:
                    devs = []
                slots, used = [], set()
                for i in range(4):
                    try:
                        c = self.engine.pad.caps(i)
                    except Exception:
                        c = None
                    if c:
                        c["slot"] = i
                        try:
                            c["battery"] = self.engine.pad.battery(i)
                        except Exception:
                            c["battery"] = None
                        # Same model twice: give each slot its own device entry.
                        pool = [k for k, d in enumerate(devs) if d.get("xinput") and k not in used] \
                            or [k for k, d in enumerate(devs) if d.get("xinput")]
                        same = [k for k in pool if devs[k].get("vid") == c.get("vid")
                                and devs[k].get("pid") == c.get("pid")]
                        k = (same or pool or [None])[0]
                        c["device"] = k
                        used.add(k)
                        slots.append(c)
                self._dev_cache, self._dev_time = {"devices": devs, "slots": slots}, now
            return self._dev_cache

    def _profile_changed_by_pad(self, new_cfg):
        with self.cfg_lock:
            self.cfg = new_cfg
            save_config(new_cfg)

    def update_config(self, new):
        cfg = normalize_config(new)
        with self.cfg_lock:
            old_hotkey = self.cfg["settings"].get("hotkey")
            for k in ("window", "updateSeen", "hideState"):   # kept by XCon itself, not by the page
                if k in self.cfg["settings"]:
                    cfg["settings"][k] = self.cfg["settings"][k]
                else:
                    cfg["settings"].pop(k, None)
            self.cfg = cfg
            save_config(cfg)
        self.engine.set_config(cfg)
        if self.hider:
            self.hider.wake.set()
        if self.tray and cfg["settings"].get("hotkey") != old_hotkey:
            self.tray.rehotkey()
        return cfg

    def hotkey_status(self):
        return None if not self.tray else self.tray.hotkey_ok


def make_handler(app):
    allowed_hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = APP_NAME

        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self):
            if self.headers.get("Host", "") not in allowed_hosts:
                self.send_error(403)
                return False
            return True

        def _auth(self, query=None):
            tok = self.headers.get("X-Token") or (query or {}).get("t", [""])[0]
            if not secrets.compare_digest(tok or "", app.token):
                self.send_error(403)
                return False
            return True

        def do_GET(self):
            if not self._host_ok():
                return
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path in ("/", "/index.html"):
                if app.updater:
                    app.updater.window_opened()
                try:
                    with open(UI_FILE, "r", encoding="utf-8") as f:
                        html = f.read()
                except OSError:
                    self.send_error(500, "ui/index.html is missing")
                    return
                body = html.replace("__TOKEN__", app.token).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if url.path.startswith("/assets/"):
                name = os.path.basename(url.path)
                types = {".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}
                ext = os.path.splitext(name)[1].lower()
                fp = os.path.join(ASSET_DIR, name)
                if ext not in types or not os.path.isfile(fp):
                    self.send_error(404)
                    return
                with open(fp, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", types[ext])
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if not self._auth(q):
                return
            if url.path == "/api/config":
                with app.cfg_lock:
                    self._json({"config": app.cfg, "defaults": DEFAULT_PROFILE,
                                "startup": get_startup(),
                                "configFile": SETTINGS_WHERE, "version": VERSION,
                                "demo": app.demo, "hotkeyOk": app.hotkey_status(),
                                "accent": accent_palette(), "update": app.update})
            elif url.path == "/api/devices":
                self._json({**app.devices(), "hide": app.hider.status if app.hider else None})
            elif url.path == "/api/stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    while app.engine.running:
                        data = json.dumps(app.engine.snapshot)
                        self.wfile.write(f"data: {data}\n\n".encode())
                        self.wfile.flush()
                        time.sleep(1 / 60 if time.perf_counter() < app.engine.tester_until else 1 / 30)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
            else:
                self.send_error(404)

        def do_POST(self):
            if not self._host_ok() or not self._auth():
                return
            try:
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except ValueError:
                self._json({"error": "bad json"}, 400)
                return
            path = urlparse(self.path).path
            if path == "/api/config":
                cfg = app.update_config(body.get("config", {}))
                self._json({"config": cfg, "hotkeyOk": app.hotkey_status()})
            elif path == "/api/enabled":
                with app.engine.lock:
                    app.engine.set_enabled(bool(body.get("enabled")))
                if app.tray:
                    app.tray.refresh()
                self._json({"enabled": app.engine.enabled})
            elif path == "/api/listen":
                app.engine.suspended_until = time.perf_counter() + 8 if body.get("on") else 0
                if body.get("on"):
                    with app.engine.lock:
                        app.engine._release_everything()
                self._json({"ok": True})
            elif path == "/api/rumble":
                left = float(body.get("left", 0.6))
                right = float(body.get("right", left))
                secs = min(3.0, max(0.05, float(body.get("seconds", 0.25))))
                app.engine.pad.rumble(left, secs, right)
                self._json({"ok": True})
            elif path == "/api/update/check":
                if app.updater is None:
                    self._json({"update": None, "error": "Update checks are off in demo mode"})
                else:
                    self._json(app.updater.check())
            elif path == "/api/update/install":
                self._json({"ok": bool(app.updater and app.updater.install())})
            elif path == "/api/update/status":
                self._json({"state": app.updater.state if app.updater else {"phase": "idle"},
                            "update": app.update})
            elif path == "/api/update/page":    # only ever a release page of XCon's own repo
                if app.update and app.update["page"].startswith(RELEASE_PAGE_PREFIX):
                    webbrowser.open(app.update["page"])
                self._json({"ok": True})
            elif path == "/api/show":       # XCon was started again
                open_ui()
                self._json({"ok": True})
            elif path == "/api/hidhide":
                webbrowser.open(HIDHIDE_URL)
                self._json({"ok": True})
            elif path == "/api/repo":   # opens only XCon's own page, in the default browser
                webbrowser.open(REPO_URL)
                self._json({"ok": True})
            elif path == "/api/slot":
                try:
                    app.engine.want_slot = int(body.get("slot"))
                except (TypeError, ValueError):
                    pass
                self._json({"ok": True})
            elif path == "/api/tester":
                app.engine.tester_until = time.perf_counter() + 4 if body.get("on") else 0
                self._json({"ok": True})
            elif path == "/api/startup":
                try:
                    self._json({"startup": set_startup(bool(body.get("on")))})
                except OSError as e:
                    self._json({"error": str(e)}, 500)
            elif path == "/api/quit":
                self._json({"ok": True})
                threading.Thread(target=shutdown, args=(app,), daemon=True).start()
            else:
                self.send_error(404)

    return Handler


class LocalServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR would let a second copy bind the same port.
    allow_reuse_address = False
    daemon_threads = True


def shutdown(app):
    time.sleep(0.2)
    app.engine.running = False
    with app.engine.lock:
        app.engine._release_everything()
    app.server.shutdown()
    if app.tray:
        app.tray.stop()


# --------------------------------------------------------------------------
# Keeping Windows' own shell from reacting to the controller (HidHide)
# --------------------------------------------------------------------------

HIDHIDE_URL = "https://github.com/nefarius/HidHide/releases/latest"


def _filetime_now():
    return int((time.time() + 11644473600) * 10_000_000)


class ShellHider(threading.Thread):
    """Applies the "hideFromWindows" setting, and adds controllers as they connect. The setting
    lives in the driver, so it also holds before XCon starts; games are never affected."""

    def __init__(self, app):
        super().__init__(daemon=True)
        import hidhide
        self.hh, self.app = hidhide, app
        self.wake = threading.Event()
        self.status = {"installed": None, "on": False, "reconnect": False, "error": None}
        self._seen, self._told = None, False

    def run(self):
        while self.app.engine.running:
            try:
                self.step()
            except Exception as e:
                self._set(error=str(e)[:200])
            if self.wake.wait(3):
                self.wake.clear()
                self._seen = None

    def _set(self, **kw):
        self.status = {**self.status, **kw}
        self.app.engine.shell_blind = bool(self.status["on"] and not self.status["reconnect"]
                                           and not self.status["error"])

    def _save(self, state):
        with self.app.cfg_lock:
            if state is None:
                self.app.cfg["settings"].pop("hideState", None)
            else:
                self.app.cfg["settings"]["hideState"] = state
            save_config(self.app.cfg)

    def step(self):
        s = self.app.cfg["settings"]
        want, state = bool(s.get("hideFromWindows")), s.get("hideState")
        if not isinstance(state, dict):
            state = None
        if not self.hh.installed():
            self._set(installed=False, on=False, reconnect=False, error=None)
            return
        if not want:
            if state:
                self.hh.remove(state)
                self._save(None)
            self._told = False
            self._set(installed=True, on=False, reconnect=False, error=None)
            return
        pads = sorted(self.app.engine.pads)
        # Nothing new: only look again while waiting for a reconnect.
        if self._seen == pads and not self.status["reconnect"] and not self.status["error"]:
            return
        chains = [d["chain"] for d in devices_mod.enumerate_controllers() if d.get("chain")]
        ids = [i for c in chains for i in c]
        old = state or {}
        try:
            new = self.hh.apply(ids, old)
        except self.hh.Conflict:
            self._set(installed=True, on=False, reconnect=False, error="conflict")
            return
        now, added = _filetime_now(), dict(old.get("added") or {})
        since = old.get("since") or 0
        if set(new["apps"]) - set(old.get("apps", [])):
            since = now
        for i in new["devices"]:
            added.setdefault(i, now)
        new.update(added=added, since=since)
        if new != state:
            self._save(new)
        # A program that already had the controller open keeps it until the controller reconnects.
        stale = any(devices_mod.last_arrival(c) < max([since] + [added.get(i, 0) for i in c]) for c in chains)
        self._set(installed=True, on=True, reconnect=stale, error=None)
        self._seen = pads
        if stale and not self._told and self.app.tray:
            self._told = True
            self.app.tray.notify("Reconnect your controller once",
                                 "Turn it off and on, or replug it. Windows' own menus will then ignore it.")
        elif not stale:
            self._told = False


# --------------------------------------------------------------------------
# Updates: GitHub releases
# --------------------------------------------------------------------------

RELEASES_API = "https://api.github.com/repos/yaminichandrakj/xcon/releases/latest"
RELEASE_PAGE_PREFIX = REPO_URL + "/releases/"
DOWNLOAD_PREFIX = REPO_URL + "/releases/download/"


def _version_tuple(text):
    return tuple(int(n) for n in re.findall(r"\d+", str(text))[:4])


class Updater(threading.Thread):
    """Checks GitHub for a newer XCon every hour and when the window opens, shows a card in the
    corner that stays until you answer it (plus a bar in the window and an entry in the tray
    menu until you update), and can download and swap in the new exe."""
    EVERY, RETRY, LATER = 3600, 300, 24 * 3600

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.state = {"phase": "idle"}      # idle | checking | downloading | installing | error
        self._lock = threading.Lock()
        self._install_lock = threading.Lock()
        self._wake = threading.Event()
        self._next = 0.0        # clock time, so hours spent asleep count too
        self._last = 0.0
        self._card = None           # the notice.Notice on screen, if any
        self._card_after = 0.0      # "Later" was clicked: not again before this

    def window_opened(self):
        if time.time() - self._last > self.RETRY:
            self._next = 0.0
            self._wake.set()

    def run(self):
        time.sleep(3)           # let XCon finish starting first
        while self.app.engine.running:
            self._wake.clear()
            if time.time() >= self._next and self.app.cfg["settings"].get("checkUpdates", True):
                failed = self.check()["error"]
                self._next = time.time() + (self.RETRY if failed else self.EVERY)
            self._show_card()
            self._wake.wait(30)

    def check(self):
        # "Check now" while the automatic check is still running: wait for it, then look.
        if not self._lock.acquire(timeout=15):
            return {"update": self.app.update, "error": None}
        try:
            req = urllib.request.Request(RELEASES_API, headers={
                "Accept": "application/vnd.github+json", "User-Agent": "XCon-update-check"})
            with urllib.request.urlopen(req, timeout=12) as r:
                rel = json.loads(r.read().decode("utf-8"))
            tag = str(rel.get("tag_name", ""))
            page = str(rel.get("html_url", ""))
            exe = next((a for a in rel.get("assets", []) if str(a.get("name", "")).lower() == "xcon.exe"), None)
            if _version_tuple(tag) > _version_tuple(VERSION) and page.startswith(RELEASE_PAGE_PREFIX):
                url = str(exe.get("browser_download_url", "")) if exe else ""
                self.app.update = {"version": tag.lstrip("vV"), "page": page,
                                   "url": url if url.startswith(DOWNLOAD_PREFIX) else "",
                                   "size": int(exe.get("size", 0)) if exe else 0,
                                   "notes": str(rel.get("body") or "")[:4000],
                                   "canInstall": FROZEN and bool(url.startswith(DOWNLOAD_PREFIX))}
            else:
                self.app.update = None
            self._last = time.time()
            self.app.engine.update_version = self.app.update["version"] if self.app.update else None
            return {"update": self.app.update, "error": None}
        except Exception as e:      # offline, rate-limited, GitHub down: try again later
            return {"update": self.app.update, "error": str(e)[:200]}
        finally:
            self._lock.release()

    def _show_card(self):
        """Not over a full-screen game, and not again for a day after "Later"."""
        u = self.app.update
        if not u or time.time() < self._card_after or (self._card and not self._card.closed.is_set()) \
                or not self.app.cfg["settings"].get("checkUpdates", True):
            return
        try:
            import notice
            import screenstate
            if screenstate.ScreenState.fullscreen_app():
                return
            self._card = notice.Notice(self._card_status, self._card_go, self._card_later)
            self._card.start()
        except Exception as e:      # the window's bar and the tray menu still offer it
            print("update card unavailable:", e, file=sys.stderr)
            self._card_after = time.time() + self.LATER
            if self.app.tray:
                self.app.tray.notify(f"XCon {u['version']} is available", "Click to open XCon and update.")

    def _card_status(self):
        u, st = self.app.update, self.state
        if not u or not self.app.engine.running:
            return None
        if st["phase"] == "downloading":
            part = f"{100 * st['done'] // st['total']}% downloaded" if st.get("total") else "Downloading"
            return f"Updating to XCon {u['version']}", part, ""
        if st["phase"] == "installing":
            return f"Updating to XCon {u['version']}", "XCon restarts in a moment.", ""
        if st["phase"] == "error":
            return "The update didn't install", f"You still have {VERSION}. {st.get('error', '')}", "Try again"
        return f"XCon {u['version']} is available", f"You have {VERSION}. Your settings are kept.", \
            "Update now" if u["canInstall"] else "Get it on GitHub"

    def _card_go(self):
        if not self.install():
            webbrowser.open(self.app.update["page"])
            self._card_later()
            self._card.close()

    def _card_later(self):
        self._card_after = time.time() + self.LATER

    def install(self):
        """Download the new XCon.exe next to this one, swap the files, restart."""
        u = self.app.update
        if not (FROZEN and u and u.get("url")):
            return False
        with self._install_lock:            # a double-click must not start two downloads
            if self.state["phase"] in ("downloading", "installing"):
                return True
            self.state = {"phase": "downloading", "done": 0, "total": u["size"]}
        threading.Thread(target=self._install, args=(u,), daemon=True).start()
        return True

    def _install(self, u):
        exe = os.path.abspath(sys.executable)
        tmp, old = os.path.join(HERE, "XCon.update.tmp"), os.path.join(HERE, "XCon.old.exe")
        try:
            self.state = {"phase": "downloading", "done": 0, "total": u["size"]}
            req = urllib.request.Request(u["url"], headers={"User-Agent": "XCon-update-check"})
            with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
                done = 0
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    self.state = {"phase": "downloading", "done": done, "total": u["size"]}
            with open(tmp, "rb") as f:
                if f.read(2) != b"MZ" or (u["size"] and os.path.getsize(tmp) != u["size"]):
                    raise OSError("the download didn't arrive intact")
            self.state = {"phase": "installing"}
            if os.path.exists(old):
                os.remove(old)
            os.replace(exe, old)        # a running exe can be renamed, just not deleted
            try:
                os.replace(tmp, exe)
            except OSError:
                os.replace(old, exe)    # put the original back
                raise
            start_fresh([exe, "--after-update", str(os.getpid())])
            threading.Thread(target=shutdown, args=(self.app,), daemon=True).start()
        except Exception as e:
            self.state = {"phase": "error", "error": str(e)[:200]}
            try:
                os.remove(tmp)
            except OSError:
                pass


def finish_update(args):
    """In the new exe: wait for the old one to exit, then tidy up its file."""
    argv = sys.argv[1:]
    if "--after-update" in argv:
        try:
            pid = int(argv[argv.index("--after-update") + 1])
            k = ctypes.windll.kernel32
            h = k.OpenProcess(0x00100000, False, pid)        # SYNCHRONIZE
            if h:
                k.WaitForSingleObject(h, 15000)
                k.CloseHandle(h)
        except (ValueError, IndexError):
            pass

    def tidy():
        old = os.path.join(HERE, "XCon.old.exe")
        for _ in range(30):
            try:
                if os.path.exists(old):
                    os.remove(old)
                return
            except OSError:
                time.sleep(1)
    if FROZEN:
        threading.Thread(target=tidy, daemon=True).start()


def accent_palette():
    """Windows' accent colour in its 8 shades (lightest first), as '#RRGGBB'."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as k:
            pal = winreg.QueryValueEx(k, "AccentPalette")[0]
        return [f"#{pal[i]:02X}{pal[i + 1]:02X}{pal[i + 2]:02X}" for i in range(0, 32, 4)]
    except (OSError, IndexError):
        return None


_window_geo = {"get": lambda: None}     # main() points this at the saved window size


def window_target():
    """Where XCon's window should open: the size you left it at, or a comfortable default
    (at most 1280 x 820, centred). Scaled units (100% = 96 dpi), as Edge's flags take them."""
    u = ctypes.windll.user32
    k = (u.GetDpiForSystem() or 96) / 96.0
    wa = wintypes.RECT()
    u.SystemParametersInfoW(0x30, 0, ctypes.byref(wa), 0)       # SPI_GETWORKAREA (primary)
    ww, wh = (wa.right - wa.left) / k, (wa.bottom - wa.top) / k
    g = _window_geo["get"]()
    if isinstance(g, dict) and all(isinstance(g.get(n), (int, float)) for n in "xywh"):
        cx, cy = int((g["x"] + g["w"] / 2) * k), int((g["y"] + 20) * k)
        on_screen = u.MonitorFromPoint(wintypes.POINT(cx, cy), 0)    # MONITOR_DEFAULTTONULL
        if on_screen and g["w"] >= 640 and g["h"] >= 420:
            return {n: int(g[n]) for n in "xywh"}      # never opens maximised
    w, h = int(min(1280, ww * 0.9)), int(min(820, wh * 0.9))
    return {"x": int(wa.left / k + (ww - w) / 2), "y": int(wa.top / k + (wh - h) / 2), "w": w, "h": h}


def _window_args():
    g = window_target()
    return [f"--window-size={g['w']},{g['h']}", f"--window-position={g['x']},{g['y']}"]


WINDOW_TITLE = "XCon Utility"
_ui = {"lock": threading.Lock(), "launched": -99.0, "watcher": None, "goto": None}


def open_ui(page=""):
    """Show XCon's window: the one that's already open, or a new one. Never a second one."""
    with _ui["lock"]:
        try:
            import winicon
            open_now = winicon.find_windows(WINDOW_TITLE)
        except Exception:
            open_now = []
        if open_now:
            if page and _ui["goto"]:
                _ui["goto"](page)
            winicon.bring_to_front(open_now[0])
            return
        if time.monotonic() - _ui["launched"] < 6:      # still on its way (a double-click, say)
            return
        _ui["launched"] = time.monotonic()
        if _ui["watcher"]:
            _ui["watcher"].expect()
        _launch_ui(page)


def show_running():
    """Ask the XCon that's already running to show its window. False if it can't."""
    try:
        base = f"http://127.0.0.1:{PORT}"
        with urllib.request.urlopen(base + "/", timeout=3) as r:
            token = re.search(r'const TOKEN = "([^"]+)"', r.read().decode("utf-8")).group(1)
        ctypes.windll.user32.AllowSetForegroundWindow(0xFFFFFFFF)    # let it come to the front
        req = urllib.request.Request(base + "/api/show", data=b"{}", method="POST",
                                     headers={"X-Token": token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


def _launch_ui(page):
    url = f"http://127.0.0.1:{PORT}/" + (f"#{page}" if page else "")
    try:
        size = _window_args()
    except Exception:
        size = ["--window-size=1280,820"]
    candidates = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            candidates += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                           os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
    candidates += [shutil.which("msedge") or "", shutil.which("chrome") or ""]
    for exe in candidates:
        if exe and os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}"] + size,
                                 close_fds=True)
                return
            except OSError:
                continue
    webbrowser.open(url)


def set_dpi_awareness():
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass


def main():
    if os.name != "nt":
        print("XCon runs on Windows only.")
        return
    args = set(sys.argv[1:])
    demo = "--demo" in args
    set_dpi_awareness()
    finish_update(args)
    server = None
    for attempt in range(20 if "--after-update" in args else 1):
        try:
            server = LocalServer(("127.0.0.1", PORT), None)
            break
        except OSError:
            if attempt < 19 and "--after-update" in args:
                time.sleep(0.5)
    if server is None:
        # Already running: just bring up the control panel.
        if "--no-ui" not in args and not show_running():
            open_ui()
        return
    cfg = load_config()
    if _read_reg() is None:
        save_config(cfg)
    if not demo:
        migrate_startup()
    pad = DemoPad() if demo else XInputPad()
    out = NullOutput() if demo else WinOutput()
    engine = Engine(pad, out, cfg)
    engine.demo = demo
    if not demo:
        engine.meter = RateMeter(engine)
        engine.meter.start()
    if not demo:
        try:
            import padkeys
            engine.kb = padkeys.PadKeyboard(out)
            engine.kb.start()
            engine.kb.wait_ready()
            threading.Thread(target=keyboard_auto_open, args=(engine, engine.kb), daemon=True).start()
        except Exception as e:  # falls back to the Windows on-screen keyboard
            print("controller keyboard unavailable:", e, file=sys.stderr)
            engine.kb = None
    app = App(engine, cfg, demo)
    app.server = server
    server.RequestHandlerClass = make_handler(app)
    server.daemon_threads = True
    engine.start()
    if "--no-tray" not in args:
        try:
            import tray as tray_mod
            def toggle():
                with engine.lock:
                    engine.set_enabled(not engine.enabled)
            app.tray = tray_mod.Tray(ICON_FILE, {
                "open": lambda: open_ui(), "tester": lambda: open_ui("test"), "toggle": toggle,
                "enabled": lambda: engine.enabled, "startup": lambda: get_startup(),
                "set_startup": set_startup, "hotkey": lambda: app.cfg["settings"].get("hotkey", ""),
                "vk_table": VK, "notice": lambda: open_ui(),
                "update": lambda: app.update and app.update["version"],
                "quit": lambda: threading.Thread(target=shutdown, args=(app,), daemon=True).start(),
            }, title=APP_NAME)
            app.tray.start()
            app.tray.wait_ready()
        except Exception as e:  # the app still works from its window without a tray icon
            print("tray unavailable:", e, file=sys.stderr)
    if not demo and devices_mod is not None:
        app.hider = ShellHider(app)
        app.hider.start()
    if not demo:
        app.updater = Updater(app)
        app.updater.start()
    print(f"{APP_NAME} {VERSION} running on http://127.0.0.1:{PORT}/"
          + ("  [demo: no real input is sent]" if demo else ""))
    try:
        import winicon
        relaunch = f'"{sys.executable}"' if FROZEN else f'"{sys.executable}" "{os.path.abspath(__file__)}"'
        def remember(geo):        # called when you move, resize or maximise the window
            with app.cfg_lock:
                if app.cfg["settings"].get("window") != geo:
                    app.cfg["settings"]["window"] = geo
                    save_config(app.cfg)
        _window_geo["get"] = lambda: app.cfg["settings"].get("window")
        def go(page):
            engine.goto = [engine.goto[0] + 1, page]
        _ui["goto"] = go
        if not demo and "XCON_PORT" not in os.environ:
            for h in winicon.find_windows(WINDOW_TITLE):    # left over from an XCon that has closed
                winicon.user32.PostMessageW(h, 0x10, 0, 0)
            for _ in range(20):
                if not winicon.find_windows(WINDOW_TITLE):
                    break
                time.sleep(0.1)
        _ui["watcher"] = winicon.WindowIcon(ICON_FILE, WINDOW_TITLE, "XCon.Utility", relaunch,
                           on_geometry=None if demo else remember,
                           initial_geometry=None if demo else window_target)
        _ui["watcher"].start()
    except Exception as e:  # cosmetic only
        print("window icon unavailable:", e, file=sys.stderr)
    if "--no-ui" not in args:
        threading.Timer(0.3, open_ui).start()
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        engine.running = False
        with engine.lock:
            engine._release_everything()


if __name__ == "__main__":
    main()
