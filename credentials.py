"""Optional Windows Credential Manager persistence; no plaintext-file fallback."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os

# The two original targets are unchanged so that previously remembered keys keep working.
TARGETS = {"gpt": "Treehouse2/OpenAI", "gem": "Treehouse2/Gemini"}
ORIGINAL_PAIRS = {("gpt", "openai"), ("gem", "gemini")}


def slot(participant, provider):
    """Storage name for one participant's key at one provider, so a key never follows to another provider."""
    return participant if (participant, provider) in ORIGINAL_PAIRS else f"{participant}/{provider}"


def target(name):
    return TARGETS.get(name) or "Treehouse2/participant/" + name
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168
MAX_BLOB = 2560


class CredentialError(Exception):
    pass


class CredentialW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


def encode_blob(key, model):
    if not isinstance(key, str) or not isinstance(model, str) or not key or not model:
        raise CredentialError("A key and model are required.")
    data = json.dumps({"key": key, "model": model}, ensure_ascii=True).encode("utf-8")
    if len(data) > MAX_BLOB:
        raise CredentialError("Credential exceeds Windows Credential Manager's size limit.")
    return data


def decode_blob(data):
    try:
        if not 0 < len(data) <= MAX_BLOB:
            raise ValueError()
        value = json.loads(data)
        key, model = value["key"], value["model"]
        if not isinstance(key, str) or not isinstance(model, str) or not key or not model:
            raise ValueError()
        return key, model
    except (KeyError, TypeError, ValueError, UnicodeError):
        raise CredentialError("Saved credential is invalid. Reconfigure the connection.") from None


class SessionOnlyStore:
    available = False

    def load(self, speaker):
        return None

    def save(self, speaker, key, model):
        raise CredentialError("Secure remembering is unavailable on this computer. Use a session-only key.")

    def delete(self, speaker):
        pass


class WindowsCredentialStore:
    available = True

    def __init__(self):
        self.api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        self.credential_pointer = ctypes.POINTER(CredentialW)
        self.api.CredWriteW.argtypes = [self.credential_pointer, wintypes.DWORD]
        self.api.CredWriteW.restype = wintypes.BOOL
        self.api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      ctypes.POINTER(self.credential_pointer)]
        self.api.CredReadW.restype = wintypes.BOOL
        self.api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self.api.CredDeleteW.restype = wintypes.BOOL
        self.api.CredFree.argtypes = [ctypes.c_void_p]
        self.api.CredFree.restype = None

    def load(self, speaker):
        pointer = self.credential_pointer()
        if not self.api.CredReadW(target(speaker), CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            code = ctypes.get_last_error()
            if code == ERROR_NOT_FOUND:
                return None
            raise CredentialError(f"Windows Credential Manager could not read the key (error {code}).")
        try:
            entry = pointer.contents
            size = entry.CredentialBlobSize
            if not 0 < size <= MAX_BLOB or not entry.CredentialBlob:
                raise CredentialError("Saved credential is invalid. Reconfigure the connection.")
            return decode_blob(ctypes.string_at(entry.CredentialBlob, size))
        finally:
            self.api.CredFree(pointer)

    def save(self, speaker, key, model):
        data = encode_blob(key, model)
        buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        entry = CredentialW()
        entry.Type = CRED_TYPE_GENERIC
        entry.TargetName = target(speaker)
        entry.Comment = "Treehouse 2 provider API connection"
        entry.CredentialBlobSize = len(data)
        entry.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        entry.Persist = CRED_PERSIST_LOCAL_MACHINE
        entry.UserName = "Treehouse 2"
        try:
            if not self.api.CredWriteW(ctypes.byref(entry), 0):
                raise CredentialError(f"Windows Credential Manager could not save the key (error {ctypes.get_last_error()}).")
        finally:
            ctypes.memset(buffer, 0, len(data))

    def delete(self, speaker):
        if not self.api.CredDeleteW(target(speaker), CRED_TYPE_GENERIC, 0):
            code = ctypes.get_last_error()
            if code != ERROR_NOT_FOUND:
                raise CredentialError(f"Windows Credential Manager could not remove the key (error {code}).")


def credential_store():
    """OS-managed secret store on Windows only; otherwise explicitly session-only."""
    if os.name == "nt":
        try:
            return WindowsCredentialStore()
        except (OSError, AttributeError):
            pass
    return SessionOnlyStore()
