# ABDLock

**Turn any folder or file into one encrypted `.abd` vault.** Carry it on a USB stick with the app beside it.
Opening it takes your password or your 8 recovery words. Neither is stored in the app or readable from the source code.

![Lock a folder](docs/lock.png)

- [Run it from a USB stick](#run-it-from-a-usb-stick-windows)
- [Run it from source](#run-it-from-source)
- [Command line](#command-line)
- [Staying safe](#staying-safe)
- [Limits](#limits-read-these)
- [Troubleshooting](#troubleshooting)
- [How it works](#how-it-works)
- [Development](#development)

## Features

- **One file per vault.** A whole folder, including file names and layout, becomes a single `.abd` file.
- **Add more later.** Put new files or folders into an existing vault. Only the new data is encrypted.
- **Standard crypto.** AES-256-GCM authenticated encryption, and Argon2id key derivation using 64 MiB of memory per guess.
- **Recovery words.** 8 words (about 103 bits), shown once, for when you forget the password.
- **Instant password change.** Only the key is re-wrapped. Your data is not re-encrypted.
- **Damage detection.** Unlock fails on altered or cut-off data (one exception under [Limits](#limits-read-these)).
- **No overwriting.** It won't write over an existing vault or over files already in the output folder.
- **Portable.** A single `ABDLock.exe` that needs no Python and no install.
- **Desktop app and command line** sharing the same engine.

| Recovery words, shown once | Wrong password | Unlocked |
|---|---|---|
| ![Recovery words](docs/recovery.png) | ![Wrong password](docs/wrong-password.png) | ![Unlocked](docs/unlock.png) |

## Run it from a USB stick (Windows)

### 1. Set up the build PC (once)

Install [Git](https://git-scm.com/download/win) and [uv](https://docs.astral.sh/uv/), then in PowerShell:

```powershell
git clone https://github.com/Abdullahshaz70/ABDLock.git
cd ABDLock
uv sync
```

### 2. Build and copy to the stick

Find your stick's drive letter in File Explorer, then (replace `E:`):

```powershell
powershell -ExecutionPolicy Bypass -File .\build_usb.ps1 -Drive E:
```

This builds `dist\ABDLock.exe` and copies it to `E:\ABDLock.exe`.
Leave off `-Drive E:` to only build it. Run the same command again to update the copy on the stick.

### 3. Use it

Double-click `ABDLock.exe` on the stick. No install or Python is needed on that PC.

| To | Do this |
|---|---|
| **Make a vault** | **Lock** → pick a folder or file → set a password → memorize the 8 words → pass the quiz. The vault is saved **next to the original**, so move the `.abd` to the stick afterwards. |
| **Add to a vault** | **Add** → pick the vault → pick what to add → enter the password or recovery words. |
| **Open a vault** | **Unlock** → click the vault under "On this USB" (or browse) → enter the password or recovery words. |
| **Change the password** | **Password** → pick the vault → enter the current password or recovery words → set the new one. |

> **Unlock writes the decrypted files into the same folder as the vault.** If the vault is on the stick,
> readable copies land on the stick. To open it elsewhere, copy the `.abd` to the PC first, or use
> `vault unlock -o` from the [command line](#command-line).

After locking or adding, check that the vault unlocks, then delete the originals yourself.

## Run it from source

```powershell
uv run abdlock
```

## Command line

Run these in the `ABDLock` folder. Replace the paths with yours.

```powershell
uv run vault lock   "D:\MySecrets" -o E:\MySecrets.abd    # make a vault; prints the 8 recovery words once
uv run vault add    E:\MySecrets.abd "D:\NewStuff"        # add a file or folder
uv run vault unlock E:\MySecrets.abd -o D:\Opened         # decrypt into D:\Opened
uv run vault passwd E:\MySecrets.abd                      # change the password
```

Forgot the password? Add `--recovery` to `add`, `unlock` or `passwd` to use the recovery words.
Without `-o`, `lock` saves next to the source and `unlock` writes next to the vault.

The stick's `ABDLock.exe` is the desktop app only. The command line needs the source and `uv`.

## Staying safe

- **Use a long password:** 4 or 5 random words, or 16+ random characters. The app accepts 8, but a short password can be guessed by someone who copies the file.
- **Keep the recovery words secret.** They open the vault on their own.
- **Keep a second copy of the vault.** Encryption doesn't protect against a lost, broken or wiped stick.
- **Only unlock on a PC you trust.** A keylogger or malware can capture your password.
- **Keep a trusted copy of `ABDLock.exe`.** Someone with your stick could replace it with a fake.
- **Eject the stick safely**, especially after adding to a vault.

## Limits (read these)

- **Lose both the password and the recovery words, and the data is gone.** Nothing can recover it.
- **You can add, but not remove or replace.** A name already in the vault is rejected.
- **Removed additions aren't detected.** Someone who can edit the file could strip later additions, leaving an older, valid vault.
- **A password change doesn't reach old copies.** A copy made earlier still opens with the old password.
- Unlocked and original files are plaintext on disk. On SSDs and USB flash, deleted files may be recoverable.
- This is a personal project and has **not had an independent security audit**.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Already exists, refusing to overwrite" | A vault with that name is there. Rename or move it. |
| "... already exists. Move it or pick another output folder." | The files were unlocked there before. Move them, or use `-o`. |
| "Unexpected data after end of vault" on a vault you added to | The `ABDLock.exe` is older than the vault. Rebuild it (step 2). |
| Vaults aren't listed under "On this USB" | Only drives Windows marks as removable are scanned, one folder deep, 12 vaults at most. Use the browse button. |
| Writing a vault over 4 GB fails | The stick is FAT32. Use an exFAT or NTFS stick. |
| Windows warns about an unknown publisher | The `.exe` you build is unsigned. Choose *More info → Run anyway* only for a copy you built yourself. |

## How it works

```
.abd file = MAGIC | header length | header JSON | encrypted frames... [ added segments... ]
```

1. A random 256-bit **master key** encrypts a tar stream of your files with AES-256-GCM, in 1 MB authenticated chunks.
   Every chunk's nonce encodes its position and whether it's the last one, so reordering, dropping or truncating chunks is detected.
2. The master key is stored **twice** in the header: one copy wrapped by a key derived (Argon2id) from your password, the other by a key derived from your recovery words. Each has its own random salt.
3. `add` appends a new encrypted segment with its own nonce prefix, and marks it valid only after it is on disk, so an interrupted add leaves the earlier contents readable.
4. Changing the password re-wraps one copy of the master key.
5. Unlock extracts with Python's `data` tar filter, which blocks `../` and absolute paths in a hostile vault.

## Development

```powershell
uv run python tests/test_core.py
```

The tests cover round trips, wrong keys, tampering, truncation, adding, interrupted adds, and opening a vault
made by the previous version (`tests/data/v1.abd`).

| Path | What |
|---|---|
| `src/vault/core.py` | Vault format and crypto: `lock`, `add`, `unlock`, `change_password` |
| `src/vault/cli.py` | `vault` command line |
| `src/vault/gui.py` | `abdlock` desktop app (customtkinter) |
| `src/vault/wordlist.py` | Recovery-word list |
| `build_usb.ps1` | PyInstaller one-file build, optional copy to a USB drive |
