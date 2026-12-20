"""XCon's on-screen keyboard, driven by the controller.

Windows' own On-Screen Keyboard and touch keyboard are protected accessibility apps: Windows
ignores simulated clicks sent to them, so a controller-driven cursor can't press their keys.
This keyboard is XCon's own window instead. It never takes focus (WS_EX_NOACTIVATE), so the
characters it types go to whatever app you were using. Drive it with the controller
(D-pad or left stick to move, A to type) or click it with a real mouse or touch.

Standard library only: Win32 + GDI+ through ctypes, on its own UI thread.
"""
import ctypes
import threading
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
gdiplus = ctypes.WinDLL("gdiplus")
try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:
    dwmapi = None
try:
    shcore = ctypes.WinDLL("shcore")
except OSError:
    shcore = None

LRESULT = ctypes.c_ssize_t
WPARAM, LPARAM = ctypes.c_size_t, ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
WM_DESTROY, WM_PAINT, WM_ERASEBKGND, WM_MOUSEACTIVATE = 0x0002, 0x000F, 0x0014, 0x0021
WM_LBUTTONDOWN, WM_NCHITTEST, WM_APP = 0x0201, 0x0084, 0x8000
WM_KB_SHOW, WM_KB_HIDE, WM_KB_REDRAW = WM_APP + 11, WM_APP + 12, WM_APP + 13
MA_NOACTIVATE = 3
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0010, 0x0040
MONITOR_DEFAULTTONEAREST = 2
DT_CENTER, DT_VCENTER, DT_SINGLELINE, DT_LEFT, DT_NOPREFIX = 0x1, 0x4, 0x20, 0x0, 0x800
TRANSPARENT = 1

VK_BACK, VK_TAB, VK_RETURN, VK_LEFT, VK_RIGHT = 0x08, 0x09, 0x0D, 0x25, 0x27

# Low-level input hooks: used only while the keyboard is open, to hide it when you go back to
# your real keyboard or mouse. Windows flags input that apps simulate (like XCon's own) as
# "injected", so only real hardware counts.
WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
MOUSE_DOWNS = {0x0201, 0x0204, 0x0207, 0x020B}   # left, right, middle, X button
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL), ("rcPaint", RECT), ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", wintypes.BOOL), ("SuppressExternalCodecs", wintypes.BOOL)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.BeginPaint.restype = wintypes.HDC
user32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(RECT), wintypes.UINT]
user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH]
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wintypes.HANDLE
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC,
                         ctypes.c_int, ctypes.c_int, wintypes.DWORD]
gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
gdi32.CreateFontW.restype = wintypes.HFONT

GP = ctypes.c_void_p
gdiplus.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p]
gdiplus.GdipCreateFromHDC.argtypes = [wintypes.HDC, ctypes.POINTER(GP)]
gdiplus.GdipDeleteGraphics.argtypes = [GP]
gdiplus.GdipSetSmoothingMode.argtypes = [GP, ctypes.c_int]
gdiplus.GdipCreateSolidFill.argtypes = [ctypes.c_uint32, ctypes.POINTER(GP)]
gdiplus.GdipDeleteBrush.argtypes = [GP]
gdiplus.GdipCreatePath.argtypes = [ctypes.c_int, ctypes.POINTER(GP)]
gdiplus.GdipDeletePath.argtypes = [GP]
gdiplus.GdipAddPathArc.argtypes = [GP] + [ctypes.c_float] * 6
gdiplus.GdipClosePathFigure.argtypes = [GP]
gdiplus.GdipFillPath.argtypes = [GP, GP, GP]
gdiplus.GdipFillEllipse.argtypes = [GP, GP] + [ctypes.c_float] * 4
gdiplus.GdipCreatePen1.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_int, ctypes.POINTER(GP)]
gdiplus.GdipDeletePen.argtypes = [GP]
gdiplus.GdipDrawPath.argtypes = [GP, GP, GP]


def rgb(hex_):
    """'#RRGGBB' -> GDI COLORREF (0x00BBGGRR)."""
    h = hex_.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def argb(hex_, a=255):
    h = hex_.lstrip("#")
    return (a << 24) | int(h, 16)


# Look: a flat dark keyboard like Windows 11's own touch keyboard. Letter keys are a shade
# lighter than function keys; the controller's focus is a white outline (Windows' own gamepad
# focus style); presses flash in the Windows accent colour.
C_PANEL, C_BAR = "#1C1C1C", "#1C1C1C"
C_KEY, C_FUNC, C_FOCUS_FILL = "#3B3B3B", "#2B2B2B", "#4A4A4A"
C_TEXT, C_FUNC_TEXT, C_MUTED = "#FFFFFF", "#E4E4E4", "#9D9D9D"
FACE = {"A": "#2FCB5E", "B": "#FF4655", "X": "#3A9BFF", "Y": "#FFCC33"}


def _accent():
    """The user's Windows accent colour, light shade (what Windows uses on dark surfaces)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as k:
            pal = winreg.QueryValueEx(k, "AccentPalette")[0]
        r, g, b = pal[4], pal[5], pal[6]          # entry 1: light accent
        return f"#{r:02X}{g:02X}{b:02X}"
    except (OSError, IndexError, ImportError):
        return "#4CC2FF"


# Controller button shown as a small badge on the key it stands for.
BADGE = {"back": "B", "space": "X", "close": "Y", "shift": "LB", "page": "RB",
         "left": "LT", "right": "RT", "enter": "≡"}

# Each key: (label, action, width in units). Every row on a page adds up to the same width.
LETTERS = [
    [("Tab", ("tab",), 1.5)] + [(c, ("ch", c), 1) for c in "qwertyuiop"] + [("⌫", ("back",), 1.5)],
    [("Caps", ("caps",), 1.75)] + [(c, ("ch", c), 1) for c in "asdfghjkl'"] + [("↵", ("enter",), 1.25)],
    [("⇧", ("shift",), 1.5)] + [(c, ("ch", c), 1) for c in "zxcvbnm,.?"] + [("⇧", ("shift",), 1.5)],
    [("&123", ("page",), 1.5), ("←", ("left",), 1), ("", ("space",), 8), ("→", ("right",), 1),
     ("Hide", ("close",), 1.5)],
]
SYMBOLS = [
    [("Tab", ("tab",), 1.5)] + [(c, ("ch", c), 1) for c in "1234567890"] + [("⌫", ("back",), 1.5)],
    [(c, ("ch", c), 1) for c in "!@#$%^&*()"] + [("|", ("ch", "|"), 1), ("↵", ("enter",), 2)],
    [(c, ("ch", c), 1) for c in "-_=+[]{}<>"] + [(c, ("ch", c), 1) for c in ";:/"],
    [("abc", ("page",), 1.5), ("←", ("left",), 1), ("\\", ("ch", "\\"), 1), ("~", ("ch", "~"), 1),
     ("", ("space",), 4), ("`", ("ch", "`"), 1), ('"', ("ch", '"'), 1), ("→", ("right",), 1),
     ("Hide", ("close",), 1.5)],
]
ROW_UNITS = 13
ROW_INDENT = [0, 0, 0, 0]
HINT = "D-pad or left stick to move  ·  A to type  ·  hold B to delete"

# AppBar (docking): reserves the strip at the bottom of the screen like the taskbar does, so
# maximised apps shrink to make room instead of being covered.
ABM_NEW, ABM_REMOVE, ABM_QUERYPOS, ABM_SETPOS = 0, 1, 2, 3
ABE_BOTTOM = 3


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", RECT), ("lParam", LPARAM)]


shell32 = ctypes.WinDLL("shell32")
shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
shell32.SHAppBarMessage.restype = ctypes.c_size_t

REPEAT_DELAY, REPEAT_EVERY = 0.38, 0.075
STICK_ON, STICK_OFF = 0.6, 0.4


class PadKeyboard(threading.Thread):
    """Thread-safe API (called from the engine thread): show(), hide(), toggle(), visible,
    update(pressed, released, buttons, state, now, close_buttons)."""

    def __init__(self, out):
        super().__init__(daemon=True)
        self.out = out
        self.lock = threading.Lock()
        self.visible = False
        self.page = LETTERS
        self.shift = False
        self.caps = False
        self.row, self.col = 1, 5      # starts on "g"
        self.want_x = None      # column remembered across up/down moves
        self.auto = False       # opened automatically for a text box (so it may close itself too)
        self.hide_on_real_input = True
        self._hooks = []
        self._rect = None
        self.hwnd = None
        self.scale = 1.0
        self.geom = []          # [(row, col, RECT-tuple)] for mouse hits, in client pixels
        self.flash = None       # (row, col, until) brief highlight after typing
        self.docked = False     # registered as an app bar (screen space reserved)
        self.accent = _accent()
        self._held = {}         # repeat key -> next time
        self._stick = None      # current stick direction
        self._stick_next = 0.0
        self._ready = threading.Event()

    # -- public ---------------------------------------------------------------
    def wait_ready(self, timeout=3.0):
        return self._ready.wait(timeout)

    def show(self, auto=False):
        if self.hwnd:
            with self.lock:
                self.visible = True
                self.auto = auto
                self._held.clear()
                self._stick = None
            user32.PostMessageW(self.hwnd, WM_KB_SHOW, 0, 0)

    def hide(self):
        with self.lock:
            self.visible = False
            self.auto = False
            self._held.clear()
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_KB_HIDE, 0, 0)

    def toggle(self):
        (self.hide if self.visible else self.show)()

    def update(self, pressed, released, buttons, st, now, close_buttons=()):
        """Feed one controller frame while the keyboard is open."""
        with self.lock:
            for b in pressed:
                if b in close_buttons or b in ("Y", "BACK"):
                    self._close_locked()
                    return
                self._press_locked(b, now)
            for b in list(self._held):
                if b not in buttons:
                    del self._held[b]
                elif now >= self._held[b]:
                    self._held[b] = now + REPEAT_EVERY
                    self._act_button_locked(b)
            # Left stick navigates like the D-pad, with hysteresis and repeat.
            mag_x, mag_y = abs(st.lx), abs(st.ly)
            d = None
            if max(mag_x, mag_y) >= (STICK_OFF if self._stick else STICK_ON):
                d = ("DRIGHT" if st.lx > 0 else "DLEFT") if mag_x > mag_y else ("DUP" if st.ly > 0 else "DDOWN")
            if d != self._stick:
                self._stick = d
                if d:
                    self._move_locked(d)
                    self._stick_next = now + REPEAT_DELAY
            elif d and now >= self._stick_next:
                self._stick_next = now + REPEAT_EVERY
                self._move_locked(d)
        self._redraw()

    # -- controller handling ------------------------------------------------
    def _press_locked(self, b, now):
        if b in ("DUP", "DDOWN", "DLEFT", "DRIGHT", "B", "LT", "RT"):
            self._act_button_locked(b)
            self._held[b] = now + REPEAT_DELAY
        elif b == "A":
            self._activate_locked(self.row, self.col)
        elif b == "X":
            self._do_locked(("space",))
        elif b == "LB":
            self._do_locked(("shift",))
        elif b == "RB":
            self._do_locked(("page",))
        elif b == "START":
            self._do_locked(("enter",))

    def _act_button_locked(self, b):
        if b in ("DUP", "DDOWN", "DLEFT", "DRIGHT"):
            self._move_locked(b)
        elif b == "B":
            self._do_locked(("back",))
        elif b == "LT":
            self._do_locked(("left",))
        elif b == "RT":
            self._do_locked(("right",))

    def _move_locked(self, d):
        rows = self.page
        if d in ("DLEFT", "DRIGHT"):
            n = len(rows[self.row])
            self.col = (self.col + (1 if d == "DRIGHT" else -1)) % n
            self.want_x = None
            return
        # Up/down: land on the key nearest the remembered column.
        if self.want_x is None:
            self.want_x = self._centre(self.row, self.col)
        cx = self.want_x
        self.row = (self.row + (1 if d == "DDOWN" else -1)) % len(rows)
        best, best_d = 0, 1e9
        for i in range(len(rows[self.row])):
            dist = abs(self._centre(self.row, i) - cx)
            if dist < best_d - 1e-6:
                best, best_d = i, dist
        self.col = best

    def _centre(self, r, c):
        x = ROW_INDENT[r]
        for i, k in enumerate(self.page[r]):
            if i == c:
                return x + k[2] / 2
            x += k[2]
        return x

    def _activate_locked(self, r, c):
        key = self.page[r][c]
        self.flash = (r, c, time.perf_counter() + 0.12)
        self._do_locked(key[1])

    def _do_locked(self, action):
        kind = action[0]
        if kind == "ch":
            ch = action[1]
            if self.page is LETTERS and (self.shift or self.caps):
                ch = ch.upper()
            self.out.text(ch)
            if self.shift and not self.caps:
                self.shift = False
        elif kind == "space":
            self.out.text(" ")
        elif kind == "shift":
            # tap: one capital; tap again while on: caps lock; again: off
            if self.caps:
                self.caps = self.shift = False
            elif self.shift:
                self.caps = True
            else:
                self.shift = True
        elif kind == "caps":
            self.caps = not self.caps
            self.shift = False
        elif kind == "page":
            self.page = SYMBOLS if self.page is LETTERS else LETTERS
            self.want_x = None
            self.col = min(self.col, len(self.page[self.row]) - 1)
        elif kind == "close":
            self._close_locked()
        else:
            vk = {"back": VK_BACK, "enter": VK_RETURN, "tab": VK_TAB, "left": VK_LEFT, "right": VK_RIGHT}[kind]
            self.out.key(vk, True)
            self.out.key(vk, False)

    def _close_locked(self):
        self.visible = False
        self.auto = False
        self._held.clear()
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_KB_HIDE, 0, 0)

    def _redraw(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_KB_REDRAW, 0, 0)

    # -- window ---------------------------------------------------------------
    def _place(self):
        fg = user32.GetForegroundWindow()
        mon = user32.MonitorFromWindow(fg or self.hwnd, MONITOR_DEFAULTTONEAREST)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(mon, ctypes.byref(mi))
        dpi = 96
        if shcore:
            dx, dy = ctypes.c_uint(), ctypes.c_uint()
            if shcore.GetDpiForMonitor(mon, 0, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                dpi = dx.value or 96
        self.scale = s = dpi / 96.0
        m = mi.rcMonitor
        w = m.right - m.left
        keys_w = min(w - 24 * s, 1180 * s)
        h = int(min((m.bottom - m.top) * 0.36, keys_w * 0.26 + 46 * s))
        # Dock as an app bar along the bottom edge (above the taskbar), like the touch keyboard.
        abd = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA), hWnd=self.hwnd, uEdge=ABE_BOTTOM)
        if not self.docked:
            self.docked = bool(shell32.SHAppBarMessage(ABM_NEW, ctypes.byref(abd)))
        if self.docked:
            abd.rc = RECT(m.left, m.bottom - h, m.right, m.bottom)
            shell32.SHAppBarMessage(ABM_QUERYPOS, ctypes.byref(abd))
            abd.rc.top = abd.rc.bottom - h
            shell32.SHAppBarMessage(ABM_SETPOS, ctypes.byref(abd))
            x, y, w, h = abd.rc.left, abd.rc.top, abd.rc.right - abd.rc.left, abd.rc.bottom - abd.rc.top
        else:   # docking refused: sit just above the work area's bottom edge
            wa = mi.rcWork
            x, y, w = wa.left, wa.bottom - h, wa.right - wa.left
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def _undock(self):
        if self.docked:
            abd = APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA), hWnd=self.hwnd)
            shell32.SHAppBarMessage(ABM_REMOVE, ctypes.byref(abd))
            self.docked = False

    def _font(self, px, weight=600):
        return gdi32.CreateFontW(-int(px), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")

    def _rounded(self, g, brush, x, y, w, h, r):
        path = GP()
        gdiplus.GdipCreatePath(0, ctypes.byref(path))
        d = 2 * r
        gdiplus.GdipAddPathArc(path, x, y, d, d, 180, 90)
        gdiplus.GdipAddPathArc(path, x + w - d, y, d, d, 270, 90)
        gdiplus.GdipAddPathArc(path, x + w - d, y + h - d, d, d, 0, 90)
        gdiplus.GdipAddPathArc(path, x, y + h - d, d, d, 90, 90)
        gdiplus.GdipClosePathFigure(path)
        gdiplus.GdipFillPath(g, brush, path)
        gdiplus.GdipDeletePath(path)

    def _brush(self, color, a=255):
        b = GP()
        gdiplus.GdipCreateSolidFill(argb(color, a), ctypes.byref(b))
        return b

    def _rounded_path(self, x, y, w, h, r):
        path = GP()
        gdiplus.GdipCreatePath(0, ctypes.byref(path))
        d = 2 * r
        gdiplus.GdipAddPathArc(path, x, y, d, d, 180, 90)
        gdiplus.GdipAddPathArc(path, x + w - d, y, d, d, 270, 90)
        gdiplus.GdipAddPathArc(path, x + w - d, y + h - d, d, d, 0, 90)
        gdiplus.GdipAddPathArc(path, x, y + h - d, d, d, 90, 90)
        gdiplus.GdipClosePathFigure(path)
        return path

    def _outline(self, g, color, x, y, w, h, r, width):
        pen = GP()
        gdiplus.GdipCreatePen1(argb(color), width, 2, ctypes.byref(pen))
        path = self._rounded_path(x, y, w, h, r)
        gdiplus.GdipDrawPath(g, pen, path)
        gdiplus.GdipDeletePath(path)
        gdiplus.GdipDeletePen(pen)

    def _paint(self, hdc):
        rc = RECT()
        user32.GetClientRect(self.hwnd, ctypes.byref(rc))
        W, H = rc.right, rc.bottom
        mem = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, W, H)
        old_bmp = gdi32.SelectObject(mem, bmp)
        bg = gdi32.CreateSolidBrush(rgb(C_PANEL))
        user32.FillRect(mem, ctypes.byref(rc), bg)
        gdi32.DeleteObject(bg)

        s = self.scale
        with self.lock:
            page, sel, shift, caps, flash = self.page, (self.row, self.col), self.shift, self.caps, self.flash
        if flash and time.perf_counter() > flash[2]:
            flash = None
        bar, gap, padv = 38 * s, 6 * s, 10 * s
        keys_w = min(W - 24 * s, 1180 * s)
        left = (W - keys_w) / 2
        unit = (keys_w - gap * (ROW_UNITS - 1)) / ROW_UNITS
        kh = (H - bar - padv - gap * (len(page) - 1)) / len(page)
        rad = 5 * s

        g = GP()
        gdiplus.GdipCreateFromHDC(mem, ctypes.byref(g))
        gdiplus.GdipSetSmoothingMode(g, 4)
        texts, geom, badges = [], [], []
        upper = page is LETTERS and (shift or caps)
        for r, row in enumerate(page):
            x = left + ROW_INDENT[r] * (unit + gap)
            y = bar + r * (kh + gap)
            for c, (label, action, units) in enumerate(row):
                w = units * unit + (units - 1) * gap
                kind = action[0]
                func = kind != "ch"
                lit = (kind == "shift" and (shift or caps)) or (kind == "caps" and caps)
                focus = (r, c) == sel
                if focus and flash and flash[:2] == (r, c):
                    fill = self.accent
                elif focus:
                    fill = C_FOCUS_FILL
                else:
                    fill = C_FUNC if func else C_KEY
                b = self._brush(fill)
                path = self._rounded_path(x, y, w, kh, rad)
                gdiplus.GdipFillPath(g, b, path)
                gdiplus.GdipDeletePath(path)
                gdiplus.GdipDeleteBrush(b)
                if focus:   # Windows-style gamepad focus: white outline just outside the key
                    o = 2.5 * s
                    self._outline(g, "#FFFFFF", x - o / 2 - 1 * s, y - o / 2 - 1 * s,
                                  w + o + 2 * s, kh + o + 2 * s, rad + 2 * s, o)
                if kind == "ch" and upper:
                    label = label.upper()
                if kind == "shift" and caps:
                    label = "⇪"
                color = self.accent if lit else (C_TEXT if not func else C_FUNC_TEXT)
                if focus and flash and flash[:2] == (r, c):
                    color = "#000000"
                big = not func or label in ("⌫", "↵", "⇧", "⇪", "←", "→")
                texts.append((label, (x, y, x + w, y + kh), color, "key" if big else "func"))
                if kind == "space":   # the space bar shows its button in the middle, like a label
                    texts.append(("Space", (x, y, x + w, y + kh), C_MUTED, "func"))
                btn = BADGE.get(kind)
                if btn:
                    badges.append((btn, x + w, y))
                geom.append((r, c, (int(x), int(y), int(x + w), int(y + kh))))
                x += w + gap
        # Badges: the controller button for that key, top-right corner.
        badge_text = []
        for btn, rx, ty in badges:
            bh = 15 * s
            if btn in FACE:
                b = self._brush(FACE[btn])
                gdiplus.GdipFillEllipse(g, b, rx - bh - 5 * s, ty + 5 * s, bh, bh)
                gdiplus.GdipDeleteBrush(b)
                badge_text.append((btn, (rx - bh - 5 * s, ty + 5 * s, rx - 5 * s, ty + 5 * s + bh), "#101010"))
            else:
                bw = (len(btn) * 7 + 9) * s if btn != "≡" else bh
                b = self._brush("#5A5A5A")
                path = self._rounded_path(rx - bw - 5 * s, ty + 5 * s, bw, bh, 4 * s)
                gdiplus.GdipFillPath(g, b, path)
                gdiplus.GdipDeletePath(path)
                gdiplus.GdipDeleteBrush(b)
                badge_text.append((btn, (rx - bw - 5 * s, ty + 5 * s, rx - 5 * s, ty + 5 * s + bh), "#FFFFFF"))
        gdiplus.GdipDeleteGraphics(g)

        gdi32.SetBkMode(mem, TRANSPARENT)
        fonts = {"key": self._font(min(kh * 0.36, 24 * s), 400), "func": self._font(min(kh * 0.25, 15 * s), 400),
                 "badge": self._font(10 * s, 700), "bar": self._font(13 * s, 400)}
        def draw(text, box, color, font, flags=DT_CENTER):
            gdi32.SelectObject(mem, fonts[font])
            gdi32.SetTextColor(mem, rgb(color))
            r_ = RECT(int(box[0]), int(box[1]), int(box[2]), int(box[3]))
            user32.DrawTextW(mem, text, -1, ctypes.byref(r_), flags | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX)
        for label, box, color, font in texts:
            draw(label, box, color, font)
        for btn, box, color in badge_text:
            draw(btn, box, color, "badge")
        # Top bar: name on the left, how to drive it in the middle, close on the right.
        draw("XCon keyboard", (left, 0, left + 300 * s, bar), C_MUTED, "bar", DT_LEFT)
        draw(HINT, (left, 0, left + keys_w, bar), C_MUTED, "bar")
        close = (left + keys_w - 34 * s, 4 * s, left + keys_w, bar - 4 * s)
        draw("✕", close, C_FUNC_TEXT, "bar")
        geom.append((-1, -1, tuple(int(v) for v in close)))
        gdi32.BitBlt(hdc, 0, 0, W, H, mem, 0, 0, 0x00CC0020)  # SRCCOPY
        gdi32.SelectObject(mem, old_bmp)
        for f in fonts.values():
            gdi32.DeleteObject(f)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        self.geom = geom

    # -- real keyboard / mouse watching (only while open) ----------------------
    def _kb_hook(self, code, wparam, lparam):
        if code >= 0 and wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not info.flags & LLKHF_INJECTED:
                self._real_input()
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _mouse_hook(self, code, wparam, lparam):
        if code >= 0 and wparam in MOUSE_DOWNS:
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            r = self._rect
            inside = r and r[0] <= info.pt.x < r[2] and r[1] <= info.pt.y < r[3]
            if not info.flags & LLMHF_INJECTED and not inside:   # clicking its own keys is fine
                self._real_input()
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _real_input(self):
        if self.visible:
            self.visible = False
            self.auto = False
            user32.PostMessageW(self.hwnd, WM_KB_HIDE, 0, 0)

    def _hook(self, on):
        if on and not self._hooks and self.hide_on_real_input:
            hinst = kernel32.GetModuleHandleW(None)
            self._kp, self._mp = HOOKPROC(self._kb_hook), HOOKPROC(self._mouse_hook)
            for kind, proc in ((WH_KEYBOARD_LL, self._kp), (WH_MOUSE_LL, self._mp)):
                h = user32.SetWindowsHookExW(kind, proc, hinst, 0)
                if h:
                    self._hooks.append(h)
        elif not on:
            for h in self._hooks:
                user32.UnhookWindowsHookEx(h)
            self._hooks = []

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE          # clicking never steals focus from the app you type into
        if msg == WM_LBUTTONDOWN:         # real mouse / touch also works
            x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value
            for r, c, (l, t, rr, bb) in self.geom:
                if l <= x < rr and t <= y < bb:
                    if r < 0:                       # the ✕ in the top bar
                        self.hide()
                        break
                    with self.lock:
                        self.row, self.col, self.want_x = r, c, None
                        self._activate_locked(r, c)
                    user32.InvalidateRect(hwnd, None, False)
                    break
            return 0
        if msg == WM_ERASEBKGND:
            return 1
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            try:
                self._paint(hdc)
            finally:
                user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_KB_SHOW:
            self._place()
            r = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            self._rect = (r.left, r.top, r.right, r.bottom)
            self._hook(True)
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            user32.InvalidateRect(hwnd, None, False)
            return 0
        if msg == WM_KB_HIDE:
            if not self.visible:
                user32.ShowWindow(hwnd, SW_HIDE)
                self._undock()          # give the screen space back
                self._hook(False)
            return 0
        if msg == WM_KB_REDRAW:
            user32.InvalidateRect(hwnd, None, False)
            return 0
        if msg == WM_DESTROY:
            self._undock()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self):
        token = ctypes.c_size_t()
        si = GdiplusStartupInput(1, None, False, False)
        gdiplus.GdiplusStartup(ctypes.byref(token), ctypes.byref(si), None)
        hinst = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._wndproc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc, wc.hInstance, wc.lpszClassName = self._proc, hinst, "XConKeyboard"
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))  # IDC_ARROW
        user32.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, "XConKeyboard",
                                           "XCon keyboard", WS_POPUP, 0, 0, 10, 10, None, None, hinst, None)
        if dwmapi:  # Windows 11: rounded corners + shadow
            pref = ctypes.c_int(1)          # DWMWCP_DONOTROUND: it's docked edge to edge
            dwmapi.DwmSetWindowAttribute(self.hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
