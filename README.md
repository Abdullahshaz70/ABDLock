# ABDLock

**Turn any folder or file into one encrypted `.abd` vault.** Carry it on a USB stick with the app beside it.
Without your password or your 8 recovery words, nobody can open it: not a thief holding the USB,
not someone reading this source code, not even this tool.

![Lock a folder](docs/lock.png)

## Features

- **One file per vault.** A whole folder (file names and layout included) becomes a single `.abd` file.
- **Strong crypto.** AES-256-GCM authenticated encryption plus an Argon2id key derivation that uses 64 MiB of memory per guess.
- **Recovery words.** You get 8 words (about 103 bits), shown once. They're the only way back if you forget the password.
- **Add more later.** Put new files or folders into an existing vault; only the new data is encrypted.\n- **Instant password change.** Only the key is re-wrapped. Your data is never re-encrypted.
- **Tamper-proof.** Any changed or cut-off byte makes unlock fail; you never get corrupted data back.
- **Never overwrites.** It won't write over an existing vault or over your original folder.
- **Portable.** A single `ABDLock.exe` that needs no Python and no install. Running from a USB, it finds that stick's vaults for you.
- **Animated desktop app and a CLI** that share the same engine.

| Recovery words, shown once | Wrong password | Unlocked |
|---|---|---|
| ![Recovery words](docs/recovery.png) | ![Wrong password](docs/wrong-password.png) | ![Unlocked](docs/unlock.png) |

## Install

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.11 for you).

```
git clone https://github.com/Abdullahshaz70/ABDLock.git
cd ABDLock
uv sync
```

## Use

### Desktop app
```
uv run abdlock
```
Use **Lock** to pick a folder or file and set a password. Write down nothing: memorize the 8 recovery words, then pass the short quiz.
Use **Add** to put more into an existing vault.\nUse **Unlock** to open a vault with your password or recovery words. Use **Password** to change a vault's password.

### Command line
```
uv run vault lock   "D:\MySecrets"              # -> MySecrets.abd + 8 recovery words (shown once)
uv run vault add MySecrets.abd "D:\\NewStuff"   # add a file or folder (--recovery works too)\nuv run vault unlock MySecrets.abd               # unlock with the password
uv run vault unlock MySecrets.abd --recovery    # forgot the password: use the recovery words
uv run vault passwd MySecrets.abd --recovery    # set a new password with the recovery words
```
Options: `lock -o <vault path>`, `unlock -o <output folder>`.

### Put it on a USB stick (Windows)
```
.\build_usb.ps1 -Drive E:     # builds dist\ABDLock.exe and copies it to E:\
```
Then run `ABDLock.exe` from the stick. It detects the drive and lists the vaults on it.
To only build the `.exe`, run `.\build_usb.ps1`.

## How it works

```
.abd file = MAGIC | header length | header JSON | encrypted frames...
```
1. A random 256-bit **master key** encrypts a tar stream of your files with AES-256-GCM, in 1 MB authenticated chunks.
   Every chunk's nonce encodes its position and whether it's the last one, so reordering, dropping or truncating chunks is detected.
2. The master key is stored **twice** in the header. One copy is wrapped by a key derived (Argon2id) from your password, the other by a key derived from your recovery words. Each copy has its own random salt.
3. `add` appends a new encrypted segment with its own nonce prefix and marks it valid only after it is on disk, so an interrupted add leaves the earlier contents readable. Vaults that have been added to need this version or newer.\n4. Nothing secret lives in the tool or in plaintext in the file. Changing the password re-wraps one copy of the master key, so it's instant.
5. Unlock extracts with Python's `data` tar filter, which blocks `../` and absolute paths in a hostile vault.

## Limits (read these)

- **You can add, not remove or replace.** Names already in the vault are rejected.\n- **Rollback isn't detected.** Someone who can edit the file could strip later additions, leaving an older, valid vault.\n- **Lose both the password and the recovery words, and the data is gone forever.** That's the point.
- Locking leaves your original untouched. Delete it yourself once you've checked the vault unlocks.
- Unlocked files sit on disk in plaintext until you delete them. On SSDs and USB flash, deleted files can be forensically recoverable.
- A keylogger or malware on the PC you unlock on can capture your password. No file tool can prevent that.
- This is a personal project and has not had an independent security audit.

## Development

```
uv run python tests/test_core.py    # engine tests: round trips, wrong keys, tampering, truncation
```

| Path | What |
|---|---|
| `src/vault/core.py` | Vault format and crypto: `lock`, `add`, `unlock`, `change_password` |
| `src/vault/cli.py` | `vault` command line |
| `src/vault/gui.py` | `abdlock` desktop app (customtkinter, animations on Tk's `after` loop) |
| `src/vault/wordlist.py` | Recovery-word list |
| `build_usb.ps1` | PyInstaller one-file build, optional copy to a USB drive |
