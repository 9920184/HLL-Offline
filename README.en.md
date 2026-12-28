# HLL_Offline

**Language / 语言:** [简体中文](README.md) | English

An offline launcher package for *Hell Let Loose* that supports both the **Steam** and **Epic Games Store** versions. After placing the runtime files (UE4SS, the `HLL_Offline` mod, etc.) in the appropriate game root, **the same `HLLoffline_start.exe` can be kept anywhere**. It detects Steam/Epic on startup and lets you choose when both are installed. Accounts are never hard-coded: Steam mode reads the currently logged-in Steam account, and Epic mode uses the account currently logged in to Epic Games Launcher.

Current version: b0.2. Author: 9920184.

## What it does

- Takes over the game launch path and bypasses the EAC launch flow through `Launch_HLL.exe`
- Generates a local EOS identity from the currently logged-in Steam account in Steam mode
- Uses the current Epic Games Launcher account in Epic mode and temporarily takes over `Launch_HLL.exe` during launch
- Loads the `HLL_Offline` mod through UE4SS
- Provides an offline server list and local AI through the mod, enough for playing maps yourself and testing
- Ships as a single exe; no separate Python / Frida installation is required

## Single-file launcher

- Keep only one copy of `HLLoffline_start.exe`; there is no need to copy it into both game directories.
- At startup it scans Steam libraries and Epic installation records; if both are present, it lists them and lets you choose.
- Use `HLLoffline_start.exe --steam` or `HLLoffline_start.exe --epic` to skip the prompt and select a platform directly.
- Runtime files still belong in their respective Steam and Epic game roots; the launcher only starts the game.
- It checks the runtime files in the selected game directory and reports an error if any are missing.
- When both platforms are installed, a platform must be selected on every launch; use the flags above to skip that prompt.

## Requirements

- Windows 10 / 11
- The Steam or Epic Games Store version of *Hell Let Loose*
- The corresponding platform is logged in with the account you want to use
- Epic mode requires Epic Games Launcher to be running and logged in

## Usage

1. Download `HLL_Offline.zip` from Releases.
2. After extracting, place the `HLL\` runtime files in the game root you want to play; if you use both platforms, place a copy in both. Keep only one copy of `HLLoffline_start.exe`; it can live anywhere.
3. Run `HLLoffline_start.exe`; when both platforms are detected, choose the number at the prompt (or use `--steam` / `--epic` to select directly).
4. Do not close the launcher's black console window; it exits when the game exits.
5. When the startup splash appears, press any key or click once to continue.

## Accounts

- **Steam**: at startup it reads the current Steam login state and derives a local identity from the active account. Switch accounts and rerun; no configuration changes are needed.
- **Epic**: at startup it obtains sign-in information for the current account through Epic Games Launcher's protocol and passes it to the game. The launcher does not ask for or store passwords and does not hard-code anyone's Epic account.

Epic mode temporarily writes `Launch_HLL.exe` in the game directory and restores the official file when the game exits. Keep the `HLLoffline_start.exe` console window open until the game exits. If the console is force-closed while a backup still exists, run `HLLoffline_start.exe --restore` to restore the official `Launch_HLL.exe`.

## Package contents

| Path | Purpose |
| --- | --- |
| `HLLoffline_start.exe` | Dual-platform launcher |
| `HLL\Binaries\Win64\dwmapi.dll` | UE4SS injection proxy |
| `HLL\Binaries\Win64\ue4ss\UE4SS.dll` | UE4SS core |
| `HLL\Binaries\Win64\ue4ss\UE4SS-settings.ini` | UE4SS configuration |
| `HLL\Binaries\Win64\ue4ss\Mods\mods.txt` | Mod load list |
| `HLL\Binaries\Win64\ue4ss\Mods\HLL_Offline\Scripts\main.lua` | Mod main script |
| `HLL\Binaries\Win64\ue4ss\Mods\shared\` | UE4SS shared libraries |

The game itself is not included. Only one copy of the launcher exe needs to be kept; when using both platforms, put the `HLL\` runtime files in each game root and share the exe. In Epic mode, the official `Launch_HLL.exe` is temporarily backed up as `Launch_HLL.exe.official` during the run and restored and deleted after the game exits.

## Development

The source consists of `source/HLLoffline_start.py`, `source/HLLoffline_start.js`, `source/HLLoffline_start_epic.js`, `source/version_info.txt`, and `mod/HLL_Offline/Scripts/main.lua`. Building requires PyInstaller and Frida:

```powershell
python -m PyInstaller --noconfirm --clean --onefile --console --name HLLoffline_start --collect-all frida `
  --version-file version_info.txt `
  --add-data "HLLoffline_start.js;." --add-data "HLLoffline_start_epic.js;." HLLoffline_start.py
```

`version_info.txt` writes the exe's FileVersion / ProductVersion as `b0.2` and the author metadata (CompanyName / LegalCopyright / Author) as `9920184`. The launcher also prints `HLLoffline_start b0.2` at the start of its console output.

## Notes

- Recommended for offline / local use only; online servers and EOS online functionality are not implemented.
- EAC is bypassed, so official-server anti-cheat functionality is unavailable.
- The launcher uses injection; some antivirus products may flag it. Do not use it if you are not comfortable with that.
- Game updates may break it; back up the game directory first.
- If the game root already contains other UE4SS mods, do not blindly overwrite `dwmapi.dll` and `ue4ss`, as that will affect them.

## Uninstall

Delete the files installed by this package:

- `HLLoffline_start.exe`
- `HLL\Binaries\Win64\dwmapi.dll`
- `HLL\Binaries\Win64\ue4ss\`

If you have other UE4SS mods, do not delete the entire `ue4ss` folder; remove only the HLL_Offline-related files and the proxy.

## Changelog

### b0.2

- The launcher is now a single exe that can live anywhere and auto-detects Steam/Epic; when both are installed, choose 1/2 or use `--steam` / `--epic`.
- The launcher checks runtime files in the selected game directory and supports `--restore` for detected Epic official `Launch_HLL.exe` backups.
- EXE FileVersion / ProductVersion are `b0.2`; author metadata (CompanyName / LegalCopyright / Author) is `9920184`.
- Added an English README: [README.en.md](README.en.md).

## Credits

- [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS)
- [Frida](https://frida.re)
- [PyInstaller](https://pyinstaller.org)

Written mainly for personal offline play and testing; not guaranteed to work with every game version.
