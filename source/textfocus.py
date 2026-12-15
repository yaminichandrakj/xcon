"""Tell when keyboard focus lands in a text box, in any app, using UI Automation.

Windows has no simple "a text field got focus" signal, but UI Automation (the accessibility
interface used by screen readers) reports the focused element in Edge, Chrome, Notepad,
Office, File Explorer and most other apps. Games and custom-drawn apps may not report it.
Raw COM through ctypes; standard library only.
"""
import ctypes
import uuid
from ctypes import wintypes

ole32 = ctypes.WinDLL("ole32")
oleaut32 = ctypes.WinDLL("oleaut32")

UIA_EditControlTypeId, UIA_DocumentControlTypeId = 50004, 50030
UIA_IsValuePatternAvailablePropertyId = 30043
UIA_ValueIsReadOnlyPropertyId = 30046
UIA_IsTextPatternAvailablePropertyId = 30040
UIA_IsEnabledPropertyId = 30010
VT_BOOL = 11
CLSCTX_INPROC_SERVER = 1
COINIT_MULTITHREADED = 0


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8)]

    def __init__(self, s):
        u = uuid.UUID(s)
        super().__init__(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))


class VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("val", ctypes.c_longlong), ("val2", ctypes.c_longlong)]


CLSID_CUIAutomation = GUID("ff48dba4-60ef-4201-aa87-54103eef594e")
IID_IUIAutomation = GUID("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")

ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(GUID),
                                   ctypes.POINTER(ctypes.c_void_p)]
oleaut32.VariantClear.argtypes = [ctypes.POINTER(VARIANT)]


def _method(obj, index, *argtypes):
    vtbl = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release(obj):
    if obj:
        _method(obj, 2)(obj)


class TextFocus:
    """Use from one thread only (it initialises COM on the calling thread)."""

    def __init__(self):
        ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        self.uia = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(CLSID_CUIAutomation), None, CLSCTX_INPROC_SERVER,
                                    ctypes.byref(IID_IUIAutomation), ctypes.byref(self.uia))
        if hr != 0 or not self.uia:
            raise OSError(f"UI Automation unavailable (0x{hr & 0xFFFFFFFF:08X})")
        self._last = None   # previously focused element (kept for CompareElements)

    def _bool_prop(self, el, prop):
        v = VARIANT()
        if _method(el, 10, ctypes.c_int, ctypes.POINTER(VARIANT))(el, prop, ctypes.byref(v)) != 0:
            return None
        try:
            return bool(v.val & 0xFFFF) if v.vt == VT_BOOL else None
        finally:
            oleaut32.VariantClear(ctypes.byref(v))

    def _is_text_box(self, el):
        ctype = ctypes.c_int()
        if _method(el, 21, ctypes.POINTER(ctypes.c_int))(el, ctypes.byref(ctype)) != 0:   # CurrentControlType
            return False
        if self._bool_prop(el, UIA_IsEnabledPropertyId) is False:
            return False
        has_value = self._bool_prop(el, UIA_IsValuePatternAvailablePropertyId)
        read_only = self._bool_prop(el, UIA_ValueIsReadOnlyPropertyId) if has_value else None
        if ctype.value == UIA_EditControlTypeId:
            return read_only is not True
        if ctype.value == UIA_DocumentControlTypeId:
            # Web pages are Documents too: only count ones that can actually be edited.
            return has_value is True and read_only is False
        return False

    def poll(self):
        """Returns (changed, is_text_box). changed is True when focus moved to a different element."""
        el = ctypes.c_void_p()
        if _method(self.uia, 8, ctypes.POINTER(ctypes.c_void_p))(self.uia, ctypes.byref(el)) != 0 or not el:
            return False, False   # GetFocusedElement failed (e.g. secure desktop)
        changed = True
        if self._last:
            same = wintypes.BOOL()
            cmp = _method(self.uia, 3, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))
            if cmp(self.uia, self._last, el, ctypes.byref(same)) == 0 and same.value:
                changed = False
        try:
            text = self._is_text_box(el)
        except OSError:
            text = False
        _release(self._last)
        self._last = el
        return changed, text
