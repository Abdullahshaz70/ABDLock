"""Run: uv run python tests/test_core.py"""
import os
import tempfile
from pathlib import Path

from vault.core import CHUNK, PENDING, VaultError, add, change_password, lock, unlock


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
    run_add()
    print("all core tests passed")


def run_add():
    data_dir = Path(__file__).parent / "data"
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        vault = t / "v.abd"
        vault.write_bytes((data_dir / "v1.abd").read_bytes())  # made by the version before `add` existed
        code, pw = (data_dir / "v1.code.txt").read_text().strip(), "old vault pass"
        unlock(vault, t / "v1", password=pw)
        assert (t / "v1/old/a.txt").read_text() == "from v1"

        big = t / "more"
        big.mkdir()
        (big / "big.bin").write_bytes(os.urandom(CHUNK * 2 + 5))
        (t / "one.txt").write_text("one")
        original = vault.read_bytes()
        add(big, vault, password=pw)
        first = vault.read_bytes()
        assert first.startswith(original)  # old bytes are never rewritten
        add(t / "one.txt", vault, code=code)
        both = vault.read_bytes()
        unlock(vault, t / "all", password=pw)
        assert (t / "all/old/a.txt").read_text() == "from v1"
        assert (t / "all/more/big.bin").read_bytes() == (big / "big.bin").read_bytes()
        assert (t / "all/one.txt").read_text() == "one"

        expect_fail(lambda: add(big, vault, password=pw))  # duplicate name
        expect_fail(lambda: add(t / "v1", vault, password="wrong"))
        expect_fail(lambda: add(t, vault, password=pw))  # vault inside the source
        assert vault.read_bytes() == both

        (t / "taken").mkdir()
        (t / "taken/one.txt").write_text("keep me")
        expect_fail(lambda: unlock(vault, t / "taken", password=pw))  # clash in a later segment
        assert not (t / "taken/old").exists() and (t / "taken/one.txt").read_text() == "keep me"

        def boom(_):
            raise RuntimeError("disk pulled")

        (t / "two.txt").write_text("two")
        try:
            add(t / "two.txt", vault, password=pw, on_progress=boom)
        except RuntimeError:
            pass
        assert vault.read_bytes() == both  # failed add rolled back

        # hard power cut: no rollback ran, so a half-written pending segment is left behind
        vault.write_bytes(first + PENDING + both[len(first) + len(PENDING):-30])
        unlock(vault, t / "crash", password=pw)
        assert (t / "crash/more/big.bin").exists() and not (t / "crash/one.txt").exists()
        add(t / "two.txt", vault, password=pw)  # the next add clears the leftover
        unlock(vault, t / "after", password=pw)
        assert (t / "after/two.txt").read_text() == "two"

        change_password(vault, "brand new pass", password=pw)
        unlock(vault, t / "newpw", password="brand new pass")

        for bad in (both[:-30], both + b"junk!", original + first[len(original):-30],
                    original + both[len(first):]):  # truncated, extra data, middle segment dropped
            (t / "bad.abd").write_bytes(bad)
            expect_fail(lambda: unlock(t / "bad.abd", t / "x", password=pw))


if __name__ == "__main__":
    run()
