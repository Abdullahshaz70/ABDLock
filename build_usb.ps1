# Builds a single portable ABDLock.exe (no install, no Python needed) and optionally copies it to a USB drive.
# Usage:  .\build_usb.ps1            -> dist\ABDLock.exe
#         .\build_usb.ps1 -Drive E:  -> also copies to E:\ABDLock.exe
param([string]$Drive)

uv run --with pyinstaller pyinstaller --noconfirm --clean --onefile --windowed --name ABDLock `
    --paths src --collect-data customtkinter src/vault/gui.py
if ($LASTEXITCODE -ne 0) { throw "Build failed" }
if ($Drive) {
    Copy-Item dist\ABDLock.exe "$($Drive.TrimEnd('\'))\ABDLock.exe" -Force -ErrorAction Stop
    Write-Host "Copied to $Drive\ABDLock.exe"
}
Write-Host "Built dist\ABDLock.exe"
