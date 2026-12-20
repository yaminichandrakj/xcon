"""What is on screen that XCon should make way for.

- Windows' own touch keyboard: whether it is showing (IFrameworkInputPane), and opening or
  closing it (ITipInvocation). Both are public shell interfaces, no window-class guessing.
- A full-screen app or game in front (SHQueryUserNotificationState, or a foreground window
  covering its whole monitor).

COM calls need a thread that has called CoInitialize; use one ScreenState per thread.
"""
import ctypes
import os
import uuid
from ctypes import wintypes

_ole = ctypes.WinDLL("ole32")
_user = ctypes.WinDLL("user32", use_last_error=True)
_shell = ctypes.WinDLL("shell32")

_user.GetForegroundWindow.restype = wintypes.HWND
_user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user.GetDesktopWindow.restype = wintypes.HWND
_user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_user.MonitorFromWindow.restype = wintypes.HANDLE
_user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]


class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                ("d", ctypes.c_ubyte * 8)]


def _guid(s):
    g = _GUID()
    ctypes.memmove(ctypes.byref(g), uuid.UUID(s).bytes_le, 16)
    return g


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


_CLSID_INPUT_PANE = _guid("d5120aa3-46ba-44c5-822d-ca8092c1fc72")   # FrameworkInputPane
_IID_INPUT_PANE = _guid("5752238b-24f0-495a-82f1-2fd593056796")     # IFrameworkInputPane
_CLSID_TIP = _guid("4ce576fa-83dc-4f88-951c-9d0782b4e376")          # UIHostNoLaunch
_IID_TIP = _guid("37c994e7-432b-4834-a2f7-dce1f13b834b")            # ITipInvocation

_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
_LOCATION = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.RECT))
_TOGGLE = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, wintypes.HWND)

# Windows' own shell surfaces: never "a game", even when they cover the screen.
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                  "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
                  "ForegroundStaging", "MultitaskingViewFrame", "TaskSwitcherWnd"}


def _vtable(p):
    return ctypes.cast(ctypes.cast(p, ctypes.POINTER(ctypes.c_void_p))[0],
                       ctypes.POINTER(ctypes.c_void_p))


class ScreenState:
    def __init__(self):
        _ole.CoInitialize(None)
        self._pane = ctypes.c_void_p()
        if _ole.CoCreateInstance(ctypes.byref(_CLSID_INPUT_PANE), None, 1,
                                 ctypes.byref(_IID_INPUT_PANE), ctypes.byref(self._pane)):
            self._pane = None

    # -- Windows touch keyboard ---------------------------------------------
    def touch_keyboard_visible(self):
        if not self._pane:
            return False
        r = wintypes.RECT()
        if _LOCATION(_vtable(self._pane)[6])(self._pane, ctypes.byref(r)):
            return False
        return r.right > r.left and r.bottom > r.top

    @staticmethod
    def toggle_touch_keyboard():
        """Open or close Windows' touch keyboard. False if it isn't available."""
        p = ctypes.c_void_p()
        if _ole.CoCreateInstance(ctypes.byref(_CLSID_TIP), None, 4, ctypes.byref(_IID_TIP),
                                 ctypes.byref(p)):
            return False
        try:
            return _TOGGLE(_vtable(p)[3])(p, _user.GetDesktopWindow()) == 0
        finally:
            _RELEASE(_vtable(p)[2])(p)

    # -- full-screen apps ----------------------------------------------------
    @staticmethod
    def fullscreen_app():
        """True when a full-screen game or app (not Windows itself, not XCon) is in front."""
        hwnd = _user.GetForegroundWindow()
        if not hwnd:
            return False
        pid = wintypes.DWORD()
        _user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():
            return False
        cls = ctypes.create_unicode_buffer(256)
        _user.GetClassNameW(hwnd, cls, 256)
        if cls.value in _SHELL_CLASSES:
            return False
        title = ctypes.create_unicode_buffer(256)
        _user.GetWindowTextW(hwnd, title, 256)
        if title.value == "XCon Utility":
            return False
        state = ctypes.c_int()
        if _shell.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in (2, 3):
            return True                       # QUNS_BUSY (full-screen app), QUNS_RUNNING_D3D_FULL_SCREEN
        r = wintypes.RECT()
        mi = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        if not _user.GetWindowRect(hwnd, ctypes.byref(r)) or \
                not _user.GetMonitorInfoW(_user.MonitorFromWindow(hwnd, 2), ctypes.byref(mi)):
            return False
        m = mi.rcMonitor
        return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
