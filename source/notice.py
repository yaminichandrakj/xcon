"""The card in the corner that says a new XCon is out.

It stays until a button is clicked: Windows' own notifications vanish after a few seconds, and
never appear at all while Do not disturb is on. It never takes focus from what you are doing.
Standard library only (ctypes); each card runs its own message loop on its own thread.
"""
import ctypes
import threading
from ctypes import wintypes

import tray as t        # shares its Win32 types and declarations

user32, kernel32, gdi32 = t.user32, t.kernel32, ctypes.WinDLL("gdi32")
try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:
    dwmapi = None

WS_POPUP, WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000000, 0x8, 0x80, 0x08000000
WM_PAINT, WM_ERASEBKGND, WM_MOUSEACTIVATE, WM_SETCURSOR = 0x000F, 0x0014, 0x0021, 0x0020
MA_NOACTIVATE, SW_SHOWNOACTIVATE, SPI_GETWORKAREA = 3, 4, 0x30
DT_SINGLELINE, DT_VCENTER, DT_CENTER, DT_NOPREFIX, DT_END_ELLIPSIS = 0x20, 0x4, 0x1, 0x800, 0x8000
W, H = 372, 132                                             # at 100% scaling
BUTTONS = {"go": (18, 84, 138, 34), "later": (164, 84, 84, 34)}     # x, y, width, height
BG, EDGE, INK, MUTED, FILL, FILL_INK, PLAIN = "1d1d22", "3c3c46", "f4f4f6", "a9a9b4", "7c5cff", "ffffff", "2e2e36"


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL), ("rcPaint", wintypes.RECT),
                ("fRestore", wintypes.BOOL), ("fIncUpdate", wintypes.BOOL), ("rgb", ctypes.c_byte * 32)]


H_ = ctypes.c_void_p
for fn, res, args in (
        (user32.BeginPaint, H_, [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]),
        (user32.EndPaint, wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]),
        (user32.InvalidateRect, wintypes.BOOL, [wintypes.HWND, H_, wintypes.BOOL]),
        (user32.ShowWindow, wintypes.BOOL, [wintypes.HWND, ctypes.c_int]),
        (user32.DrawTextW, ctypes.c_int, [H_, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]),
        (user32.FillRect, ctypes.c_int, [H_, ctypes.POINTER(wintypes.RECT), H_]),
        (user32.LoadCursorW, H_, [H_, H_]), (user32.SetCursor, H_, [H_]),
        (user32.SystemParametersInfoW, wintypes.BOOL, [wintypes.UINT, wintypes.UINT, H_, wintypes.UINT]),
        (gdi32.CreateSolidBrush, H_, [wintypes.DWORD]), (gdi32.CreatePen, H_, [ctypes.c_int, ctypes.c_int, wintypes.DWORD]),
        (gdi32.SelectObject, H_, [H_, H_]), (gdi32.DeleteObject, wintypes.BOOL, [H_]),
        (gdi32.SetTextColor, wintypes.DWORD, [H_, wintypes.DWORD]), (gdi32.SetBkMode, ctypes.c_int, [H_, ctypes.c_int]),
        (gdi32.RoundRect, wintypes.BOOL, [H_] + [ctypes.c_int] * 6),
        (gdi32.CreateFontW, H_, [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR])):
    fn.restype, fn.argtypes = res, args


def _rgb(h):
    return int(h[4:6] + h[2:4] + h[0:2], 16)


class Notice(threading.Thread):
    """status() -> (title, text, main button or "" while busy), or None to close the card.
    go() and later() run when their button is clicked; "Later" also closes the card."""

    def __init__(self, status, go, later):
        super().__init__(daemon=True)
        self.status, self.go, self.later = status, go, later
        self.hwnd, self.shown = None, status()
        self.closed = threading.Event()

    def close(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, t.WM_CLOSE, 0, 0)

    def _px(self, n):
        return round(n * self.scale)

    def _text(self, dc, text, box, size, weight, colour, flags=0):
        font = gdi32.CreateFontW(-self._px(size), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        old = gdi32.SelectObject(dc, font)
        gdi32.SetTextColor(dc, _rgb(colour))
        x, y, w, h = (self._px(n) for n in box)
        user32.DrawTextW(dc, text, -1, ctypes.byref(wintypes.RECT(x, y, x + w, y + h)),
                         DT_SINGLELINE | DT_VCENTER | DT_NOPREFIX | DT_END_ELLIPSIS | flags)
        gdi32.SelectObject(dc, old)
        gdi32.DeleteObject(font)

    def _box(self, dc, box, fill, edge, radius):
        brush, pen = gdi32.CreateSolidBrush(_rgb(fill)), gdi32.CreatePen(0, 1, _rgb(edge))
        a, b = gdi32.SelectObject(dc, brush), gdi32.SelectObject(dc, pen)
        x, y, w, h = (self._px(n) for n in box)
        gdi32.RoundRect(dc, x, y, x + w, y + h, self._px(radius), self._px(radius))
        gdi32.SelectObject(dc, a)
        gdi32.SelectObject(dc, b)
        gdi32.DeleteObject(brush)
        gdi32.DeleteObject(pen)

    def _paint(self, hwnd):
        ps = PAINTSTRUCT()
        dc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        title, text, action = self.shown
        gdi32.SetBkMode(dc, 1)
        brush = gdi32.CreateSolidBrush(_rgb(BG))
        user32.FillRect(dc, ctypes.byref(wintypes.RECT(0, 0, self._px(W), self._px(H))), brush)
        gdi32.DeleteObject(brush)
        self._text(dc, title, (18, 14, W - 36, 24), 15, 600, INK)
        self._text(dc, text, (18, 40, W - 36, 22), 13, 400, MUTED)
        if action:
            self._box(dc, BUTTONS["go"], FILL, FILL, 12)
            self._text(dc, action, BUTTONS["go"], 13, 600, FILL_INK, DT_CENTER)
            self._box(dc, BUTTONS["later"], PLAIN, EDGE, 12)
            self._text(dc, "Later", BUTTONS["later"], 13, 400, INK, DT_CENTER)
        user32.EndPaint(hwnd, ctypes.byref(ps))

    def _hit(self, x, y):
        if self.shown[2]:
            for name, (bx, by, bw, bh) in BUTTONS.items():
                if self._px(bx) <= x < self._px(bx + bw) and self._px(by) <= y < self._px(by + bh):
                    return name
        return None

    def _refresh(self, hwnd):
        now = self.status()
        if now is None:
            user32.DestroyWindow(hwnd)
        elif now != self.shown:
            self.shown = now
            user32.InvalidateRect(hwnd, None, False)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_PAINT:
                self._paint(hwnd)
                return 0
            if msg == WM_ERASEBKGND:
                return 1
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == t.WM_LBUTTONUP:
                name = self._hit(lparam & 0xFFFF, lparam >> 16 & 0xFFFF)
                if name == "go":
                    self.go()
                    self._refresh(hwnd)
                elif name == "later":
                    self.later()
                    user32.DestroyWindow(hwnd)
                return 0
            if msg == t.WM_TIMER:
                self._refresh(hwnd)
                return 0
            if msg == t.WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == t.WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception as e:      # a click must never take XCon down
            print("update card failed:", e)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self):
        try:
            self._run()
        finally:
            self.hwnd = None
            self.closed.set()

    def _run(self):
        try:
            self.scale = user32.GetDpiForSystem() / 96
        except AttributeError:
            self.scale = 1.0
        hinst = kernel32.GetModuleHandleW(None)
        self._proc = t.WNDPROC(self._wndproc)       # keep a reference
        wc = t.WNDCLASSEXW()
        wc.cbSize, wc.lpfnWndProc, wc.hInstance = ctypes.sizeof(t.WNDCLASSEXW), self._proc, hinst
        wc.hCursor = user32.LoadCursorW(None, 32512)
        wc.lpszClassName = name = f"XConNotice{id(self)}"
        user32.RegisterClassExW(ctypes.byref(wc))
        area = wintypes.RECT()
        user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0)
        w, h, gap = self._px(W), self._px(H), self._px(16)
        self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, name, "XCon update", WS_POPUP,
                                           area.right - w - gap, area.bottom - h - gap, w, h, None, None, hinst, None)
        if not self.hwnd or self.shown is None:
            return
        if dwmapi:                                  # Windows 11: rounded corners, thin border
            for attr, value in ((33, 2), (34, _rgb(EDGE))):
                dwmapi.DwmSetWindowAttribute(wintypes.HWND(self.hwnd), attr, ctypes.byref(ctypes.c_uint(value)), 4)
        user32.SetTimer(self.hwnd, 1, 300, None)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
