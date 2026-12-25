import argparse
import getpass
import sys
from pathlib import Path

from vault.core import VaultError, add, change_password, lock, unlock


def _new_password() -> str:
    pw = getpass.getpass("New password: ")
    if len(pw) < 8:
        sys.exit("Password must be at least 8 characters.")
    if pw != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return pw


def _secret(args) -> dict:
    if args.recovery:
        return {"code": getpass.getpass("Recovery words (8, any spacing): ")}
    return {"password": getpass.getpass("Password: ")}


def main() -> None:
    p = argparse.ArgumentParser(prog="vault", description="ABDLock: encrypt a file or folder into a .abd vault.")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("lock", help="encrypt a file or folder")
    a.add_argument("source", type=Path)
    a.add_argument("-o", "--out", type=Path, help="vault path (default: <source>.abd)")
    for name, help_ in [("unlock", "decrypt a vault"), ("passwd", "change a vault's password"),
                        ("add", "add a file or folder to a vault")]:
        b = sub.add_parser(name, help=help_)
        b.add_argument("vault", type=Path)
        b.add_argument("--recovery", action="store_true", help="use the recovery code instead of the password")
        if name == "unlock":
            b.add_argument("-o", "--out", type=Path, help="output folder (default: next to the vault)")
        if name == "add":
            b.add_argument("source", type=Path)
    args = p.parse_args()

    try:
        if args.cmd == "lock":
            out = args.out or args.source.with_name(args.source.name + ".abd")
            code = lock(args.source, out, _new_password())
            print(f"\nLocked -> {out}\n")
            print("RECOVERY WORDS (shown once, memorize them; the only way back if you forget the password):\n")
            for i, w in enumerate(code.split(), 1):
                print(f"    {i}. {w}")
            print()
            print("The original is untouched. Delete it yourself once you've checked the vault unlocks.")
        elif args.cmd == "unlock":
            out = args.out or args.vault.parent
            unlock(args.vault, out, **_secret(args))
            print(f"Unlocked into {out}")
        elif args.cmd == "add":
            add(args.source, args.vault, **_secret(args))
            print(f"Added {args.source} -> {args.vault}")
        else:
            secret = _secret(args)
            change_password(args.vault, _new_password(), **secret)
            print("Password changed.")
    except VaultError as e:
        sys.exit(f"Error: {e}")
