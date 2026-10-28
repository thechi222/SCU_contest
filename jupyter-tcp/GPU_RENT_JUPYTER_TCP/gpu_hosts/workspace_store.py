"""Bounded, encrypted append-only checkpoints; never extract tenant tar on host."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import stat
import tarfile
import time
import zipfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_ARCHIVE = 80 * 1024 * 1024
MAX_WORKSPACE = 64 * 1024 * 1024
MAX_INODES = 8192
PREFIX = b'GRWS1'
OVERHEAD = len(PREFIX) + 12 + 16


class StoreBusy(RuntimeError):
    pass


class StorageQuotaExceeded(RuntimeError):
    pass


def runtime_hex(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{32}', value):
        raise ValueError('Invalid workspace identity')
    return value


def _not_link(path):
    path = Path(path)
    if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
        raise ValueError('Private storage cannot contain links or junctions')


def protected_directory(path):
    """Create private storage; existing directories must already be private."""
    path = Path(path)
    if not path.is_absolute():
        raise ValueError('Private storage must be an absolute path')
    for parent in (path, *path.parents):
        _not_link(parent)
    created = not path.exists()
    if created:
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
    if os.name == 'nt':
        # pywin32 is Host-only. Linux Web containers do not install it.
        import ntsecuritycon
        import win32api
        import win32con
        import win32security
        process_token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            user = win32security.GetTokenInformation(process_token, win32security.TokenUser)[0]
        finally:
            process_token.Close()
        allowed = {win32security.ConvertSidToStringSid(user), 'S-1-5-18', 'S-1-5-32-544'}
        if created:
            acl = win32security.ACL()
            for sid_string in sorted(allowed):
                acl.AddAccessAllowedAceEx(
                    win32security.ACL_REVISION,
                    win32con.OBJECT_INHERIT_ACE | win32con.CONTAINER_INHERIT_ACE,
                    ntsecuritycon.FILE_ALL_ACCESS, win32security.ConvertStringSidToSid(sid_string),
                )
            win32security.SetNamedSecurityInfo(
                str(path), win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
                None, None, acl, None,
            )
        descriptor = win32security.GetNamedSecurityInfo(
            str(path), win32security.SE_FILE_OBJECT,
            win32security.DACL_SECURITY_INFORMATION | win32security.OWNER_SECURITY_INFORMATION,
        )
        acl = descriptor.GetSecurityDescriptorDacl()
        if acl is None or acl.GetAceCount() == 0:
            raise ValueError('Private Windows ACL is missing')
        if win32security.ConvertSidToStringSid(descriptor.GetSecurityDescriptorOwner()) not in allowed:
            raise ValueError('Unexpected private directory owner')
        for i in range(acl.GetAceCount()):
            ace = acl.GetAce(i)
            if ace[0][0] != win32security.ACCESS_ALLOWED_ACE_TYPE or win32security.ConvertSidToStringSid(ace[2]) not in allowed:
                raise ValueError('Private directory grants an unexpected Windows identity')
    else:
        info = path.stat()
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError('Private directory must be owned by this user with mode 0700')
    return path


@contextmanager
def exclusive_lock(path):
    """An OS lock survives neither crash nor process exit; it is never a TTL guess."""
    path = Path(path)
    _not_link(path)
    with path.open('a+b') as handle:
        if os.name != 'nt':
            os.chmod(path, 0o600)
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        acquired = False
        try:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError as exc:
                raise StoreBusy('Another process holds private state') from exc
            yield
        finally:
            if acquired:
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def write_private(path, data, *, replace=False):
    """Publish complete bytes atomically; failure/partial files remain counted."""
    path = Path(path)
    _not_link(path)
    if path.exists() and not replace:
        raise ValueError('Refusing to overwrite retained data')
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.partial')
    with temporary.open('xb') as handle:
        if os.name != 'nt':
            os.chmod(temporary, 0o600)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    if replace:
        os.replace(temporary, path)  # Only mutable control state, never history.
    else:
        os.rename(temporary, path)
    if os.name != 'nt':
        descriptor = os.open(path.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def load_or_create_key(path):
    path = Path(path)
    protected_directory(path.parent)
    _not_link(path)
    with exclusive_lock(path.parent / '.key-lock'):
        if not path.exists():
            write_private(path, secrets.token_bytes(32))
        if path.stat().st_size != 32:
            raise ValueError('Private key must contain exactly 32 bytes')
        return path.read_bytes()


def seal(key, plaintext, aad):
    if not isinstance(key, bytes) or len(key) != 32:
        raise ValueError('AES-256 requires a 32-byte private key')
    nonce = secrets.token_bytes(12)
    return PREFIX + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def unseal(key, data, aad):
    if not data.startswith(PREFIX) or len(data) < OVERHEAD:
        raise ValueError('Invalid sealed data')
    try:
        return AESGCM(key).decrypt(data[5:17], data[17:], aad)
    except (InvalidTag, ValueError, TypeError) as exc:
        raise ValueError('Sealed data authentication failed') from exc


def validated_files(raw, *, include_directories=False):
    """Parse only plain bounded tar, never invoke extract/extractall."""
    if not isinstance(raw, bytes) or len(raw) > MAX_ARCHIVE - OVERHEAD:
        raise ValueError('Workspace archive exceeds the limit')
    result, seen, files, inode_paths, total = [], set(), set(), set(), 0
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as tar:
            for member in tar:
                name = member.name
                if name in ('workspace', 'workspace/') and member.isdir():
                    continue
                if (not name.startswith('workspace/') or '\\' in name or ':' in name
                        or '//' in name or any(ord(c) < 32 for c in name) or len(name) > 1024):
                    raise ValueError('Unsafe workspace path')
                relative = name[len('workspace/'):].rstrip('/')
                parts = relative.split('/')
                if not relative or any(p in ('', '.', '..') for p in parts):
                    raise ValueError('Unsafe workspace path')
                normalized = str(PurePosixPath(relative))
                folded = normalized.casefold()
                if folded in seen or any('/'.join(parts[:i]).casefold() in files for i in range(1, len(parts))):
                    raise ValueError('Duplicate or conflicting workspace path')
                seen.add(folded)
                inode_paths.update('/'.join(parts[:i]).casefold() for i in range(1, len(parts) + 1))
                if len(inode_paths) + 1 > MAX_INODES or member.sparse is not None:
                    raise ValueError('Workspace inode or sparse-file limit exceeded')
                if member.isdir():
                    if include_directories:
                        result.append((normalized + '/', b''))
                    continue
                if not member.isfile() or member.size < 0:
                    raise ValueError('Workspace may contain only ordinary files/directories')
                if any(path.startswith(folded + '/') for path in seen if path != folded):
                    raise ValueError('File conflicts with existing children')
                files.add(folded)
                total += member.size
                if total > MAX_WORKSPACE:
                    raise ValueError('Workspace file bytes exceed 64 MiB')
                stream = tar.extractfile(member)
                value = stream.read(member.size + 1)
                if len(value) != member.size:
                    raise ValueError('Truncated workspace file')
                result.append((normalized, value))
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ValueError('Invalid workspace archive') from exc
    return sorted(result)


def export_zip(raw):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as zipped:
        for name, value in validated_files(raw, include_directories=True):
            zipped.writestr(name, value)
    return output.getvalue()


def _usage(root):
    total = 0
    for path in root.rglob('*'):
        _not_link(path)
        if path.is_file():
            total += path.stat().st_size
    return total


@dataclass(frozen=True)
class Checkpoint:
    path: Path
    sequence: int
    sha256: str
    plain_size: int
    sealed_size: int
    content_sha256: str


class WorkspaceStore:
    def __init__(self, root, key, namespace, *, archive_limit=MAX_ARCHIVE,
                 rental_limit=1024 ** 3, total_limit=8 * 1024 ** 3, final_reserve=MAX_ARCHIVE):
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', namespace):
            raise ValueError('Invalid storage namespace')
        if len(key) != 32 or not (OVERHEAD < archive_limit <= MAX_ARCHIVE):
            raise ValueError('Invalid store key or archive limit')
        if not (0 < final_reserve <= rental_limit <= total_limit):
            raise ValueError('Invalid retained-storage budget')
        self.root = protected_directory(Path(root))
        self.key, self.namespace = key, namespace
        self.archive_limit, self.rental_limit = archive_limit, rental_limit
        self.total_limit, self.final_reserve = total_limit, final_reserve

    def _aad(self, runtime_id, sequence):
        return f'checkpoint-v1:{self.namespace}:{runtime_hex(runtime_id)}:{sequence}'.encode()

    def _directory(self, runtime_id):
        return protected_directory(self.root / runtime_hex(runtime_id))

    def _reserved(self, *, exclude=''):
        reserved = 0
        for path in self.root.glob('*/.reservation'):
            _not_link(path)
            runtime_hex(path.parent.name)
            value = path.read_bytes()
            if value not in (b'0', b'1'):
                raise ValueError('Invalid snapshot reservation')
            if path.parent.name != exclude and value == b'1':
                reserved += self.final_reserve
        return reserved

    def _reserve_locked(self, runtime_id, directory):
        path = directory / '.reservation'
        _not_link(path)
        if not path.exists():
            if _usage(self.root) + self._reserved() + self.final_reserve + 1 > self.total_limit:
                raise StorageQuotaExceeded('No final checkpoint slot for a new runtime')
            write_private(path, b'1')
        elif path.read_bytes() != b'1':
            raise StorageQuotaExceeded('The final checkpoint slot has already been consumed')

    def reserve_runtime(self, runtime_id):
        """Agent calls this before Docker start; all active leases get a final slot."""
        directory = self._directory(runtime_id)
        with exclusive_lock(self.root / '.store-lock'):
            self._reserve_locked(runtime_id, directory)

    def latest(self, runtime_id):
        directory = self._directory(runtime_id)
        candidates = sorted(directory.glob('[0-9]' * 8 + '.gcm'))
        if not candidates:
            return None
        path = candidates[-1]
        raw = self.read(runtime_id, int(path.stem))
        return self._record(path, raw)

    def _record(self, path, raw):
        digest = hashlib.sha256()
        for name, value in validated_files(raw, include_directories=True):
            digest.update(name.encode() + b'\0' + hashlib.sha256(value).digest())
        encrypted = path.read_bytes()
        return Checkpoint(path, int(path.stem), hashlib.sha256(encrypted).hexdigest(),
                          len(raw), len(encrypted), digest.hexdigest())

    def checkpoint(self, runtime_id, chunks, final=False):
        directory = self._directory(runtime_id)
        with exclusive_lock(self.root / '.store-lock'):
            output, deadline, chunk_count = bytearray(), time.monotonic() + 15, 0
            for chunk in chunks:
                chunk_count += 1
                if (not isinstance(chunk, bytes) or len(chunk) > 4 * 1024 * 1024
                        or len(output) + len(chunk) > self.archive_limit - OVERHEAD
                        or chunk_count > 65536 or time.monotonic() > deadline):
                    raise ValueError('Workspace stream exceeds limits')
                output.extend(chunk)
            raw = bytes(output)
            files = validated_files(raw, include_directories=True)
            content_hash = hashlib.sha256()
            for name, value in files:
                content_hash.update(name.encode() + b'\0' + hashlib.sha256(value).digest())
            latest = self.latest(runtime_id)
            if latest and latest.content_sha256 == content_hash.hexdigest():
                if final and (directory / '.reservation').exists():
                    write_private(directory / '.reservation', b'0', replace=True)
                return latest
            reservation = directory / '.reservation'
            if not final or not reservation.exists():
                self._reserve_locked(runtime_id, directory)
            reserve = 0 if final else self.final_reserve
            if (_usage(directory) + self.archive_limit > self.rental_limit - reserve
                    or _usage(self.root) + self.archive_limit + self._reserved(exclude=runtime_id)
                    > self.total_limit - reserve):
                raise StorageQuotaExceeded('Retained snapshot budget is exhausted')
            sequence = latest.sequence + 1 if latest else 1
            if sequence > 99_999_999:
                raise StorageQuotaExceeded('Snapshot sequence limit reached')
            sealed = seal(self.key, raw, self._aad(runtime_id, sequence))
            path = directory / f'{sequence:08d}.gcm'
            write_private(path, sealed)
            if final:
                write_private(reservation, b'0', replace=True)
            return self._record(path, raw)

    def read(self, runtime_id, sequence):
        if type(sequence) is not int or sequence < 1 or sequence > 99_999_999:
            raise ValueError('Invalid checkpoint sequence')
        path = self._directory(runtime_id) / f'{sequence:08d}.gcm'
        _not_link(path)
        if path.stat().st_size > self.archive_limit:
            raise ValueError('Stored checkpoint exceeds limit')
        raw = unseal(self.key, path.read_bytes(), self._aad(runtime_id, sequence))
        validated_files(raw)
        return raw
