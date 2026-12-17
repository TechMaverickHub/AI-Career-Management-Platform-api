"""Read a generic credential from Windows Credential Manager (where GitHub tokens live).

Win32 `CredReadW` through ctypes: no extra package. Create the credential with
`cmdkey /generic:<target> /user:token /pass:<token>`. Returns None when the credential is
missing or the platform is not Windows; the secret is never logged.
"""

import ctypes
import sys
from ctypes import wintypes

CRED_TYPE_GENERIC = 1


class _FileTime(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", _FileTime),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def read_generic_credential(target: str) -> str | None:
    if sys.platform != "win32":
        return None
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.POINTER(_Credential)()
    if not advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
        return None  # not found (or not readable): treated as "not configured"
    try:
        credential = pointer.contents
        blob = ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize)
    finally:
        advapi32.CredFree(pointer)
    return _decode(blob) or None


def _decode(blob: bytes) -> str:
    """cmdkey and most tools store UTF-16-LE; fall back to UTF-8."""
    try:
        text = blob.decode("utf-16-le")
    except UnicodeDecodeError:
        return blob.decode("utf-8", errors="ignore").strip()
    return text.strip() if text.isprintable() else blob.decode("utf-8", errors="ignore").strip()
