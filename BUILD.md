# M19 patchers for the M18 Windows games

For Windows 95/98 get GTAPATCH.EXE from the [release](https://github.com/richb93/GTA-classic-3d-acceleration/releases/latest) or build it below. See [the Windows instructions](PATCH.TXT). On a modern computer use the Python commands below. Both methods accept the same three retail builds and produce the same M18 game files. The kit contains no game executables. See GAME.TXT for game setup.

## Build from an installed copy

Use Python 3.10 or later with assertions enabled. In the root of the repository or extracted Python kit, run the following with one, two or three supported Windows executables. Choose an output folder that does not already exist.

    python3 -B src/make_games.py "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE new-games

The patcher identifies the input by SHA-256, accepts any order and checks the result against RUNTIME.SHA. Copy each generated EXE to the installed GTAWIN folder. The script never writes to the input files.

## Supported executables

Use the original, unmodified Windows releases. The names can vary. Each file must match one of these SHA-256 hashes.

    GTA retail    d8716e7fe00bd0f64e353bfff76343753380c4d67105b209abee7170686225c1
    GTA_UK.EXE    1fa3934f330b0097a0cb8160e3968d78e93cb4a808703ad4854bdb1f87bae39a
    GTA_61.EXE    549020e49aad17d1ef26bc5766a8374503c5a5936251b793bf8be2a1d90700c5

The original GTA engine has a built-in setting that lets the game start without a CD. The patch changes that setting and preserves the original music and vehicle logic. The two London builds have separate menu hooks. CD playback remains available in all three games.

## Build GTAPATCH.EXE from source

Use a POSIX shell, Python 3.10+ and LLVM-MinGW with i686 Clang and windres available. The build script uses the verified Python builder to construct all three target images in memory. All three originals are needed in the order below to create the combined patcher. A normal patching run needs only the original for the game being patched.

    export CC=i686-w64-mingw32-clang
    sh src/winpatch/build.sh "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE GTAPATCH.EXE

Set WINDRES to the absolute path to i686-w64-mingw32-windres if it is outside the compiler directory. PYTHON can select a different Python 3 executable. With the release toolchain the new file should match the patcher in the Windows ZIP byte for byte. Choose a fresh output path.

The generator verifies both input and target hashes, builds compact copy instructions and checks that decoding them recovers each target. The resulting program contains three patch streams. Each can copy ranges of its original, insert new bytes, copy earlier output or skip zero-filled memory. The decoder bounds each operation. The program uses the size to select a candidate, then checks the complete source SHA-256. Original handles are read-only. Only a newly created temporary file is opened for writing. The patcher verifies its SHA-256 after reading it back, then renames it without replacement. Batch runs process one game at a time. The largest input and output pair occupies 2,335,744 bytes before page rounding.

## Recompile the game runtimes from source

The supplied build used a POSIX shell, Python 3, LLVM-MinGW 20261202 and Clang 23.1.7. Put the compiler on PATH or set CC to its absolute pathname. Pass the three game files in the order shown here.

    export CC=i686-w64-mingw32-clang
    python3 -B src/rebuild.py "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE new-rebuild

The build checks select.s against the embedded byte array, compiles one combined renderer per game in a temporary folder and links them into three EXEs. It copies the completed set into new-rebuild and reports differences from the release manifest. A different compiler can change binary hashes. Investigate differences before adopting a new build. The renderer objects target x86 Windows subsystem 4.0, x87 and i486 instructions, with no C runtime dependency.

## How the EXEs are linked

The fast patcher uses the compiler output in src/renderers.zip. The full rebuild compiles the same inputs from source. PE is the intermediate format for named functions and relocation information. The intermediate files are used only by the build tools. No renderer DLL installation or extraction takes place on the Windows game machine.

The stock game image goes through the supported patch and compaction steps. M18 retains the original software drawing loops and their 1,526 fixups. Two immediate operands in each Options handler change the cursor wrap limit from five to seven. The existing adjustment dispatch tables already test the bound. The additional rows use the stock drawing function, font and animated key. No extra call sites are needed.

The linker in src/embed.py maps one freestanding x86 runtime into each game. Absolute references use the normal PE HIGHLOW relocation records. The read-only executable .video section contains code and constants. The writable, non-executable .vstate holds about 1.14 MiB of zero-fill including the shared game and rendering state. Compared with M16 the EXEs grow by 512 bytes for GTA and 1 KiB each for London. These are PE sizes. Windows driver memory and working set usage depend on the machine. Existing game virtual addresses stay the same.

## Startup and live switching

The entry routine in src/select.s finds the EXE-adjacent INI, imports any matching legacy file if needed, and reads [General] LogFile and [Video] Renderer. It passes the absolute path, log flag and renderer ID in one record to the embedded code. The renderer field is zero for automatic selection, 1 for Glide, 2 for Direct3D and 4 for DirectDraw. The selector binds the existing 50 or 53 hooks, restores registers and flags and transfers to the original entry. The game retains the eight original libraries in its PE imports.

FxInit creates one window. src/glide/base/glide16.inc resolves the 24 Windows Glide exports and checks the board count. src/d3d/base/devices.inc checks DirectDraw 4 and enumerates Direct3D 3 HAL devices and secondary boards. The probes release their objects before exclusive mode. The first eligible driver gets a real 640x480 open, clear, mapping check and swap. A failed candidate is closed and dropped from this session's available choices. A working automatic choice is written only after that first presentation. Existing preferences survive temporary fallback.

The Options code in src/d3d/base/music_menu.inc queues a change on Enter. The outer front-end dispatcher applies it after drawing and any display locks have finished. Temporary focus loss or recovery can postpone the handoff to a later menu frame. The renderer switch keeps the native window, menu RAM, keyboard, music and networking state, resets display resources and rebuilds the two F11 tables from the full catalogue. The requested driver must present the existing menu successfully before the setting changes. If the switch fails the previous driver is reopened first.

## Gameplay VSync

The shared window code in src/d3d/base/display.inc checks the held Shift keys on the F11 press. The normal window repeat filter runs first. The shortcut queues one private event outside the nine-bit native scan code range. FxKey consumes it locally before any game controls can be packed for multiplayer. The Shift key itself follows the normal path. Only the game input loop updates the HUD. No window callback writes the INI. Both the hotkey and Options use the same setter. A missing or invalid VSync value is Off. Only the exact profile value 1 requests On.

Both the ordinary frame in renderer.c and each interpolated frame in present.inc use the same setting. Presentation of the intro, menus and initial display check always requests sync. Glide calls grBufferSwap with interval 0 or 1. The DirectX renderers pass DDFLIP_WAIT and request DDFLIP_NOVSYNC for Off. If a driver refuses that flag the existing recovery path retries without it and remembers the limitation until the next display open.

For a single primary DirectDraw page there is no Flip. When On, the code calls WaitForVerticalBlank with DDWAITVB_BLOCKBEGIN before locking that page. Surface loss uses the existing recovery path. Other wait failures disable further waits until the next display open. The time to copy the page can exceed the blanking interval.

## Settings and logging

The EXE name supplies the INI and LOG stems. Only the profile value 1 enables logging. A missing or empty flag is initialised to 0. The first successful log open starts a fresh file, and any later open within the same process appends. Failure to open disables retries for the session. A read-only install can still switch renderers. On-disk settings remain unchanged when writes fail.

## DirectDraw changes

* Original timing and multiplayer use the stock software loops with the game's original palette, row table and tile atlas where applicable. The destination is a resolution-sized RGB565 image in system memory, with checked edge regions. The original display subsystem stays retired. Screen presentation, network transitions, music and menus retain the M13 features.
* The fallback for special inputs and the interpolated path use the revised software renderer in src/ddraw. Tile conversion now goes straight from palette indices to cached pixels. The cache is requested lazily and freed on display teardown or return to the menu. The 1 MiB cache has a 512 KiB fallback.
* Mirrored, turned and straight rectangles have dedicated draw loops. Wall spans use reciprocal-depth interpolation. RGB555 display copies use a packed converter. A video-memory error creating a flipping chain triggers a retry with a single lockable primary page in DirectDraw only.

## Reproduce the checks

Install Unicorn 2.1.4 in a Python environment on the development machine. Run from the repository root, with CC set as above for the two isolated C probes.

Build GTAPATCH.EXE as described above or extract it into the repository root. Generate the three game files in a fresh gtawin directory first. The following tests use those images. The native test runs the compiled patcher with simulated Win32 calls.

    python3 -B src/make_games.py "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE gtawin
    python3 -B tests/test_winpatch.py "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE
    python3 -B tests/test_disc.py
    python3 -B tests/test_select.py
    python3 -B tests/glide/verify_glide.py
    python3 -B tests/d3d/verify_dx.py
    python3 -B tests/d3d/verify_native.py
    python3 -B tests/d3d/verify_logging.py
    python3 -B tests/d3d/verify_menu.py
    python3 -B tests/d3d/verify_auto.py
    python3 -B tests/d3d/verify_vsync.py
    python3 -B tests/ddraw/verify_dd.py
    python3 -B tests/soft/verify_raster.py --walls --rectangles

For a second run of verify_menu.py with the original fonts, pass the path to your installed GTADATA folder as the argument. The default test generates its own glyphs.

Run the Python patcher tests with the same three retail files. They exercise all seven combinations of games.

    python3 -B tests/test_patcher.py "GRAND THEFT AUTO.EXE" GTA_UK.EXE GTA_61.EXE

For an optional negative test, append a dot and the path to the old pre-patched GTA file to the test_patcher.py command. For test_winpatch.py append GTAPATCH.EXE and the path to that same unsupported input. Both tests expect refusal.

See TESTS.TXT for scope and limits. Keep the development files on the build computer. Neither Python nor the test libraries are required by the games.

## Historical comparisons

These optional developer benchmarks need older development builds, which are outside this release. The command below compares the executable layout with M12.

    python3 -B tests/compare_m12.py path/to/M12/gtawin

Use the extracted M13 full archive as the baseline for the following tests. Install Capstone 5 in addition to Unicorn. Keep assertions enabled. The first command also accepts --year 69 or --year 61.

    python3 -B tests/d3d/bench_scene.py path/to/M13
    python3 -B tests/soft/bench.py path/to/M13
    python3 -B tests/ddraw/count_copy.py path/to/M13

The scene test executes each release's real x86 hooks on synthetic data. It excludes the Windows driver, frame copy, HUD, game simulation and scene generation. The other two tests isolate software spans and RGB555 conversion. The figures measure different code paths and cannot be added together or treated as frame rates.


## Package the release

Build GTAPATCH.EXE in the repository root, then run the following command. It creates a new dist folder with the native and Python ZIPs and a checksum file. The script uses an explicit list of patcher files and excludes game inputs and outputs.

    python3 -B tools/package_release.py GTAPATCH.EXE dist
