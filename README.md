# GTA Classic 3D Acceleration

Play the original **Grand Theft Auto**, **GTA London 1969** and **GTA London 1961** on Windows 95/98 with **3dfx Glide, Direct3D or DirectDraw**. Keep the Windows games' DirectPlay networking, choose a smoother frame rate and play your own CD tracks from the hard disk.

The point of this project is to modify the original executables so they work well on period correct PCs - whilst DirectDraw acceleration is not expected to be any faster than the original MGL renderer in Windows, however on a P120 with 16MB RAM and a Voodoo1 4MB, the game runs much faster than the original code and can even reach 60fps.

[**Download the Windows 95/98 patcher**](https://github.com/richb93/GTA-classic-3d-acceleration/releases/download/M19/GTAPATCH.ZIP) · [**Download the Python patcher**](https://github.com/richb93/GTA-classic-3d-acceleration/releases/download/M19/GTA-Python-M19.zip) · [Release notes and checksums](https://github.com/richb93/GTA-classic-3d-acceleration/releases/latest)

You need an installed copy of each game you want to patch and its [supported retail Windows executable](BUILD.md#supported-executables). Both patchers leave your originals intact and create the same new EXEs. No game files, drivers or music are included.

## What's included

- **A native Windows 95/98 patcher.** Double-click to browse, drop up to three originals onto `GTAPATCH.EXE`, or run it from a Windows command prompt. A separate Python patcher works on modern computers.
- **3dfx acceleration under Windows.** Use the Windows Glide 2 driver and a compatible Voodoo card while retaining the Windows game engine and networking.
- **Direct3D hardware acceleration.** A DirectX 6 renderer supports compatible 3D cards, including cards without Glide.
- **DirectDraw software rendering.** Play on a 2D card. At the original frame rate the game can use its fast fixed-point drawing routines for walls, roofs and sprites.
- **Renderer optimisations for older PCs.** Reuse textures, reduce HUD copying and size working buffers to the selected resolution. Video memory and driver support determine which modes are available.
- **Smoother single-player motion.** Render at 30 FPS, 60 FPS or uncapped while the game logic stays at its original speed. Network games keep their native timing.
- **Hard disk music.** The game detects a complete set of WAV tracks automatically. Windows Audio Compression Manager (ACM) handles compressed audio, including IMA ADPCM, a practical choice for slower Pentiums with limited disk space.
- **Display and input fixes.** Switch renderers in Options, toggle VSync independently, return to the desktop with Alt+Tab and see DirectPlay connection dialogs. Menu animations have their own timing.
- **One EXE per game.** Each includes all three renderers and remembers its own settings. The patch replaces the MGL display path. No extra renderer DLLs need to go into the game folder.

## Install

Back up your game folder and player profiles first. Close the games and choose **one** patcher.

| Game | Typical original Windows file | New game |
| --- | --- | --- |
| Grand Theft Auto (1997) | `GRAND THEFT AUTO.EXE` | `GTA.EXE` |
| London 1969 | `GTA_UK.EXE` | `GTAL69.EXE` |
| London 1961 | `GTA_61.EXE` | `GTAL61.EXE` |

The patchers identify files by SHA-256. Renamed originals work. DOS executables, previously modified files and other revisions are rejected.

### On Windows 95/98

1. Extract `GTAPATCH.ZIP` to the hard disk. Only `GTAPATCH.EXE` is needed.
2. Double-click it and select the originals, or drag them onto its icon. The patcher writes each verified result beside its original. If the destination exists, move it aside or use a fresh writable folder.
3. Put the new EXEs in the installation's `GTAWIN` folder and launch them there. Keep the original game libraries and data. Both London games use `GTADATA\UK` and its `AUDIO` subfolder.

From a Windows command prompt you can also run the following. Omit any games you don't own.

```bat
GTAPATCH "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE
```

See [Windows patcher instructions](PATCH.TXT) for quiet mode, return codes and troubleshooting.

### On a modern PC or Mac

Extract the Python download, open a terminal in the extracted folder and use Python 3.10 or later. No compiler or additional packages are required.

```sh
python3 -B src/make_games.py "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE new-games
```

Use `py -3` in place of `python3` on Windows if needed. Supply one to three paths in any order, then the name of a **new** output directory. Copy the resulting EXEs to `GTAWIN` on the Windows machine.

## Choose a renderer

On first launch, the game tries **3dfx Glide → Direct3D → DirectDraw** and saves the first working choice. An existing preference takes priority. Change it under **Options → Renderer**. Press Enter to apply or Esc to cancel. Unavailable options are marked in the menu.

| Renderer | What you need |
| --- | --- |
| 3dfx Glide | Compatible 3dfx board and its 32-bit Windows `GLIDE2X.DLL` driver |
| Direct3D | DirectX 6 or later and a compatible hardware 3D driver |
| DirectDraw | DirectX 6 or later and a 16-bit display mode at 640×480 |

For a slower PC, start at 640×480 with the original frame rate. A Pentium 120 with 16 MB of RAM and a 4 MB Voodoo Graphics card has also run the Glide renderer at 800×600 in 86Box. Performance varies with the scene and camera zoom.

## In-game controls

| Key | Action |
| --- | --- |
| **F8** | Cycle Original → 30 FPS → 60 FPS → Uncapped in single player |
| **F11** | Select a gameplay resolution from 512×384, 640×480, 800×600 and experimental 1024×768, where supported |
| **Shift+F11** | Toggle gameplay VSync, also available under Renderer in Options |
| **C** | Show or hide the FPS counter and game statistics with [debug mode enabled](GAME.TXT) |

The original simulation runs at about 23⅓ updates per second. Higher F8 settings draw intermediate positions for scenery and actors between updates. Driving and game events keep their original pace. Interpolation costs some CPU time and can add up to one game update of visual delay.

Menus and intros stay at 640×480. Menu animations target 25 redraws per second. Gameplay VSync defaults to off. Some drivers still synchronise frames, particularly older Direct3D drivers.

## Play music from the hard disk

Create the music folder beside `GTAWIN` and `GTADATA`. For an installation under `C:\GTA`, use the following layout.

| Game | Folder | Files, inclusive |
| --- | --- | --- |
| GTA | `C:\GTA\GTAMUSIC` | `Track02.wav` through `Track11.wav` |
| Both London expansions | `C:\GTA\GTALMUSIC` | `Track02.wav` through `Track16.wav` |

Track 01 is the data track. Use your own audio tracks in CD order. Both London games share the same music. Keep Windows long filenames enabled for `GTALMUSIC`.

- **PCM WAV** at 44.1 kHz, 16-bit stereo gives CD-quality playback without a decompression codec.
- **IMA ADPCM WAV** at 44.1 kHz stereo uses roughly a quarter of the disk space. Install the Windows IMA ADPCM ACM codec on the gaming PC.

The game checks the whole set at launch. If a track is missing or fails the header check, it selects CD audio for that session. It never switches sources mid-game. A missing codec can leave a compressed track silent. With no playable music source, you can still play with sound effects.

## Settings and support

Each game saves its own `.INI` beside the EXE. To diagnose a problem, set `LogFile=1` under `[General]`, restart the game and check the matching `.LOG`. Logging defaults to off.

The Windows patcher was exercised with simulated Win32 calls. A live Windows 95/98 test of the patcher is still pending. When [reporting an issue](https://github.com/richb93/GTA-classic-3d-acceleration/issues), include the game, Windows version, card, driver, renderer and resolution. Please keep game binaries, music and saved profiles out of reports.

[Game guide](GAME.TXT) · [Build instructions and supported hashes](BUILD.md) · [Test coverage and limitations](TESTS.TXT)

This is an unofficial community project. The original games and their assets remain the property of their respective rights holders.
