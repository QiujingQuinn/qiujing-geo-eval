"""Local NTFS handle checks. Ancestors stay pinned without delete sharing."""

import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager
import msvcrt
import os
import re
import stat

from ..validation.diagnostics import Failure

kernel = c.WinDLL("kernel32", use_last_error=True)
security = c.WinDLL("advapi32", use_last_error=True)
P = c.c_void_p
D = w.DWORD
OPEN_EXISTING, CREATE_NEW = 3, 1
OPEN_REPARSE, BACKUP = 0x00200000, 0x02000000
READ_CONTROL, READ_ATTRIBUTES, DELETE = 0x20000, 0x80, 0x10000


def _function(lib, name, result, *types):
    function = getattr(lib, name)
    function.argtypes = types
    function.restype = result
    return function


_create = _function(kernel, "CreateFileW", P, w.LPCWSTR, D, D, P, D, D, P)
_close = _function(kernel, "CloseHandle", w.BOOL, P)
_free = _function(kernel, "LocalFree", P, P)
_final = _function(kernel, "GetFinalPathNameByHandleW", D, P, w.LPWSTR, D, D)
_type = _function(kernel, "GetFileType", D, P)
_extended = _function(kernel, "GetFileInformationByHandleEx", w.BOOL, P, D, P, D)
_info = _function(kernel, "GetFileInformationByHandle", w.BOOL, P, P)
_set = _function(kernel, "SetFileInformationByHandle", w.BOOL, P, D, P, D)
_drive = _function(kernel, "GetDriveTypeW", w.UINT, w.LPCWSTR)
_volume = _function(kernel, "GetVolumeInformationW", w.BOOL, w.LPCWSTR, P, D, P, P, P, w.LPWSTR, D)
_token = _function(security, "OpenProcessToken", w.BOOL, P, D, P)
_user = _function(security, "GetTokenInformation", w.BOOL, P, D, P, D, P)
_equal = _function(security, "EqualSid", w.BOOL, P, P)
_acl = _function(security, "GetSecurityInfo", D, P, D, D, P, P, P, P, P)
_sddl = _function(security, "ConvertSecurityDescriptorToStringSecurityDescriptorW",
                  w.BOOL, P, D, D, P, P)
_sid = _function(security, "ConvertSidToStringSidW", w.BOOL, P, P)


def _require(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def local(drive):
    fs = c.create_unicode_buffer(32)
    if _drive(drive) != 3:
        raise Failure("unsafe_path")
    _require(_volume(drive, None, 0, None, None, None, fs, len(fs)))
    if fs.value != "NTFS":
        raise Failure("unsafe_path")


def _private(handle):
    """Require actual user ownership and an explicit, narrow writer set."""
    owner, acl, sd, token = P(), P(), P(), P()
    result = _acl(handle, 1, 5, c.byref(owner), None, c.byref(acl), None, c.byref(sd))
    if result:
        raise c.WinError(result)
    sddl, sid = w.LPWSTR(), w.LPWSTR()
    try:
        _require(_token(P(-1), 8, c.byref(token)))
        buf = c.create_string_buffer(512)
        _require(_user(token, 1, buf, len(buf), c.byref(D())))
        if not owner or not acl or not _equal(owner, P.from_buffer(buf)):
            raise Failure("unsafe_path")
        _require(_sddl(sd, 1, 4, c.byref(sddl), None))
        _require(_sid(owner, c.byref(sid)))
        # Reject unfamiliar ACE forms too. OW is OWNER RIGHTS, bound above.
        rules = sddl.value
        if not re.fullmatch(r"D:[A-Z]*(\([^()]*\))+", rules):
            raise Failure("unsafe_path")
        for ace in re.findall(r"\(([^()]*)\)", rules):
            parts = ace.split(";")
            if len(parts) != 6 or parts[0] not in {"A", "D"}:
                raise Failure("unsafe_path")
            if parts[0] == "A" and parts[-1] not in {"OW", "BA", "SY", sid.value}:
                raise Failure("unsafe_path")
    finally:
        if token:
            _close(token)
        for resource in (sddl, sid, sd):
            if resource:
                _free(resource)


def _streams(handle, directory):
    # FILE_STREAM_INFO. The only allowed file stream is the unnamed data
    # stream. An ordinary directory returns ERROR_HANDLE_EOF on NTFS.
    buf = c.create_string_buffer(1024)
    if not _extended(handle, 7, buf, len(buf)):
        error = c.get_last_error()
        if directory and error == 38:
            return
        if error in (122, 234):
            raise Failure("unsafe_path")
        raise c.WinError(error)
    next_entry, length = (D * 2).from_buffer(buf)
    if (directory or next_entry or length != 14
            or buf.raw[24:38] != "::$DATA".encode("utf-16-le")):
        raise Failure("unsafe_path")


def _identity(handle, path, directory, private):
    # BY_HANDLE_FILE_INFORMATION consists of 13 DWORDs, including FILETIMEs.
    data = (D * 13)()
    _require(_info(handle, data))
    if (_type(handle) != 1 or data[0] & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or bool(data[0] & stat.FILE_ATTRIBUTE_DIRECTORY) != directory
            or (not directory and data[10] != 1)):
        raise Failure("unsafe_path")
    name = c.create_unicode_buffer(32768)
    size = _final(handle, name, len(name), 0)
    _require(size)
    if size >= len(name) or name.value != "\\\\?\\" + str(path):
        raise Failure("unsafe_path")
    if private:
        _private(handle)
        _streams(handle, directory)
    return data[7], data[11], data[12]


@contextmanager
def opened(path, *, directory=False, private=True, create=False, remove=False):
    access = READ_CONTROL | READ_ATTRIBUTES
    if not directory:
        access |= 0x40000000 if create else 0x80000000
    if remove:
        access |= DELETE
    sharing = 3 if directory else (0 if create or remove else 1)
    handle = _create(str(path), access, sharing, None, CREATE_NEW if create else OPEN_EXISTING,
                     OPEN_REPARSE | BACKUP, None)
    if handle == P(-1).value:
        raise c.WinError(c.get_last_error())
    fd = None
    try:
        before = _identity(handle, path, directory, private)
        if directory:
            yield before
        else:
            mode = os.O_WRONLY if create else os.O_RDONLY
            fd = msvcrt.open_osfhandle(handle, os.O_BINARY | mode)
            yield fd
        if _identity(handle, path, directory, private) != before:
            raise Failure("unsafe_path")
        if remove:
            # Delete only the handle whose lock contents were just verified.
            flag = w.BOOL(True)
            _require(_set(handle, 4, c.byref(flag), c.sizeof(flag)))
    finally:
        if fd is None:
            _close(handle)
        else:
            os.close(fd)
