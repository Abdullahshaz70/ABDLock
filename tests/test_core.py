"""Run: uv run python tests/test_core.py"""
import os
import tempfile
from pathlib import Path

from vault.core import CHUNK, VaultError, change_password, lock, unlock


def expect_fail(fn):
    try:
        fn()
    except VaultError:
        return
    raise AssertionError("expected VaultError")


def run():
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        src = t / "secret"
        (src / "sub").mkdir(parents=True)
        (src / "a.txt").write_text("hello")
        (src / "sub" / "big.bin").write_bytes(os.urandom(CHUNK * 2 + 123))  # spans several frames
        vault = t / "secret.abd"

        code = lock(src, vault, "correct horse")
        assert b"hello" not in vault.read_bytes() and b"a.txt" not in vault.read_bytes()  # names are encrypted too

        unlock(vault, t / "out1", password="correct horse")
        assert (t / "out1/secret/a.txt").read_text() == "hello"
        assert (t / "out1/secret/sub/big.bin").read_bytes() == (src / "sub/big.bin").read_bytes()

        expect_fail(lambda: unlock(vault, t / "x", password="wrong"))
        unlock(vault, t / "out2", code="  " + code.upper().replace(" ", ", ") + " ")  # sloppy typing ok
        assert len(code.split()) == 8
        expect_fail(lambda: unlock(vault, t / "x", code="abacus " * 8))  # valid words, wrong code
        expect_fail(lambda: unlock(vault, t / "x", code="notaword " * 8))  # typo is caught

        change_password(vault, "new pass 123", code=code)  # forgot password -> reset via recovery code
        expect_fail(lambda: unlock(vault, t / "x", password="correct horse"))
        unlock(vault, t / "out3", password="new pass 123")

        data = bytearray(vault.read_bytes())
        data[-50] ^= 1
        (t / "tampered.abd").write_bytes(data)
        expect_fail(lambda: unlock(t / "tampered.abd", t / "x", password="new pass 123"))

        (t / "cut.abd").write_bytes(vault.read_bytes()[:-100])
        expect_fail(lambda: unlock(t / "cut.abd", t / "x", password="new pass 123"))

        expect_fail(lambda: lock(src, vault, "pw"))  # never overwrite an existing vault
        expect_fail(lambda: unlock(vault, t, password="new pass 123"))  # t/secret exists: never overwrite

        seen = []
        unlock(vault, t / "out4", password="new pass 123", on_progress=seen.append)
        assert seen and abs(seen[-1] - 1.0) < 1e-9
    print("all core tests passed")


if __name__ == "__main__":
    run()
