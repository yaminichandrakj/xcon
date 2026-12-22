"""Keeps Windows' own shell from reacting to the controller, using the HidHide driver.

Windows 11's taskbar, desktop, Start and Settings read controllers themselves, which clashes with
XCon's mouse control. HidHide (https://github.com/nefarius/HidHide, installed by the user) can
refuse a program when it opens a device. XCon uses its "inverse" mode: only the Windows programs
listed here are refused, so games and every other app see the controller exactly as before.

The driver checks when a program *opens* the controller, so a change takes effect the next time the
controller connects. Its settings survive restarts, which is what makes it work from sign-in on.
"""
import ctypes
import glob
import os
import time
from ctypes import wintypes

DEVICE = "\\\\.\\HidHide"


def _ctl(fn):   # CTL_CODE(32769, fn, METHOD_BUFFERED, FILE_READ_DATA)
    return (32769 << 16) | (1 << 14) | (fn << 2)


GET_APPS, SET_APPS, GET_DEVICES, SET_DEVICES = _ctl(2048), _ctl(2049), _ctl(2050), _ctl(2051)
GET_ACTIVE, SET_ACTIVE, GET_INVERSE, SET_INVERSE = _ctl(2052), _ctl(2053), _ctl(2054), _ctl(2055)

# HidHide's own tools put themselves on its list; that doesn't mean somebody set it up.
OWN_TOOLS = ("hidhideclient.exe", "hidhidecli.exe")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                     ctypes.c_void_p]
kernel32.QueryDosDeviceW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]


class NotInstalled(Exception):
    pass


class Conflict(Exception):
    """HidHide is already set up for something else; XCon leaves it alone."""


class Driver:
    """The HidHide control device. Only one program can have it open, so open it briefly."""

    def __enter__(self):
        for attempt in range(8):
            self.h = kernel32.CreateFileW(DEVICE, 0x80000000, 7, None, 3, 0x80, None)
            if self.h != wintypes.HANDLE(-1).value:
                return self
            err = ctypes.get_last_error()
            if err in (2, 3):
                raise NotInstalled()
            time.sleep(0.1)          # HidHide's own window may be using it
        raise OSError(f"HidHide is busy (error {err})")

    def __exit__(self, *exc):
        kernel32.CloseHandle(self.h)

    def _call(self, code, data=None, room=0):
        out = ctypes.create_string_buffer(room) if room else None
        got = wintypes.DWORD()
        if not kernel32.DeviceIoControl(self.h, code, data, len(data) if data else 0,
                                        out, room, ctypes.byref(got), None):
            raise OSError(f"HidHide refused a request (error {ctypes.get_last_error()})")
        return (out.raw[:got.value] if room else b""), got.value

    def get_list(self, code):
        size = self._call(code)[1]
        raw = self._call(code, room=size)[0] if size else b""
        return [x for x in raw.decode("utf-16-le").split("\0") if x]

    def set_list(self, code, items):
        self._call(code, ("".join(i + "\0" for i in items) + ("\0" if items else "\0\0")).encode("utf-16-le"))

    def get_flag(self, code):
        return self._call(code, room=1)[0] != b"\0"

    def set_flag(self, code, on):
        self._call(code, b"\1" if on else b"\0")


def nt_path(path):
    """C:\\Windows\\x.exe -> \\Device\\HarddiskVolume3\\Windows\\x.exe, the form the driver compares."""
    drive, rest = os.path.splitdrive(os.path.realpath(path))
    buf = ctypes.create_unicode_buffer(512)
    if not kernel32.QueryDosDeviceW(drive, buf, 512):
        return None
    return buf.value + rest


def shell_programs():
    """The parts of Windows that navigate with a controller. Never games or other apps."""
    win = os.environ.get("SystemRoot", r"C:\Windows")
    paths = [os.path.join(win, "explorer.exe"), os.path.join(win, "System32", "ShellHost.exe"),
             os.path.join(win, "ImmersiveControlPanel", "SystemSettings.exe")]
    for name in ("StartMenuExperienceHost", "SearchHost", "ShellExperienceHost", "TextInputHost"):
        paths += glob.glob(os.path.join(win, "SystemApps", "*", name + ".exe"))
    return [p for p in map(nt_path, (p for p in paths if os.path.isfile(p))) if p]


def _merge(have, add):
    low = {x.lower() for x in have}
    return have + [x for x in add if x.lower() not in low]


def _without(have, drop):
    low = {x.lower() for x in drop}
    return [x for x in have if x.lower() not in low]


def _is_tool(path):
    return path.lower().rsplit("\\", 1)[-1] in OWN_TOOLS


def installed(driver=Driver):
    try:
        with driver():
            return True
    except NotInstalled:
        return False
    except OSError:
        return True


def apply(device_ids, state, programs=None, driver=Driver):
    """Refuse the Windows shell access to these devices. `state` is what XCon added earlier
    ({"apps", "devices", "tookOver"}); returns it updated. Raises Conflict / NotInstalled / OSError."""
    programs = shell_programs() if programs is None else programs
    state = {"apps": list(state.get("apps", [])), "devices": list(state.get("devices", [])),
             "tookOver": bool(state.get("tookOver"))}
    with driver() as d:
        apps, devs = d.get_list(GET_APPS), d.get_list(GET_DEVICES)
        inverse, active = d.get_flag(GET_INVERSE), d.get_flag(GET_ACTIVE)
        if not inverse:
            # Normal mode hides devices from everything except the listed programs. If someone
            # uses that, switching modes would break their setup.
            if _without([a for a in apps if not _is_tool(a)], state["apps"]) or _without(devs, state["devices"]):
                raise Conflict()
            d.set_flag(SET_ACTIVE, False)
            active = False
            apps = [a for a in apps if not _is_tool(a)]   # listed would now mean refused
            state["tookOver"] = True
        elif not active and _without(devs, state["devices"]):
            raise Conflict()      # set up by someone, and switched off on purpose
        new_apps, new_devs = _merge(apps, programs), _merge(devs, device_ids)
        state["apps"] = _merge(state["apps"], _without(new_apps, apps))
        state["devices"] = _merge(state["devices"], _without(new_devs, devs))
        if not inverse or new_apps != apps:
            d.set_list(SET_APPS, new_apps)
        if not inverse:
            d.set_flag(SET_INVERSE, True)
        if new_devs != devs:
            d.set_list(SET_DEVICES, new_devs)
        if not active:
            d.set_flag(SET_ACTIVE, True)
    return state


def remove(state, driver=Driver):
    """Take out exactly what XCon put in."""
    with driver() as d:
        apps = _without(d.get_list(GET_APPS), state.get("apps", []))
        devs = _without(d.get_list(GET_DEVICES), state.get("devices", []))
        if state.get("tookOver") and not devs and not apps:
            d.set_flag(SET_ACTIVE, False)
            d.set_flag(SET_INVERSE, False)
        d.set_list(SET_DEVICES, devs)
        d.set_list(SET_APPS, apps)
