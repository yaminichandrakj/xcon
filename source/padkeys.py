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


# Colours: XCon's dark zinc + violet accent, face buttons from the logo.
C_PANEL, C_KEY, C_KEY_ALT, C_SEL = "#111116", "#1F1F27", "#2A2A35", "#6C58F6"
C_TEXT, C_MUTED, C_ON = "#ECECF1", "#9A9AAE", "#C9C0FF"
FACE = {"A": "#2FCB5E", "B": "#FF4655", "X": "#3A9BFF", "Y": "#FFCC33"}

# Each key: (label, action, width in units). Every row adds up to 11.5 units.
_D = [(c, ("ch", c), 1) for c in "1234567890"]
LETTERS = [
    _D + [("⌫", ("back",), 1.5)],
    [("Tab", ("tab",), 1.5)] + [(c, ("ch", c), 1) for c in "qwertyuiop"],
    [(c, ("ch", c), 1) for c in "asdfghjkl'"] + [("Enter", ("enter",), 1)],
    [("⇧", ("shift",), 1.5)] + [(c, ("ch", c), 1) for c in "zxcvbnm,.?"],
    [("&123", ("page",), 1.5), ("←", ("left",), 1), ("Space", ("space",), 6), ("→", ("right",), 1),
     ("Hide", ("close",), 2)],
]
SYMBOLS = [
    _D + [("⌫", ("back",), 1.5)],
    [("Tab", ("tab",), 1.5)] + [(c, ("ch", c), 1) for c in "!@#$%^&*()"],
    [(c, ("ch", c), 1) for c in "-_=+[]{};:"] + [("Enter", ("enter",), 1)],
    [("\\", ("ch", "\\"), 1.5)] + [(c, ("ch", c), 1) for c in "/|<>\"`~,.?"],
    [("abc", ("page",), 1.5), ("←", ("left",), 1), ("Space", ("space",), 6), ("→", ("right",), 1),
     ("Hide", ("close",), 2)],
]
ROW_UNITS = 11.5
ROW_INDENT = [0, 0, 0.5, 0, 0]   # half-key stagger so columns line up like a real keyboard
HINTS = [("A", "Type"), ("B", "Delete"), ("X", "Space"), ("Y", "Close"),
         ("LB", "Shift"), ("RB", "Symbols"), ("LT RT", "Move cursor"), ("Menu", "Enter")]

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
        self.row, self.col = 2, 4
        self.want_x = None      # column remembered across up/down moves
        self.auto = False       # opened automatically for a text box (so it may close itself too)
        self.hide_on_real_input = True
        self._hooks = []
        self._rect = None
        self.hwnd = None
        self.scale = 1.0
        self.geom = []          # [(row, col, RECT-tuple)] for mouse hits, in client pixels
        self.flash = None       # (row, col, until) brief highlight after typing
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
        self.scale = dpi / 96.0
        wa = mi.rcWork
        avail_w = wa.right - wa.left
        w = int(min(avail_w * 0.94, 940 * self.scale))
        h = int(w * 0.36 + 44 * self.scale)
        x = wa.left + (avail_w - w) // 2
        y = wa.bottom - h - int(18 * self.scale)
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)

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
        pad, gap, foot = 14 * s, 6 * s, 40 * s
        unit = (W - 2 * pad - gap * (ROW_UNITS - 1)) / ROW_UNITS
        kh = (H - 2 * pad - foot - gap * (len(page) - 1)) / len(page)

        g = GP()
        gdiplus.GdipCreateFromHDC(mem, ctypes.byref(g))
        gdiplus.GdipSetSmoothingMode(g, 4)
        brushes = {k: self._brush(c) for k, c in
                   (("key", C_KEY), ("alt", C_KEY_ALT), ("sel", C_SEL), ("flash", "#8F80FF"), ("on", "#3A3260"))}
        labels, geom = [], []
        for r, row in enumerate(page):
            x = pad + ROW_INDENT[r] * (unit + gap)
            y = pad + r * (kh + gap)
            for c, (label, action, units) in enumerate(row):
                w = units * unit + (units - 1) * gap
                kind = action[0]
                special = kind not in ("ch",)
                active = (kind == "shift" and (shift or caps))
                if (r, c) == sel:
                    br = brushes["flash"] if flash and flash[:2] == (r, c) else brushes["sel"]
                else:
                    br = brushes["on"] if active else brushes["alt" if special else "key"]
                self._rounded(g, br, x, y, w, kh, 7 * s)
                if kind == "ch" and page is LETTERS and (shift or caps):
                    label = label.upper()
                if kind == "shift" and caps:
                    label = "⇪"
                color = "#FFFFFF" if (r, c) == sel else (C_ON if active else (C_MUTED if special and kind != "back" else C_TEXT))
                labels.append((label, (int(x), int(y), int(x + w), int(y + kh)), color, special))
                geom.append((r, c, (int(x), int(y), int(x + w), int(y + kh))))
                x += w + gap
        # Footer: coloured face-button hints, like the logo.
        fy = H - pad - foot + 8 * s
        hint_font_px = 12.5 * s
        fx = pad + 2 * s
        hint_spots = []
        for btn, text in HINTS:
            if btn in FACE:
                d = 18 * s
                b = self._brush(FACE[btn])
                gdiplus.GdipFillEllipse(g, b, fx, fy + (foot - 8 * s - d) / 2 - 4 * s, d, d)
                gdiplus.GdipDeleteBrush(b)
                hint_spots.append((btn, (int(fx), int(fy - 4 * s), int(fx + d), int(fy + foot - 16 * s)), "#0B0B0F", True))
                fx += d + 6 * s
            else:
                bw = (len(btn) * 7.4 + 12) * s
                b = self._brush(C_KEY_ALT)
                self._rounded(g, b, fx, fy + (foot - 8 * s - 18 * s) / 2 - 4 * s, bw, 18 * s, 5 * s)
                gdiplus.GdipDeleteBrush(b)
                hint_spots.append((btn, (int(fx), int(fy - 4 * s), int(fx + bw), int(fy + foot - 16 * s)), C_TEXT, True))
                fx += bw + 6 * s
            tw = (len(text) * 7.0 + 18) * s
            hint_spots.append((text, (int(fx), int(fy - 4 * s), int(fx + tw), int(fy + foot - 16 * s)), C_MUTED, False))
            fx += tw
        for b in brushes.values():
            gdiplus.GdipDeleteBrush(b)
        gdiplus.GdipDeleteGraphics(g)

        gdi32.SetBkMode(mem, TRANSPARENT)
        f_key, f_small, f_hint = self._font(19 * s), self._font(14 * s), self._font(hint_font_px, 600)
        for label, (l, t, rr, bb), color, special in labels:
            gdi32.SelectObject(mem, f_small if (special and len(label) > 1) else f_key)
            gdi32.SetTextColor(mem, rgb(color))
            box = RECT(l, t, rr, bb)
            user32.DrawTextW(mem, label, -1, ctypes.byref(box), DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX)
        gdi32.SelectObject(mem, f_hint)
        for text, (l, t, rr, bb), color, centred in hint_spots:
            gdi32.SetTextColor(mem, rgb(color))
            box = RECT(l, t, rr, bb)
            flags = (DT_CENTER if centred else DT_LEFT) | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX
            user32.DrawTextW(mem, text, -1, ctypes.byref(box), flags)
        gdi32.BitBlt(hdc, 0, 0, W, H, mem, 0, 0, 0x00CC0020)  # SRCCOPY
        gdi32.SelectObject(mem, old_bmp)
        for f in (f_key, f_small, f_hint):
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
                self._hook(False)
            return 0
        if msg == WM_KB_REDRAW:
            user32.InvalidateRect(hwnd, None, False)
            return 0
        if msg == WM_DESTROY:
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
            pref = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(self.hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
