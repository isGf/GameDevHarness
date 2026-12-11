from __future__ import annotations

import ctypes
import os
from base64 import b64decode, b64encode
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _protect(value: bytes, *, decrypt: bool) -> bytes:
    if os.name != "nt":
        raise ValueError("此系统请用密钥环境变量保存配置。")
    crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
    kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    transform = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    transform.argtypes = [
        ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    transform.restype = wintypes.BOOL
    buffer = ctypes.create_string_buffer(value)
    source = _Blob(len(value), ctypes.cast(buffer, ctypes.c_void_p))
    target = _Blob()
    if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ValueError("无法使用当前 Windows 帐户保存或读取密钥，请重新输入密钥。")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel32.LocalFree(target.data)


def encrypt_key(key: str) -> str:
    return b64encode(_protect(key.encode("utf-8"), decrypt=False)).decode("ascii")


def decrypt_key(ciphertext: str) -> str:
    return _protect(b64decode(ciphertext), decrypt=True).decode("utf-8")


def mask_encrypted_key(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        raw = decrypt_key(ciphertext)
    except (ValueError, OSError, UnicodeDecodeError):
        return "••••"
    if len(raw) >= 10:
        return f"{raw[:3]}••••{raw[-4:]}"
    if len(raw) >= 6:
        return f"••••{raw[-4:]}"
    return "••••"
