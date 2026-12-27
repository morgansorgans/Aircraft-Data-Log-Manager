"""Keeps the GitHub key that lets the app update from a private repository.

It is stored in Windows Credential Manager, not in the app's settings. Standard library only.
"""

from __future__ import annotations

import ctypes
import sys

TARGET = "AircraftLogManager/GitHub"
_GENERIC = 1  # CRED_TYPE_GENERIC
_LOCAL_MACHINE = 2  # CRED_PERSIST_LOCAL_MACHINE: kept after signing out, not copied to other PCs
_NOT_FOUND = 1168


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
        ("TargetName", ctypes.c_wchar_p),
        ("Comment", ctypes.c_wchar_p),
        ("LastWritten", ctypes.c_uint32 * 2),
        ("CredentialBlobSize", ctypes.c_uint32),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", ctypes.c_uint32),
        ("AttributeCount", ctypes.c_uint32),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", ctypes.c_wchar_p),
        ("UserName", ctypes.c_wchar_p),
    ]


def available() -> bool:
    return sys.platform == "win32"


def _api():
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredReadW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.POINTER(_Credential))
    ]
    api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), ctypes.c_uint32]
    api.CredDeleteW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    return api


def load(target: str = TARGET) -> str:
    """The saved key, or "" if there is none."""
    if not available():
        return ""
    api = _api()
    found = ctypes.POINTER(_Credential)()
    if not api.CredReadW(target, _GENERIC, 0, ctypes.byref(found)):
        return ""
    try:
        item = found.contents
        return ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-8", "replace")
    finally:
        api.CredFree(found)


def save(key: str, target: str = TARGET) -> None:
    """Save the key, or remove the saved one if ``key`` is empty. Raises OSError if Windows refuses."""
    if not available():
        raise OSError("The key can only be saved on Windows.")
    api = _api()
    if not key:
        if not api.CredDeleteW(target, _GENERIC, 0) and ctypes.get_last_error() != _NOT_FOUND:
            raise ctypes.WinError(ctypes.get_last_error())
        return
    blob = key.encode("utf-8")
    buffer = ctypes.create_string_buffer(blob, len(blob))
    item = _Credential(
        Type=_GENERIC,
        TargetName=target,
        CredentialBlobSize=len(blob),
        CredentialBlob=ctypes.cast(buffer, ctypes.c_void_p),
        Persist=_LOCAL_MACHINE,
        UserName="GitHub",
    )
    if not api.CredWriteW(ctypes.byref(item), 0):
        raise ctypes.WinError(ctypes.get_last_error())
