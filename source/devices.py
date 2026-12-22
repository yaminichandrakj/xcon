"""
Offline game-controller identification for Windows (standard library + ctypes).

Walks the Windows device tree (cfgmgr32) for HID game controllers and XInput
(XUSB) devices, and collects what each one reports about itself: USB/Bluetooth
vendor and product IDs, the product string the device's firmware reports, the
driver's name for it, manufacturer, connection type, and whether it speaks
XInput. Then matches the IDs against a built-in table of known controllers.
"""

import ctypes
import re
import uuid
from ctypes import wintypes

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None

cfg = ctypes.WinDLL("cfgmgr32")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    hid = ctypes.WinDLL("hid")
except OSError:  # pragma: no cover
    hid = None

CR_SUCCESS, CR_BUFFER_SMALL = 0, 0x1A


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, s):
        return cls.from_buffer_copy(uuid.UUID(s).bytes_le)


class DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", ctypes.c_ulong)]


def _key(g, pid):
    return DEVPROPKEY(GUID.parse(g), pid)


_DEV = "a45c254e-df1c-4efd-8020-67d146a850e0"
KEY_DEVICE_DESC = _key(_DEV, 2)
KEY_HARDWARE_IDS = _key(_DEV, 3)
KEY_COMPATIBLE_IDS = _key(_DEV, 4)
KEY_SERVICE = _key(_DEV, 6)
KEY_MANUFACTURER = _key(_DEV, 13)
KEY_FRIENDLY_NAME = _key(_DEV, 14)
KEY_BUS_REPORTED_DESC = _key("540b947e-8b40-45bc-a8a2-6a0b894cbda2", 4)
KEY_CONTAINER_ID = _key("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c", 2)
KEY_INSTANCE_ID = _key("78c34fc8-104a-4aca-9ea4-524d52996e57", 256)

GUID_HID = GUID.parse("4D1E55B2-F16F-11CF-88CB-001111000030")
GUID_XUSB = GUID.parse("EC87F1E3-C13B-4100-B5F7-8B84D54260CB")

cfg.CM_Get_Device_Interface_List_SizeW.argtypes = [ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(GUID), wintypes.LPCWSTR, ctypes.c_ulong]
cfg.CM_Get_Device_Interface_ListW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
cfg.CM_Get_Device_Interface_PropertyW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(DEVPROPKEY), ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.c_ulong]
cfg.CM_Locate_DevNodeW.argtypes = [ctypes.POINTER(ctypes.c_ulong), wintypes.LPCWSTR, ctypes.c_ulong]
cfg.CM_Get_DevNode_PropertyW.argtypes = [ctypes.c_ulong, ctypes.POINTER(DEVPROPKEY), ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.c_ulong]
cfg.CM_Get_Parent.argtypes = [ctypes.POINTER(ctypes.c_ulong), ctypes.c_ulong, ctypes.c_ulong]
cfg.CM_Get_Device_ID_List_SizeW.argtypes = [ctypes.POINTER(ctypes.c_ulong), wintypes.LPCWSTR, ctypes.c_ulong]
cfg.CM_Get_Device_ID_ListW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
cfg.CM_Get_Device_IDW.argtypes = [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong]

# Known controllers by (vendor, product). The first IDs are widely reused by
# third-party pads that emulate an Xbox 360 controller.
KNOWN = {
    (0x045E, 0x028E): ("Microsoft", "Xbox 360 Controller", "xbox360"),
    (0x045E, 0x028F): ("Microsoft", "Xbox 360 Wireless Controller (play & charge)", "xbox360"),
    (0x045E, 0x0719): ("Microsoft", "Xbox 360 Wireless Receiver", "xbox360"),
    (0x045E, 0x02D1): ("Microsoft", "Xbox One Controller", "xboxone"),
    (0x045E, 0x02DD): ("Microsoft", "Xbox One Controller (2015)", "xboxone"),
    (0x045E, 0x02EA): ("Microsoft", "Xbox One S Controller", "xboxone"),
    (0x045E, 0x02E0): ("Microsoft", "Xbox One S Controller (Bluetooth)", "xboxone"),
    (0x045E, 0x02FD): ("Microsoft", "Xbox One S Controller (Bluetooth)", "xboxone"),
    (0x045E, 0x02E3): ("Microsoft", "Xbox Elite Controller", "xboxone"),
    (0x045E, 0x0B00): ("Microsoft", "Xbox Elite Series 2 Controller", "xboxone"),
    (0x045E, 0x0B05): ("Microsoft", "Xbox Elite Series 2 Controller (Bluetooth)", "xboxone"),
    (0x045E, 0x0B12): ("Microsoft", "Xbox Series X|S Controller", "xboxseries"),
    (0x045E, 0x0B13): ("Microsoft", "Xbox Series X|S Controller (Bluetooth)", "xboxseries"),
    (0x045E, 0x02E6): ("Microsoft", "Xbox Wireless Adapter for Windows", "xboxone"),
    (0x045E, 0x02FE): ("Microsoft", "Xbox Wireless Adapter for Windows", "xboxone"),
    (0x054C, 0x0268): ("Sony", "DualShock 3", "ps3"),
    (0x054C, 0x05C4): ("Sony", "DualShock 4 (1st gen)", "ps4"),
    (0x054C, 0x09CC): ("Sony", "DualShock 4 (2nd gen)", "ps4"),
    (0x054C, 0x0BA0): ("Sony", "DualShock 4 USB Wireless Adapter", "ps4"),
    (0x054C, 0x0CE6): ("Sony", "DualSense", "ps5"),
    (0x054C, 0x0DF2): ("Sony", "DualSense Edge", "ps5"),
    (0x057E, 0x2009): ("Nintendo", "Switch Pro Controller", "switch"),
    (0x057E, 0x2006): ("Nintendo", "Joy-Con (L)", "switch"),
    (0x057E, 0x2007): ("Nintendo", "Joy-Con (R)", "switch"),
    (0x046D, 0xC21D): ("Logitech", "Gamepad F310", "xbox360"),
    (0x046D, 0xC21E): ("Logitech", "Gamepad F510", "xbox360"),
    (0x046D, 0xC21F): ("Logitech", "Wireless Gamepad F710", "xbox360"),
    (0x28DE, 0x1142): ("Valve", "Steam Controller (wireless)", "steam"),
    (0x28DE, 0x1102): ("Valve", "Steam Controller (wired)", "steam"),
    (0x28DE, 0x1205): ("Valve", "Steam Deck controls", "steam"),
    (0x28DE, 0x11FF): ("Valve", "Steam Virtual Gamepad", "xbox360"),
}
VENDORS = {
    0x045E: "Microsoft", 0x054C: "Sony", 0x057E: "Nintendo", 0x046D: "Logitech",
    0x28DE: "Valve", 0x0E6F: "PDP", 0x0F0D: "HORI", 0x24C6: "PowerA / ThrustMaster",
    0x20D6: "PowerA", 0x1532: "Razer", 0x2DC8: "8BitDo", 0x0738: "Mad Catz",
    0x044F: "ThrustMaster", 0x146B: "Nacon / BigBen", 0x3537: "GameSir",
    0x2563: "ShanWan", 0x0079: "DragonRise", 0x11C0: "Betop", 0x2F24: "Flydigi",
    0x04B4: "Cypress (generic)", 0x0810: "Personal Communication Systems (generic)",
}
# Device strings that say nothing about the actual model.
GENERIC_NAMES = {
    "controller", "xbox 360 controller", "xbox 360 controller for windows",
    "controller (xbox 360 for windows)", "xbox controller", "usb device", "usb input device",
    "hid-compliant game controller", "xinput compatible hid device", "gamepad", "usb gamepad",
    "game controller", "bluetooth hid device", "bluetooth xinput compatible input device",
    "xbox gaming device", "hid-compliant device", "usb composite device", "wireless controller",
    "controller (xbox one for windows)", "xbox wireless controller", "",
}


def _devnode_prop(devinst, key):
    ptype, size = ctypes.c_ulong(), ctypes.c_ulong(0)
    r = cfg.CM_Get_DevNode_PropertyW(devinst, ctypes.byref(key), ctypes.byref(ptype), None, ctypes.byref(size), 0)
    if r not in (CR_SUCCESS, CR_BUFFER_SMALL) or size.value == 0:
        return None
    buf = (ctypes.c_ubyte * size.value)()
    if cfg.CM_Get_DevNode_PropertyW(devinst, ctypes.byref(key), ctypes.byref(ptype), buf, ctypes.byref(size), 0) != CR_SUCCESS:
        return None
    return _decode(ptype.value, bytes(buf))


def _decode(ptype, raw):
    if ptype == 0x12:  # string
        return raw.decode("utf-16-le", "ignore").rstrip("\x00")
    if ptype == 0x2012:  # string list
        return [s for s in raw.decode("utf-16-le", "ignore").split("\x00") if s]
    if ptype == 0x0D:  # GUID
        return str(uuid.UUID(bytes_le=raw[:16]))
    return None


def _iface_list(guid):
    size = ctypes.c_ulong()
    if cfg.CM_Get_Device_Interface_List_SizeW(ctypes.byref(size), ctypes.byref(guid), None, 0) != CR_SUCCESS or size.value <= 1:
        return []
    buf = ctypes.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_Interface_ListW(ctypes.byref(guid), None, buf, size.value, 0) != CR_SUCCESS:
        return []
    return [s for s in ctypes.wstring_at(buf, size.value).split("\x00") if s]


def _iface_instance(path):
    ptype, size = ctypes.c_ulong(), ctypes.c_ulong(0)
    cfg.CM_Get_Device_Interface_PropertyW(path, ctypes.byref(KEY_INSTANCE_ID), ctypes.byref(ptype), None, ctypes.byref(size), 0)
    if not size.value:
        return None
    buf = (ctypes.c_ubyte * size.value)()
    if cfg.CM_Get_Device_Interface_PropertyW(path, ctypes.byref(KEY_INSTANCE_ID), ctypes.byref(ptype), buf, ctypes.byref(size), 0) != CR_SUCCESS:
        return None
    return _decode(ptype.value, bytes(buf))


def _device_id(devinst):
    buf = ctypes.create_unicode_buffer(512)
    if cfg.CM_Get_Device_IDW(devinst, buf, 512, 0) != CR_SUCCESS:
        return ""
    return buf.value


def _locate(instance_id):
    dn = ctypes.c_ulong()
    if cfg.CM_Locate_DevNodeW(ctypes.byref(dn), instance_id, 0) != CR_SUCCESS:
        return None
    return dn.value


def _parent(devinst):
    p = ctypes.c_ulong()
    if cfg.CM_Get_Parent(ctypes.byref(p), devinst, 0) != CR_SUCCESS:
        return None
    return p.value


def _hid_strings(path):
    if hid is None:
        return None, None
    CreateFileW = k32.CreateFileW
    CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    CreateFileW.restype = wintypes.HANDLE
    h = CreateFileW(path, 0, 3, None, 3, 0, None)  # no access needed for string queries
    if not h or h == wintypes.HANDLE(-1).value:
        return None, None
    out = []
    try:
        for fn in (hid.HidD_GetProductString, hid.HidD_GetManufacturerString):
            buf = ctypes.create_unicode_buffer(256)
            ok = fn(h, buf, ctypes.sizeof(buf))
            out.append(buf.value.strip() if ok else None)
    finally:
        k32.CloseHandle(h)
    return out[0], out[1]


_ID_RE = [
    re.compile(r"VID_([0-9A-F]{4}).*?PID_([0-9A-F]{4})", re.I),
    re.compile(r"VID&0\w([0-9A-F]{4})_PID&([0-9A-F]{4})", re.I),  # Bluetooth HID
]


def _ids(text):
    for rx in _ID_RE:
        m = rx.search(text or "")
        if m:
            return int(m.group(1), 16), int(m.group(2), 16)
    return None


def _oem_name(vid, pid):
    if winreg is None:
        return None
    path = (r"System\CurrentControlSet\Control\MediaProperties\PrivateProperties\Joystick\OEM"
            rf"\VID_{vid:04X}&PID_{pid:04X}")
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, path) as k:
                return winreg.QueryValueEx(k, "OEMName")[0]
        except OSError:
            continue
    return None


def _is_gamepad(compat_ids):
    ids = " ".join(compat_ids or []).upper()
    return "HID_DEVICE_UP:0001_U:0005" in ids or "HID_DEVICE_UP:0001_U:0004" in ids


def _collect(path, iface_kind):
    inst = _iface_instance(path)
    if not inst:
        return None
    dn = _locate(inst)
    if dn is None:
        return None
    if iface_kind == "hid" and "IG_" not in path.upper():
        if not _is_gamepad(_devnode_prop(dn, KEY_COMPATIBLE_IDS)):
            return None
    info = {"xinput": iface_kind == "xusb" or "IG_" in path.upper(), "chain": [], "names": {}}
    node, depth = dn, 0
    while node is not None and depth < 6:
        did = _device_id(node)
        if not did or did.upper().startswith(("ROOT\\", "HTREE\\", "ACPI\\", "PCI\\")):
            break
        info["chain"].append(did)
        for label, key in (("bus", KEY_BUS_REPORTED_DESC), ("friendly", KEY_FRIENDLY_NAME),
                           ("desc", KEY_DEVICE_DESC), ("mfr", KEY_MANUFACTURER)):
            v = _devnode_prop(node, key)
            if isinstance(v, str) and v and label not in info["names"]:
                info["names"][label] = v
        if "container" not in info:
            c = _devnode_prop(node, KEY_CONTAINER_ID)
            if c:
                info["container"] = c
        if "service" not in info:
            s = _devnode_prop(node, KEY_SERVICE)
            if s:
                info["service"] = s
        up_id = did.upper()
        if up_id.startswith("USB\\") and "&MI_" not in up_id:
            info["usbNode"] = node
            break
        if up_id.startswith(("BTHENUM\\", "BTHLEDEVICE\\", "BTHLE\\")):
            break
        node, depth = _parent(node), depth + 1
    if "usbNode" in info and "usb" not in info:
        node = info.pop("usbNode")
        info["usb"] = usb_descriptor(node)
        try:
            info["receiver"] = via_receiver(node)
        except OSError:
            info["receiver"] = None
    if iface_kind == "hid":
        prod, mfr = _hid_strings(path)
        if prod:
            info["names"]["hid"] = prod
        if mfr:
            info["names"].setdefault("hidMfr", mfr)
    joined = " ".join(info["chain"]) + " " + path
    info["ids"] = _ids(joined)
    up = joined.upper()
    if "BTHENUM" in up or "BTHLE" in up or "{00001124" in up or "{00001812" in up:
        info["bus"] = "bluetooth"
    elif "USB\\" in up or "USB#" in up:
        info["bus"] = "usb"
    else:
        info["bus"] = "other"
    return info


# ---- raw USB descriptors, read from the parent hub (like USBView) ----

GUID_USB_HUB = GUID.parse("F18A0E88-C30C-11D0-8815-00A0C906BED8")
KEY_ADDRESS = _key(_DEV, 30)
KEY_LAST_ARRIVAL = _key("83da6326-97a6-4088-9453-a1923f573b29", 102)
KEY_LAST_REMOVAL = _key("83da6326-97a6-4088-9453-a1923f573b29", 103)
KEY_LOCATION_INFO = _key(_DEV, 15)
KEY_PARENT = _key("4340a6c5-93fa-4706-972c-7b648008a5a7", 8)
IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX = 0x220448
USB_SPEEDS = {0: "low", 1: "full", 2: "high", 3: "super"}
IOCTL_USB_GET_DESCRIPTOR_FROM_NODE_CONNECTION = 0x220410


def _devnode_u32(devinst, key):
    ptype, size = ctypes.c_ulong(), ctypes.c_ulong(4)
    buf = ctypes.c_ulong()
    if cfg.CM_Get_DevNode_PropertyW(devinst, ctypes.byref(key), ctypes.byref(ptype), ctypes.byref(buf), ctypes.byref(size), 0) != CR_SUCCESS:
        return None
    return buf.value


def _hub_request(hub, port, value, index, length):
    n = 12 + length
    buf = (ctypes.c_ubyte * n)()
    ctypes.memmove(buf, bytes([port & 0xFF, (port >> 8) & 0xFF, 0, 0, 0x80, 6,
                               value & 0xFF, value >> 8, index & 0xFF, index >> 8,
                               length & 0xFF, length >> 8]), 12)
    got = wintypes.DWORD()
    ok = k32.DeviceIoControl(hub, IOCTL_USB_GET_DESCRIPTOR_FROM_NODE_CONNECTION, buf, n, buf, n,
                             ctypes.byref(got), None)
    if not ok or got.value <= 12:
        return None
    return bytes(buf[12:got.value])


def usb_descriptor(devinst):
    """Device descriptor + manufacturer/product/serial strings of a USB device."""
    port = _devnode_u32(devinst, KEY_ADDRESS)
    parent = _parent(devinst)
    if not port or parent is None:
        return None
    hubs = _iface_list_for(GUID_USB_HUB, _device_id(parent))
    if not hubs:
        return None
    CreateFileW = k32.CreateFileW
    CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    CreateFileW.restype = wintypes.HANDLE
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    h = CreateFileW(hubs[0], 0x40000000, 2, None, 3, 0, None)
    if not h or h == wintypes.HANDLE(-1).value:
        return None
    try:
        d = _hub_request(h, port, 0x0100, 0, 18)
        if not d or len(d) < 18:
            return None
        out = {"usbVersion": f"{d[3]}.{d[2] >> 4}", "deviceClass": d[4],
               "bcdDevice": f"{d[13]:x}.{d[12]:02x}", "maxPacket0": d[7]}
        out.update(_pipe_interval(h, port))
        langs = _hub_request(h, port, 0x0300, 0, 255)
        lang = int.from_bytes(langs[2:4], "little") if langs and len(langs) >= 4 else 0x0409
        for label, idx in (("manufacturer", d[14]), ("product", d[15]), ("serial", d[16])):
            if idx:
                sd = _hub_request(h, port, 0x0300 | idx, lang, 255)
                if sd and len(sd) > 2:
                    text = sd[2:sd[0]].decode("utf-16-le", "ignore").strip("\x00 ")
                    if text:
                        out[label] = text
        return out
    finally:
        k32.CloseHandle(h)


def _pipe_interval(hub, port):
    """Speed and polling interval of the device's interrupt-IN pipe, as Windows opened it.
    This is how often the host asks the controller for input: its real upper limit."""
    n = 35 + 11 * 32
    buf = (ctypes.c_ubyte * n)()
    ctypes.memmove(buf, int(port).to_bytes(4, "little"), 4)
    got = wintypes.DWORD()
    if not k32.DeviceIoControl(hub, IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX, buf, n, buf, n,
                               ctypes.byref(got), None):
        return {}
    b = bytes(buf)
    speed = b[23]
    pipes = int.from_bytes(b[27:31], "little")
    for i in range(min(pipes, 32)):
        ep = b[35 + 11 * i: 35 + 11 * i + 7]          # USB endpoint descriptor
        if len(ep) < 7 or ep[1] != 5:
            continue
        addr, attrs, interval = ep[2], ep[3], ep[6]
        if attrs & 3 == 3 and addr & 0x80 and interval:   # interrupt, IN
            ms = interval if speed <= 1 else (2 ** (interval - 1)) * 0.125
            return {"speed": USB_SPEEDS.get(speed, str(speed)), "intervalMs": ms}
    return {"speed": USB_SPEEDS.get(speed, str(speed))}


def _all_ids(enumerator):
    """Every device instance Windows remembers for an enumerator, connected or not."""
    size = ctypes.c_ulong()
    if cfg.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), enumerator, 1) != CR_SUCCESS or size.value <= 1:
        return []
    buf = ctypes.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_ID_ListW(enumerator, buf, size.value, 1) != CR_SUCCESS:
        return []
    return [x for x in ctypes.wstring_at(buf, size.value).split("\x00") if x]


def _locate_any(instance_id):
    dn = ctypes.c_ulong()
    if cfg.CM_Locate_DevNodeW(ctypes.byref(dn), instance_id, 1) != CR_SUCCESS:   # include phantoms
        return None
    return dn.value


def _filetime(devinst, key):
    ptype, size = ctypes.c_ulong(), ctypes.c_ulong(8)
    buf = (ctypes.c_ubyte * 8)()
    if cfg.CM_Get_DevNode_PropertyW(devinst, ctypes.byref(key), ctypes.byref(ptype), buf, ctypes.byref(size), 0) != CR_SUCCESS:
        return 0
    return int.from_bytes(bytes(buf), "little")


def last_arrival(instance_ids):
    """When any of these device entries last appeared (Windows file time), 0 if unknown."""
    times = [0]
    for i in instance_ids:
        dn = _locate(i)
        if dn is not None:
            times.append(_filetime(dn, KEY_LAST_ARRIVAL))
    return max(times)


def _gamepad_ids():
    """VID/PID pairs of every game controller Windows remembers (connected or not)."""
    pads = set()
    for hid_id in _all_ids("HID"):
        up = hid_id.upper()
        m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", up)
        if not m:
            continue
        dn = _locate_any(hid_id)
        if dn is None:
            continue
        desc = (_devnode_prop(dn, KEY_DEVICE_DESC) or "").lower()
        # Disconnected devices keep their description but not their type IDs.
        if "IG_" in up or _is_gamepad(_devnode_prop(dn, KEY_COMPATIBLE_IDS)) \
                or any(w in desc for w in ("game controller", "gamepad", "joystick")):
            pads.add((m.group(1), m.group(2)))
    return pads


def via_receiver(usb_devinst):
    """True if this USB controller arrived through a wireless receiver.

    Many 2.4 GHz dongles show up as their own (non-controller) USB device while idle, then
    re-plug themselves *as the controller*, on the same port, the moment the pad links up.
    A cable plugged straight in has no such hand-over. Detected from Windows' own records
    (same hub and port, the other device removed within seconds of this one arriving);
    no device names are involved."""
    me = _device_id(usb_devinst)
    loc, parent = _devnode_prop(usb_devinst, KEY_LOCATION_INFO), _devnode_prop(usb_devinst, KEY_PARENT)
    arrived = _filetime(usb_devinst, KEY_LAST_ARRIVAL)
    if not (loc and parent and arrived):
        return None
    pads = None
    for other in _all_ids("USB"):
        if other.upper() == me.upper() or "&MI_" in other.upper() or "&IG_" in other.upper():
            continue
        dn = _locate_any(other)
        if dn is None or _devnode_prop(dn, KEY_LOCATION_INFO) != loc or _devnode_prop(dn, KEY_PARENT) != parent:
            continue
        removed = _filetime(dn, KEY_LAST_REMOVAL)
        if not removed or not (-50_000_000 <= arrived - removed <= 50_000_000):   # within 5 s (100 ns units)
            continue
        m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", other.upper())
        if pads is None:
            pads = _gamepad_ids()
        if m and (m.group(1), m.group(2)) in pads:
            continue    # a controller re-plugging itself (e.g. switching mode on the cable)
        return True
    return False


def _iface_list_for(guid, device_id):
    size = ctypes.c_ulong()
    if cfg.CM_Get_Device_Interface_List_SizeW(ctypes.byref(size), ctypes.byref(guid), device_id, 0) != CR_SUCCESS or size.value <= 1:
        return []
    buf = ctypes.create_unicode_buffer(size.value)
    if cfg.CM_Get_Device_Interface_ListW(ctypes.byref(guid), device_id, buf, size.value, 0) != CR_SUCCESS:
        return []
    return [x for x in ctypes.wstring_at(buf, size.value).split("\x00") if x]


def _clean(s):
    return re.sub(r"\s+", " ", (s or "").strip())


def enumerate_controllers():
    """Return a list of controller descriptions (dicts), one per physical device."""
    found = {}
    for kind, guid in (("xusb", GUID_XUSB), ("hid", GUID_HID)):
        for path in _iface_list(guid):
            try:
                info = _collect(path, kind)
            except OSError:
                info = None
            if not info:
                continue
            key = info.get("container") or (info["chain"][-1] if info["chain"] else path)
            cur = found.get(key)
            if cur is None:
                found[key] = info
            else:  # merge what different interfaces of the same device told us
                cur["xinput"] = cur["xinput"] or info["xinput"]
                cur["ids"] = cur["ids"] or info["ids"]
                cur["chain"] = [c for c in info["chain"] if c not in cur["chain"]] + cur["chain"]
                for k, v in info["names"].items():
                    cur["names"].setdefault(k, v)
    return [describe(i) for i in found.values()]


def describe(info):
    ids = info.get("ids")
    vid, pid = ids if ids else (None, None)
    names = info["names"]
    known = KNOWN.get((vid, pid)) if ids else None
    oem = _oem_name(vid, pid) if ids else None
    # The most specific thing the device itself says it is.
    reported = None
    for k in ("bus", "hid"):
        v = _clean(names.get(k))
        if v and v.lower() not in GENERIC_NAMES:
            reported = v
            break
    candidates = [_clean(names.get(k)) for k in ("bus", "hid", "friendly", "desc")] + [_clean(oem)]
    raw_names = []
    for c in candidates:
        if c and c not in raw_names:
            raw_names.append(c)
    usb = info.get("usb") or {}
    u_mfr, u_prod = _clean(usb.get("manufacturer")), _clean(usb.get("product"))
    for c in (u_prod, u_mfr):
        if c and c not in raw_names:
            raw_names.insert(0, c)
    msft = "microsoft" in u_mfr.lower()
    good_mfr = u_mfr and not msft and u_mfr.lower() not in GENERIC_NAMES
    good_prod = u_prod and u_prod.lower() not in GENERIC_NAMES
    title = None
    # Show the name exactly as the controller sends it: its product string, or, when that is
    # blank or generic, its manufacturer string (many pads put the model name there).
    if good_prod and not (known and u_prod.lower() == known[1].lower()):
        title = u_prod
    elif good_mfr:
        title = u_mfr
    title = title or reported or (known[1] if known else None) \
        or next((n for n in raw_names if n.lower() not in GENERIC_NAMES), None) or "Game controller"
    # Genuine Microsoft pads always send "Microsoft" as their USB manufacturer; a USB pad with
    # Microsoft's IDs but no such string is a compatible controller from another maker.
    genuine = bool(known) and (msft or (not usb and not good_mfr and not reported))
    emulates = bool(known) and not genuine and title != known[1]
    maker = (u_mfr if good_mfr else None) or names.get("hidMfr") \
        or (known[0] if known and genuine else None) \
        or (VENDORS.get(vid) if vid is not None and (genuine or not known) else None)
    # Stable key for user-given names: Bluetooth address, else IDs + what the device reported.
    key = None
    m = re.search(r"(?:DEV_|&)([0-9A-F]{12})(?:_C0|\\|$)", " ".join(info["chain"]).upper())
    if info["bus"] == "bluetooth" and m:
        key = "bt:" + m.group(1)
    if not key:
        key = f"{vid:04X}:{pid:04X}:" if vid is not None else "?:?:"
        key += (u_mfr + "/" + u_prod) if (u_mfr or u_prod) else title
    return {
        "key": key,
        "receiver": bool(info.get("receiver")),
        "title": title,
        "maker": maker,
        "vid": f"{vid:04X}" if vid is not None else None,
        "pid": f"{pid:04X}" if pid is not None else None,
        "vendorName": VENDORS.get(vid) if vid is not None else None,
        "match": known[1] if known else None,
        "family": known[2] if known else ("xbox360" if info["xinput"] else "generic"),
        "emulates": emulates,
        "genuine": genuine,
        "xinput": info["xinput"],
        "bus": info["bus"],
        "driver": info.get("service"),
        "names": raw_names,
        "instance": info["chain"][-1] if info["chain"] else None,
        "chain": info["chain"],
        "usb": info.get("usb"),
    }


if __name__ == "__main__":
    import json
    print(json.dumps(enumerate_controllers(), indent=2))
