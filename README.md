# Switch Pack Manager

[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-blue)](https://github.com/uzmcoco-git/switch-pack-manager)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](https://www.python.org/)
[![Status](https://img.shields.io/badge/status-pre--release-orange)](CHANGELOG.md)

[English](README.md) | [Türkçe](README.tr.md)

A graphical Nintendo Switch homebrew pack builder, editor and SD-card manager for Linux and macOS. This is a platform adaptation of [sthetix/HATSKitPro 2.0.2](https://github.com/sthetix/HATSKitPro), not a new upstream project. The original four-tab workflow and component definitions are retained.

## Features

| Tab | Purpose |
| --- | --- |
| Pack Builder | Choose components and named presets; inspect available versions, pin a manual version, build a ZIP with a component manifest. |
| Component Editor | Manage GitHub/direct download sources, asset patterns, processing steps and per-component extra files. |
| Manager | Download available HATS packs, select a mounted SD card, install after validation and local backup, list/remove/restore components and restore a saved backup. |
| Extra Config | Manage the existing sysMMC connectivity choices, Hekate boot entries and USB 3.0 settings; save a backup before changes. |

All 35 component definitions and component-owned extra files are retained. Legacy single-asset definitions are migrated to the canonical list without replacing local choices. The unused Windows packaging launcher and legacy global skeleton ZIP editor/fallback have been removed. The catalog is copied into a user-owned data directory; editing it does not modify the checkout.

The firmware section is retained but uses the same verified downloader. Firmware is saved in a separate folder and is never automatically installed as a pack. The app contains no Nintendo firmware; use only authorized software and resources.

## Requirements

- Linux or macOS with Python 3.11+ and Tk support.
- A desktop graphical session and Internet access for component downloads.
- A writable, removable FAT32/exFAT SD card at its mount root for installation; ambiguous, system and unsupported mounts are refused. No root/sudo is used by the app.
- Space on the host computer for staged downloads and backups.
- Optional OS credential vault (macOS Keychain or Linux Secret Service/KWallet).

Python dependencies are defined in [requirements.txt](requirements.txt). Windows, .NET, PowerShell and executable installers are not supported.

## Installation

Install Python and Tk via your OS package manager if missing. Example commands (review package names for your distro):

```bash
# Fedora
sudo dnf install python3 python3-tkinter

# Debian / Ubuntu
sudo apt install python3 python3-venv python3-tk

# macOS, with Homebrew
brew install python python-tk
```

Then clone or extract the source and run the launcher:

```bash
git clone https://github.com/uzmcoco-git/switch-pack-manager.git
cd switch-pack-manager
chmod +x launch.sh
./launch.sh
```

The launcher creates a per-user virtual environment, installs the pinned requirements, and starts the GUI. Select English or Turkish under Settings → Language and restart the app. Technical logs, component identifiers and source metadata remain in their original form. It installs no system packages. If using a nondefault interpreter, set `PYTHON=/path/to/python3` before launching.

To migrate an existing local HATSKitPro setup, keep a separate copy of `components.json`, `presets.json` and `assets/component_extras/`, then copy these into the new user data directory after the first launch. Component extra source paths must be relative to their component folders. Do not copy any plaintext PAT from the old `config.json`. A custom legacy skeleton must first be migrated to component extras.

## Usage

1. **Pack Builder:** choose components or load a preset, optionally fetch versions or pin a component version, and choose where to save a new ZIP. Existing output files are not silently overwritten.
2. **Component Editor:** edit the component catalog, select release assets and processing steps, and add component-owned configuration/resource files. Use the user data directory to import existing custom extras manually.
3. **Manager:** browse to the **mount root** of your SD card (for example, `/run/media/USER/CARD` on Fedora or `/Volumes/CARD` on macOS). Select a valid local pack ZIP and review the installation confirmation. Installation stages and checks the archive, then backs up affected files before writing. The Manager can make a manual managed-file backup, move components to Trash and restore their actual backed-up files.
4. **Extra Config:** select your card, review settings and confirm the exact destination. A backup is created before changing configuration. The app cannot guarantee console safety or prevent online-service bans.

### What is new in v0.2.1 (candidate)

- Scan Repo displays the latest published release, date and safe asset filenames. Select files to add; existing fields and processing steps are preserved. No asset is downloaded by scanning.
- Shared category ordering in the builder, editor and local catalog. Saving, deletion, version checks and catalog updates preserve unrelated data; unsaved edits prompt for Save / Discard / Cancel.
- Separate available release information from successfully downloaded asset provenance. Validated builds record actual release tags (unknown for unattested direct URLs), asset filenames, sizes, SHA-256 and verification status in the local catalog and root `manifest.json`.
- The validated ZIP also includes `component_version.txt` with the readable package and component version report. Legacy `HATS_VERSION.txt` remains supported by backup/install cleanup.
- All twelve processing actions validate fields and pack-relative targets; missing required matches or conflicting destinations stop the build. An absent optional `delete_file` match is harmless. Four new actions support renaming on copy, folder copying, moving and archive exclusions.

### What is new in v0.2.0

- Built-in **Minimal**, **Standard** and **Custom** profiles; user profiles are not overwritten.
- File → Review Catalog Updates shows changed definitions and lets you select additions/replacements. Unselected entries and custom extras remain intact.
- Manager → Compare / Preview is read-only: inspect the removable device, capacity, component versions, added/changed/unchanged/removed files, conflicts and backup space. Changed inputs are checked again before writing.
- Shared download engine with cancellation, integrity checking, verified cache reuse and a confirmed cache-only cleanup under Settings → Download Cache. Firmware downloads remain separately stored, not selected as HATS packs.
- Operation History stores bounded local action, status, timestamp and count, not tokens, card identifiers or private paths.
- Help → Check for App Updates checks the official project releases including previews; never automatically installs updates.

### Asset processing steps

The processing engine supports `unzip_to_root`, `unzip_to_path`, `unzip_subfolder_to_path` (including wildcard subfolder selection), `copy_file`, `copy_file_to_auto_folder`, `find_and_rename`, `find_and_copy`, `delete_file`, `copy_file_as`, `copy_folder`, `move_path` and `exclude_files`. Paths are pack-relative; absolute paths, traversal, symbolic links, conflicting archive names and oversized archives are rejected.

- `copy_file_as`: downloaded asset → `target_path` directory and `target_filename` new filename.
- `copy_folder`: existing staged `source_path` folder → exact destination `target_path`, retaining its internal tree.
- `move_path`: existing staged file/folder → exact new path; an existing destination is refused.
- `exclude_files`: `path` is an archive-relative glob. It applies before all extraction/copy-from-archive steps of that asset, regardless of step position, and does not delete files from earlier assets.


### User data and security

- Linux: `${XDG_DATA_HOME:-$HOME/.local/share}/SwitchPackManager`
- macOS: `~/Library/Application Support/SwitchPackManager`
- Settings, presets, catalog and extra files live there, along with `downloads/`, `cache/`, `operation-history.json`, `backups/` and `venv/`.
- GitHub PATs are optional, session-only by default. If a supported native credential vault is available, explicitly opt in to storing the token there. No new plaintext PAT is written to JSON.
- ZIP/7z entries are checked before extraction; GitHub asset size and SHA-256 are checked when the API supplies them. Direct sources without a published checksum are not cryptographically verified.
- The app refuses system/home roots and ordinary directories for SD writes; validates the selected mounted card, protects Nintendo and emuMMC data, and uses off-card backups. It is not a full SD-card imaging tool.
- Backup identity is stored in a small marker on the card. Restore requires that same card identity. Old Trash entries without a real backup cannot restore actual files.
- A power loss, failing storage, or removal of the card can still interrupt operations. Keep an independent backup of important data.

## Testing

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

See [TESTING.md](TESTING.md) and [TEST_RESULTS.md](TEST_RESULTS.md). Physical Linux/macOS desktop and SD-card tests are pending; this is a candidate, not a stable release.

## Development

- [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)
- [Original upstream release notes](UPSTREAM_RELEASE_NOTES.md)

## Attribution and licensing

Sincere thanks to **[sthetix](https://github.com/sthetix)**, the original creator and maintainer of [HATSKitPro](https://github.com/sthetix/HATSKitPro), for the original application, its component system and work for the Nintendo Switch homebrew community. This fork adapts the existing application for Linux and macOS; it does not claim authorship of the original code or third-party components.

The original repository does not provide an explicit open-source license. Its README states educational and personal use. We preserve that notice and the original attribution; no independent MIT/GPL license or redistribution rights are claimed. Respect the licenses of all included and downloaded components. Obtain appropriate permission before distributing modified software or third-party assets beyond what applicable terms permit.

The original developer's support link: [Buy sthetix a coffee](https://www.buymeacoffee.com/sthetixofficial).

This project is intended for homebrew and legally obtained software. Nintendo is not affiliated with this project. Users are responsible for lawful use and for backing up their data.
