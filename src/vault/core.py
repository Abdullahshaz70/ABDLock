"""ABDLock vault format: a folder/file -> one encrypted .abd file.

Layout:  MAGIC | u32 header_len | header JSON | frames... [| SEGMENT | 7-byte prefix | frames...]*
Each segment is one tar stream holding one top-level file or folder; `add` appends segments.
Frame:   u8 is_last | u32 ct_len | AES-256-GCM ciphertext
A random master key encrypts the data. The master key is stored twice, wrapped by
a key derived (Argon2id) from the password and from the recovery code.
Nothing secret lives in the tool or in plaintext in the file.
"""
import base64
import json
import os
import re
import secrets
import struct
import tarfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from vault.wordlist import WORDS

MAGIC = b"ABDL\x01"
SEGMENT = b"ABDS\x01"  # starts an appended segment
PENDING = bytes(len(SEGMENT))  # written first, replaced by SEGMENT only once the segment is safely on disk
CHUNK = 1024 * 1024
KDF = {"iterations": 3, "lanes": 4, "memory_cost": 64 * 1024}  # 64 MiB, ~0.5-1s per guess
RC_WORDS = 8  # 8 words * 12.9 bits = ~103 bits: beyond brute force, even without Argon2
_WORDSET = set(WORDS)


class VaultError(Exception):
    pass


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.b64decode(s)


def _kek(secret: str, salt: bytes, kdf: dict) -> bytes:
    return Argon2id(salt=salt, length=32, **kdf).derive(secret.encode())


def _wrap(secret: str, master: bytes) -> dict:
    salt, nonce = os.urandom(16), os.urandom(12)
    ct = AESGCM(_kek(secret, salt, KDF)).encrypt(nonce, master, b"ABDL-wrap")
    return {"salt": _b64(salt), "nonce": _b64(nonce), "ct": _b64(ct), "kdf": KDF}


def _unwrap(secret: str, w: dict) -> bytes:
    kek = _kek(secret, _unb64(w["salt"]), w["kdf"])
    try:
        return AESGCM(kek).decrypt(_unb64(w["nonce"]), _unb64(w["ct"]), b"ABDL-wrap")
    except InvalidTag:
        raise VaultError("Wrong password or recovery words.") from None


def new_recovery_code() -> str:
    return " ".join(secrets.choice(WORDS) for _ in range(RC_WORDS))


def normalize_code(code: str) -> str:
    """Accept any case/spacing/punctuation; reject typos with a useful message."""
    words = re.findall(r"[a-z]+", code.lower())
    if len(words) != RC_WORDS:
        raise VaultError(f"Recovery code must be {RC_WORDS} words (got {len(words)}).")
    unknown = [w for w in words if w not in _WORDSET]
    if unknown:
        raise VaultError(f"Not a recovery word: {', '.join(unknown)}")
    return " ".join(words)


def _nonce(prefix: bytes, counter: int, last: bool) -> bytes:
    return prefix + struct.pack(">I", counter) + bytes([last])  # 7+4+1 = 12 bytes


class _EncWriter:
    """File-like sink for tarfile: buffers, encrypts and writes framed chunks."""

    def __init__(self, out, key, prefix, progress=None, aad=MAGIC):
        self.out, self.aes, self.prefix, self.progress, self.aad = out, AESGCM(key), prefix, progress, aad
        self.buf, self.n, self.seen = bytearray(), 0, 0

    def write(self, data):
        self.buf += data
        self.seen += len(data)
        if self.progress:
            self.progress(self.seen)
        while len(self.buf) > CHUNK:
            self._emit(bytes(self.buf[:CHUNK]), False)
            del self.buf[:CHUNK]
        return len(data)

    def _emit(self, pt, last):
        ct = self.aes.encrypt(_nonce(self.prefix, self.n, last), pt, self.aad)
        self.out.write(struct.pack(">BI", last, len(ct)) + ct)
        self.n += 1

    def close(self):
        self._emit(bytes(self.buf), True)


class _DecReader:
    """File-like source for tarfile: reads, authenticates and decrypts framed chunks."""

    def __init__(self, inp, key, prefix, progress=None, aad=MAGIC):
        self.inp, self.aes, self.prefix, self.progress, self.aad = inp, AESGCM(key), prefix, progress, aad
        self.buf, self.n, self.done = bytearray(), 0, False

    def _next(self):
        head = self.inp.read(5)
        if len(head) < 5:
            raise VaultError("Vault is truncated or damaged.")
        last, size = struct.unpack(">BI", head)
        ct = self.inp.read(size)
        try:
            self.buf += self.aes.decrypt(_nonce(self.prefix, self.n, bool(last)), ct, self.aad)
        except InvalidTag:
            raise VaultError("Vault was tampered with or is damaged.") from None
        self.n += 1
        if self.progress:
            self.progress(self.inp.tell())
        if last:
            self.done = True

    def read(self, size=-1):
        while not self.done and (size < 0 or len(self.buf) < size):
            self._next()
        size = len(self.buf) if size < 0 else min(size, len(self.buf))
        out = bytes(self.buf[:size])
        del self.buf[:size]
        return out


def _read_header(f) -> dict:
    if f.read(len(MAGIC)) != MAGIC:
        raise VaultError("Not an ABDLock vault (or unsupported version).")
    (n,) = struct.unpack(">I", f.read(4))
    return json.loads(f.read(n))


def _header_bytes(h: dict) -> bytes:
    raw = json.dumps(h, sort_keys=True).encode()
    return MAGIC + struct.pack(">I", len(raw)) + raw


def _write_segment(f, source: Path, key: bytes, prefix: bytes, aad: bytes, on_progress) -> None:
    total = max(1, sum(p.stat().st_size for p in [source, *source.rglob("*")] if p.is_file()))
    w = _EncWriter(f, key, prefix, on_progress and (lambda n: on_progress(min(1.0, n / total))), aad)
    with tarfile.open(fileobj=w, mode="w|") as tar:
        tar.add(source, arcname=source.name)
    w.close()


def _scan(f, master: bytes, header: dict) -> tuple[list, int]:
    """Walk the segments without decrypting their bodies. f must be just after the header.
    Returns [(offset, prefix, aad, top-level name)] and the offset where the last segment ends."""
    size = os.fstat(f.fileno()).st_size
    prefix, aad, segments = _unb64(header["prefix"]), MAGIC, []
    while True:
        start = f.tell()
        with tarfile.open(fileobj=_DecReader(f, master, prefix, aad=aad), mode="r|") as tar:
            name = tar.next().name.split("/")[0]
        segments.append((start, prefix, aad, name))
        f.seek(start)
        last = False
        while not last:
            head = f.read(5)
            if len(head) < 5:
                raise VaultError("Vault is truncated or damaged.")
            last, length = struct.unpack(">BI", head)
            if f.seek(length, os.SEEK_CUR) > size:
                raise VaultError("Vault is truncated or damaged.")
        end = f.tell()
        mark = f.read(len(SEGMENT))
        if mark == SEGMENT:
            prefix = f.read(7)
            aad = MAGIC + struct.pack(">Q", end)  # binds position: segments can't be reordered or dropped from the middle
        elif mark == bytes(len(mark)):  # nothing, or the leftover of an interrupted add
            return segments, end
        else:
            raise VaultError("Unexpected data after end of vault.")


def lock(source: Path, dest: Path, password: str, on_progress=None) -> str:
    """Encrypt source (file or folder) into dest. Returns the recovery code (show it once).
    on_progress(fraction 0..1) is called from this thread while working."""
    source = Path(source)
    if not source.exists():
        raise VaultError(f"Not found: {source}")
    if Path(dest).exists():
        raise VaultError(f"Already exists, refusing to overwrite: {dest}")
    master, prefix, code = os.urandom(32), os.urandom(7), new_recovery_code()
    header = {"prefix": _b64(prefix), "pw": _wrap(password, master), "rc": _wrap(code, master)}
    tmp = Path(str(dest) + ".part")
    try:
        with open(tmp, "wb") as f:
            f.write(_header_bytes(header))
            _write_segment(f, source, master, prefix, MAGIC, on_progress)
        tmp.replace(dest)  # only a complete vault ever gets the real name
    finally:
        tmp.unlink(missing_ok=True)
    return code


def _master(header: dict, password: str | None, code: str | None) -> bytes:
    if code is not None:
        return _unwrap(normalize_code(code), header["rc"])
    return _unwrap(password, header["pw"])


def unlock(vault: Path, out_dir: Path, password: str | None = None, code: str | None = None, on_progress=None) -> None:
    """Decrypt vault into out_dir. Give either password or recovery code."""
    with open(vault, "rb") as f:
        header = _read_header(f)
        master = _master(header, password, code)
        segments, _ = _scan(f, master, header)
        total = max(1, os.fstat(f.fileno()).st_size)
        out_dir = Path(out_dir)
        for *_, name in segments:  # never overwrite: the original may have newer edits
            if (out_dir / name).exists():
                raise VaultError(f"'{out_dir / name}' already exists. Move it or pick another output folder.")
        out_dir.mkdir(parents=True, exist_ok=True)
        for offset, prefix, aad, _ in segments:
            f.seek(offset)
            r = _DecReader(f, master, prefix, on_progress and (lambda n: on_progress(n / total)), aad)
            with tarfile.open(fileobj=r, mode="r|") as tar:
                for member in tar:
                    tar.extract(member, out_dir, filter="data")  # blocks ../ and absolute paths in a hostile vault
            r.read()  # authenticate every remaining frame, including the end marker


def add(source: Path, vault: Path, password: str | None = None, code: str | None = None, on_progress=None) -> None:
    """Append a file or folder to an existing vault. Existing data is not re-encrypted or rewritten."""
    source = Path(source)
    if not source.exists() or not source.name:
        raise VaultError(f"Not found, or has no name: {source}")
    if Path(vault).resolve().is_relative_to(source.resolve()):
        raise VaultError("The vault is inside what you're adding. Move it out first.")
    # shortcut: no file lock, so two adds to one vault at once would corrupt it; add one if that can happen
    with open(vault, "r+b") as f:
        header = _read_header(f)
        master = _master(header, password, code)
        segments, end = _scan(f, master, header)
        if source.name.casefold() in {name.casefold() for *_, name in segments}:
            raise VaultError(f"The vault already has '{source.name}'. Rename it and add again.")
        prefix = os.urandom(7)  # fresh per segment, so a retried add never reuses a nonce
        f.seek(end)
        f.truncate()
        try:
            f.write(PENDING + prefix)
            _write_segment(f, source, master, prefix, MAGIC + struct.pack(">Q", end), on_progress)
            f.flush()
            os.fsync(f.fileno())
            f.seek(end)
            f.write(SEGMENT)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.seek(end)
            f.truncate()
            raise


def change_password(vault: Path, new_password: str, password: str | None = None, code: str | None = None) -> None:
    """Re-wrap the master key with a new password. Data is not re-encrypted, so it's instant."""
    with open(vault, "r+b") as f:
        header = _read_header(f)
        master = _master(header, password, code)
        old_len = f.tell()
        header["pw"] = _wrap(new_password, master)
        new = _header_bytes(header)
        if len(new) != old_len:  # same field sizes -> same length; guard anyway so data is never overwritten
            raise VaultError("Header size changed; refusing to rewrite.")
        f.seek(0)
        f.write(new)
