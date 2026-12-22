"""Give the XCon control-panel window (an Edge/Chrome --app window) XCon's own taskbar identity.

Browser app windows take their taskbar icon from the page's small favicon and stretch it,
which looks blurry. This watcher finds XCon's window, sets the sharp multi-size .ico on it
(WM_SETICON) and gives it XCon's own AppUserModel ID and relaunch icon, so the taskbar groups
it as XCon and draws the real icon. Standard library only.
"""
import ctypes
import threading
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32")

WM_SETICON, WM_GETICON, ICON_SMALL, ICON_BIG = 0x0080, 0x007F, 0, 1
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SM_CXICON, SM_CXSMICON = 11, 49
VT_LPWSTR = 31

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.GetDpiForWindow.argtypes = [wintypes.HWND]
user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
for _f in ("IsWindow", "IsIconic", "IsZoomed", "SetForegroundWindow"):
    getattr(user32, _f).argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
try:
    user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
except AttributeError:
    pass


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8)]

    def __init__(self, s):
        import uuid
        u = uuid.UUID(s)
        super().__init__(u.fields[0], u.fields[1], u.fields[2],
                         (ctypes.c_ubyte * 8)(*u.bytes[8:]))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


IID_IPropertyStore = GUID("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
_AUMID_FMT = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"
PKEY_RelaunchCommand = PROPERTYKEY(GUID(_AUMID_FMT), 2)
PKEY_RelaunchIconResource = PROPERTYKEY(GUID(_AUMID_FMT), 3)
PKEY_RelaunchDisplayNameResource = PROPERTYKEY(GUID(_AUMID_FMT), 4)
PKEY_AppUserModel_ID = PROPERTYKEY(GUID(_AUMID_FMT), 5)

shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]


def _set_props(hwnd, values):
    """values: list of (PROPERTYKEY, str). Sets them on the window's property store."""
    store = ctypes.c_void_p()
    if shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(IID_IPropertyStore), ctypes.byref(store)) != 0:
        return False
    vtbl = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    SetValue = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                                  ctypes.POINTER(PROPVARIANT))(vtbl[6])
    Commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
    Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    try:
        for key, text in values:
            pv = PROPVARIANT()
            pv.vt, pv.pwszVal = VT_LPWSTR, text
            SetValue(store, ctypes.byref(key), ctypes.byref(pv))
        Commit(store)
    finally:
        Release(store)
    return True


def _metric(index, dpi):
    try:
        return user32.GetSystemMetricsForDpi(index, dpi)
    except AttributeError:
        return user32.GetSystemMetrics(index)


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT),
                ("rcNormalPosition", wintypes.RECT)]


def window_geometry(hwnd):
    """The window's normal (restored) size and position in scaled units, as Edge's
    --window-size/--window-position take them, plus whether it is maximised."""
    wp = WINDOWPLACEMENT(length=ctypes.sizeof(WINDOWPLACEMENT))
    if not user32.GetWindowPlacement(hwnd, ctypes.byref(wp)) or wp.showCmd == 2:   # minimised
        return None
    k = (user32.GetDpiForWindow(hwnd) or 96) / 96.0
    r = wp.rcNormalPosition
    return {"x": round(r.left / k), "y": round(r.top / k), "w": round((r.right - r.left) / k),
            "h": round((r.bottom - r.top) / k), "max": wp.showCmd == 3}


def place_window(hwnd, geo):
    """Put a window at {x, y, w, h, max} (scaled units), restored size kept for un-maximising."""
    wp = WINDOWPLACEMENT(length=ctypes.sizeof(WINDOWPLACEMENT))
    if not user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
        return False
    k = (user32.GetDpiForWindow(hwnd) or 96) / 96.0
    wp.rcNormalPosition = wintypes.RECT(round(geo["x"] * k), round(geo["y"] * k),
                                        round((geo["x"] + geo["w"]) * k), round((geo["y"] + geo["h"]) * k))
    wp.showCmd = 3 if geo.get("max") else 1          # SW_SHOWMAXIMIZED / SW_SHOWNORMAL
    wp.flags = 0
    return bool(user32.SetWindowPlacement(hwnd, ctypes.byref(wp)))


def find_windows(title):
    """XCon's open windows (browser app windows with exactly this title), front one first."""
    found = []
    buf, cls = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(64)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == title:
                user32.GetClassNameW(hwnd, cls, 64)
                if cls.value.startswith("Chrome_WidgetWin"):
                    found.append(hwnd)
        return True
    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found


def bring_to_front(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)      # SW_RESTORE
    user32.SetForegroundWindow(hwnd)


class WindowIcon(threading.Thread):
    """Keeps XCon's icon and taskbar identity on any open XCon window."""

    def __init__(self, ico_path, title, app_id, relaunch_cmd, display_name="XCon", on_geometry=None,
                 initial_geometry=None):
        super().__init__(daemon=True)
        self.initial_geometry = initial_geometry   # where a newly opened window should go
        self._placed = {}     # hwnd -> when it was first seen
        self._sized = set()
        self._hurry = 0.0

        self.on_geometry = on_geometry   # called with {x, y, w, h, max} (scaled units) when it changes
        self._last_geo = None
        self.ico, self.title, self.app_id = ico_path, title, app_id
        self.relaunch_cmd, self.display_name = relaunch_cmd, display_name
        self._icons = {}      # (dpi) -> (big, small)
        self._done = {}       # hwnd -> big icon handle we set
        self.running = True

    def expect(self):
        """A window is about to open: look for it often, so it gets its size straight away."""
        self._hurry = time.monotonic() + 8

    def _icons_for(self, dpi):
        if dpi not in self._icons:
            big, small = _metric(SM_CXICON, dpi), _metric(SM_CXSMICON, dpi)
            self._icons[dpi] = (user32.LoadImageW(None, self.ico, IMAGE_ICON, big, big, LR_LOADFROMFILE),
                                user32.LoadImageW(None, self.ico, IMAGE_ICON, small, small, LR_LOADFROMFILE))
        return self._icons[dpi]

    def _windows(self):
        return find_windows(self.title)

    def apply(self, hwnd):
        dpi = user32.GetDpiForWindow(hwnd) or 96
        big, small = self._icons_for(dpi)
        if not big:
            return False
        if hwnd not in self._done:
            _set_props(hwnd, [(PKEY_AppUserModel_ID, self.app_id),
                              (PKEY_RelaunchCommand, self.relaunch_cmd),
                              (PKEY_RelaunchIconResource, self.ico + ",0"),
                              (PKEY_RelaunchDisplayNameResource, self.display_name)])
        # The browser may put its favicon back when the page reloads, so re-check every pass.
        if user32.SendMessageW(hwnd, WM_GETICON, ICON_BIG, 0) != big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, big)
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small)
        self._done[hwnd] = big
        return True

    def run(self):
        while self.running:
            try:
                live = self._windows()
                for h in live:
                    first = self._placed.setdefault(h, time.monotonic())
                    # The browser can maximise it a moment after it appears, so check for a second.
                    if self.initial_geometry and (h not in self._sized or (
                            time.monotonic() - first < 1.0 and user32.IsZoomed(h))):
                        self._sized.add(h)
                        # The browser may bring back a size of its own; use XCon's.
                        geo = self.initial_geometry()
                        if geo:
                            place_window(h, geo)
                    self.apply(h)
                for h in list(self._done):
                    if h not in live:
                        del self._done[h]
                for h in list(self._placed):
                    if not user32.IsWindow(h):      # really closed, not just renamed or hidden
                        del self._placed[h]
                        self._sized.discard(h)
                if live and self.on_geometry:
                    geo = window_geometry(live[0])
                    if geo and geo != self._last_geo:
                        self._last_geo = geo
                        self.on_geometry(geo)
            except Exception:
                pass
            time.sleep(0.05 if time.monotonic() < self._hurry else 0.4 if not self._done else 1.0)
