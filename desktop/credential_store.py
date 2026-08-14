"""OS-protected storage for rotating desktop credentials and PoP keys."""

import ctypes
import os
import subprocess
import sys
from pathlib import Path


class CredentialStoreUnavailable(RuntimeError):
    pass


class MacOSKeychainStore:
    def __init__(self, service="pro.hidevideo.desktop", account="desktop-session", runner=None):
        self.service = service
        self.account = account
        self.runner = runner or subprocess.run

    def save(self, value):
        result = self.runner(
            [
                "security", "add-generic-password", "-U",
                "-a", self.account, "-s", self.service, "-w",
            ],
            input=value + "\n",
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            raise CredentialStoreUnavailable("macOS Keychain write failed")

    def load(self):
        result = self.runner(
            ["security", "find-generic-password", "-a", self.account, "-s", self.service, "-w"],
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            return None
        return result.stdout.rstrip("\n")

    def delete(self, ignore_missing=False):
        result = self.runner(
            ["security", "delete-generic-password", "-a", self.account, "-s", self.service],
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0 and not ignore_missing:
            return False
        return result.returncode == 0


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data):
    buffer = ctypes.create_string_buffer(data)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


class WindowsDPAPIStore:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "desktop-credentials.dpapi"

    def _protect(self, value, decrypt=False):
        if sys.platform != "win32":
            raise CredentialStoreUnavailable("Windows DPAPI is unavailable")
        source, source_buffer = _blob(value)
        destination = _DataBlob()
        function = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
        if decrypt:
            success = function(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(destination))
        else:
            success = function(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(destination))
        del source_buffer
        if not success:
            raise CredentialStoreUnavailable("Windows DPAPI operation failed")
        try:
            return ctypes.string_at(destination.pbData, destination.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(destination.pbData)

    def save(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        protected = self._protect(value.encode("utf-8"))
        temporary = self.path.with_suffix(".tmp")
        temporary.write_bytes(protected)
        os.replace(temporary, self.path)

    def load(self):
        if not self.path.exists():
            return None
        return self._protect(self.path.read_bytes(), decrypt=True).decode("utf-8")

    def delete(self):
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return False


def create_credential_store(platform_name=None, data_dir=None):
    platform_name = platform_name or sys.platform
    if platform_name == "darwin":
        return MacOSKeychainStore()
    if platform_name == "win32":
        if data_dir is None:
            raise CredentialStoreUnavailable("Desktop data directory is required")
        return WindowsDPAPIStore(data_dir)
    raise CredentialStoreUnavailable("No secure credential vault is available")
