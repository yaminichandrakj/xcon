"""XCon tray icon: notification-area icon, mini menu and a global on/off hotkey.

Standard library only (ctypes). Runs its own Win32 message loop on a background thread.
"""
import ctypes
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WPARAM, LPARAM = ctypes.c_size_t, ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

WM_DESTROY, WM_CLOSE, WM_COMMAND, WM_TIMER, WM_HOTKEY, WM_NULL = 0x0002, 0x0010, 0x0111, 0x0113, 0x0312, 0x0000
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0203, 0x0205, 0x007B
WM_APP = 0x8000
WM_TRAY, WM_REHOTKEY, WM_REFRESH = WM_APP + 1, WM_APP + 2, WM_APP + 3
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_SHOWTIP = 0x1, 0x2, 0x4, 0x80
NIF_INFO, NIIF_USER, NIIF_LARGE_ICON = 0x10, 0x4, 0x20
NIN_BALLOONUSERCLICK = 0x0405
MF_STRING, MF_SEPARATOR, MF_CHECKED, MF_GRAYED, MF_DEFAULT = 0x0, 0x800, 0x8, 0x1, 0x1000
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SM_CXSMICON, SM_CYSMICON = 49, 50
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
HOTKEY_ID = 0x5843  # "XC"

ID_OPEN, ID_TESTER, ID_TOGGLE, ID_STARTUP, ID_QUIT, ID_UPDATE = 1, 2, 3, 4, 5, 6


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", ctypes.c_wchar * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", ctypes.c_wchar * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", ctypes.c_wchar * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.LPVOID]
user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, wintypes.LPVOID]
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

MOD_NAMES = {"CTRL": MOD_CONTROL, "ALT": MOD_ALT, "SHIFT": MOD_SHIFT, "WIN": MOD_WIN}


def parse_hotkey(text, vk_table):
    """'CTRL+ALT+X' -> (modifiers, vk) or None. Needs at least one modifier and one key."""
    if not text:
        return None
    mods, vk = 0, None
    for part in str(text).upper().split("+"):
        part = part.strip()
        if part in MOD_NAMES:
            mods |= MOD_NAMES[part]
        elif part in vk_table:
            vk = vk_table[part]
        else:
            return None
    return (mods, vk) if mods and vk else None


class Tray(threading.Thread):
    """callbacks: open(), tester(), toggle(), enabled() -> bool, startup() -> bool,
    set_startup(bool), quit(), hotkey() -> str, vk_table: dict."""

    def __init__(self, icon_path, cb, title="XCon"):
        super().__init__(daemon=True)
        self.icon_path, self.cb, self.title = icon_path, cb, title
        self.hwnd = None
        self.hotkey_ok = None
        self.hotkey_done = threading.Event()
        self._last_tip = None
        self._ready = threading.Event()

    # -- public, thread-safe ---------------------------------------------------
    def rehotkey(self):
        """Re-register the global hotkey after a settings change. Returns True if registered."""
        if not self.hwnd:
            return None
        self.hotkey_done.clear()
        user32.PostMessageW(self.hwnd, WM_REHOTKEY, 0, 0)
        self.hotkey_done.wait(1.0)
        return self.hotkey_ok

    def notify(self, title, text):
        """A Windows notification from the tray icon. Clicking it calls cb["notice"]."""
        if not self.hwnd:
            return
        nid = self._nid(NIF_INFO)
        nid.szInfoTitle, nid.szInfo = title[:63], text[:255]
        nid.dwInfoFlags = NIIF_USER | NIIF_LARGE_ICON
        nid.hBalloonIcon = self.hicon_large or self.hicon
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def refresh(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_REFRESH, 0, 0)

    def stop(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def wait_ready(self, timeout=2.0):
        return self._ready.wait(timeout)

    # -- internals -------------------------------------------------------------
    def _nid(self, flags):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd, nid.uID, nid.uFlags = self.hwnd, 1, flags
        return nid

    def _tip_text(self):
        on = self.cb["enabled"]()
        hk = self.cb["hotkey"]() or ""
        t = f"{self.title} · PC control {'on' if on else 'off'}"
        if hk and self.hotkey_ok:
            t += f"\n{hk.replace('+', ' + ').title()} to switch"
        return t[:127]

    def _add_icon(self):
        nid = self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP)
        nid.uCallbackMessage, nid.hIcon = WM_TRAY, self.hicon
        nid.szTip = self._tip_text()
        self._last_tip = nid.szTip
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        nid.uVersion = 4
        shell32.Shell_NotifyIconW(NIM_SETVERSION, ctypes.byref(nid))

    def _update_tip(self):
        tip = self._tip_text()
        if tip != self._last_tip:
            nid = self._nid(NIF_TIP | NIF_SHOWTIP)
            nid.szTip = tip
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
            self._last_tip = tip

    def _register_hotkey(self):
        user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
        parsed = parse_hotkey(self.cb["hotkey"](), self.cb["vk_table"])
        if parsed is None:
            self.hotkey_ok = None  # no hotkey configured
        else:
            self.hotkey_ok = bool(user32.RegisterHotKey(self.hwnd, HOTKEY_ID, parsed[0] | MOD_NOREPEAT, parsed[1]))
        self._last_tip = None
        self._update_tip()
        self.hotkey_done.set()

    def _menu(self):
        m = user32.CreatePopupMenu()
        on = self.cb["enabled"]()
        hk = self.cb["hotkey"]() if self.hotkey_ok else ""
        newer = self.cb["update"]() if self.cb.get("update") else None
        if newer:
            user32.AppendMenuW(m, MF_STRING, ID_UPDATE, f"Update to {self.title} {newer}…")
            user32.AppendMenuW(m, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(m, MF_STRING, ID_OPEN, f"Open {self.title}")
        user32.AppendMenuW(m, MF_STRING, ID_TESTER, "Controller tester")
        user32.AppendMenuW(m, MF_SEPARATOR, 0, None)
        label = "PC control" + (f"\t{hk.replace('+', '+').title()}" if hk else "")
        user32.AppendMenuW(m, MF_STRING | (MF_CHECKED if on else 0), ID_TOGGLE, label)
        user32.AppendMenuW(m, MF_STRING | (MF_CHECKED if self.cb["startup"]() else 0), ID_STARTUP, "Start with Windows")
        user32.AppendMenuW(m, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(m, MF_STRING, ID_QUIT, f"Quit {self.title}")
        user32.SetMenuDefaultItem(m, ID_OPEN, 0)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(m, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(m)
        self._command(cmd)

    def _command(self, cmd):
        try:
            if cmd in (ID_OPEN, ID_UPDATE):
                self.cb["open"]()
            elif cmd == ID_TESTER:
                self.cb["tester"]()
            elif cmd == ID_TOGGLE:
                self.cb["toggle"]()
            elif cmd == ID_STARTUP:
                self.cb["set_startup"](not self.cb["startup"]())
            elif cmd == ID_QUIT:
                self.cb["quit"]()
        except Exception as e:  # a menu action must never kill the tray
            print("tray action failed:", e)
        self._update_tip()

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._command(ID_OPEN)
            elif event == NIN_BALLOONUSERCLICK and self.cb.get("notice"):
                try:
                    self.cb["notice"]()
                except Exception as e:
                    print("tray notice action failed:", e)
            elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._menu()
            return 0
        if msg == WM_HOTKEY and wparam == HOTKEY_ID:
            self._command(ID_TOGGLE)
            return 0
        if msg == WM_TIMER:
            self._update_tip()
            return 0
        if msg == WM_REHOTKEY:
            self._register_hotkey()
            return 0
        if msg == WM_REFRESH:
            self._update_tip()
            return 0
        if msg == self._taskbar_created:  # Explorer restarted: put the icon back
            self._add_icon()
            return 0
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.UnregisterHotKey(hwnd, HOTKEY_ID)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid(0)))
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self):
        hinst = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._wndproc)  # keep a reference
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc, wc.hInstance, wc.lpszClassName = self._proc, hinst, "XConTrayWindow"
        user32.RegisterClassExW(ctypes.byref(wc))
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self.hwnd = user32.CreateWindowExW(0, "XConTrayWindow", self.title, 0, 0, 0, 0, 0, None, None, hinst, None)
        cx, cy = user32.GetSystemMetrics(SM_CXSMICON), user32.GetSystemMetrics(SM_CYSMICON)
        self.hicon = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
        big = user32.GetSystemMetrics(11)   # SM_CXICON: the notification's own picture
        self.hicon_large = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, big, big, LR_LOADFROMFILE)
        self._register_hotkey()
        self._add_icon()
        user32.SetTimer(self.hwnd, 1, 1000, None)
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self.hwnd = None
