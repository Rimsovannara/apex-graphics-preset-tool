# Apex / ReApex graphics and FPS profile unlocker

General Android-device support through the game's own installed graphics
profiles. Includes a **Python version** and a **native `.sh` version requiring no
Python**. No device-model allowlist and no bundled personal presets.

The tool assigns the highest supported profile already present in a compatible
downloaded game patch: `Android_Grade10`, then `Android_Grade09`, then
`Android_Grade08`. The game decides the graphics and FPS options that profile
provides. Grade10 in the tested ReApex patch exposes graphics levels 1–6 and up to
120 FPS; other builds/profiles may expose fewer choices.

## Supported installations

- Rooted Android with `su`, using `com.ea.gp.apexlegendsmobilefps`.
- Exactly one compatible, unencrypted, uncompressed graphics matching config
  inside a downloaded v8 `*Preload*.pak` under the game's `Saved/Paks` directory.
- The selected graphics profile must already exist in that patch.

Encrypted, compressed, unknown-format, corrupt or ambiguous installations are
reported unsupported. This tool does not install missing game updates, decrypt
archives, create unsupported rendering features, disable thermal controls, spoof
device identity, or overclock hardware. Actual FPS depends on device performance,
temperature, game mode and settings. Back up important game data before modifying
it; game updates may replace the local patch, requiring another supported unlock.

## Native Android shell

Download `unlock.sh`, or clone/download this repository. The shell version is a
single file and uses Android utilities including `awk`, `od`, `xxd`, `sha1sum`,
`sha256sum`, `dd`, `stat` and `su`.

```sh
sh unlock.sh status
sh unlock.sh unlock --restart
sh unlock.sh sample
sh unlock.sh restore --restart
```

To choose an existing profile explicitly:

```sh
sh unlock.sh unlock --profile Android_Grade09 --restart
```

## Python in Termux

Requires Python 3.9+ and `su`; there are no third-party Python dependencies.

```sh
python apex_unlocker.py status
python apex_unlocker.py unlock --restart
python apex_unlocker.py sample --count 10 --interval 2
python apex_unlocker.py restore --restart
```

Use `unlock`/`restore` outside a match. Without `--restart`, a write refuses while
the game process runs. `--restart` explicitly permits stopping and reopening it.
After unlocking, select the desired graphics and FPS in the game's settings.
Profile assignment alone does not select the highest FPS button for the user.

`status` reports the installed device/build, compatible profiles and latest logged
selection/cap. Logs can be from an earlier session. `sample` reads short recent
SurfaceFlinger presentation windows; it does not clear counters. A logged cap or
120-Hz display is not proof of sustained 120 rendered FPS. Overlays and overlapping
windows can affect results; this is not a full-match benchmark.

## Changes and recovery

Only `AssignProfile` in the patch's `DefaultFastPictureMatch.ini` is changed.
The tool consumes ASCII comment padding to preserve the config's exact byte
length, then updates the entry and index checksums. Other settings and entry
locations stay intact. Both versions produce the same patch bytes.

Each changed patch is backed up under `backups/` beside the script, with its path,
device/build identity and SHA-256 checksums. Keep the script in a private directory
when possible, and retain that backup directory. The versions share a lock and
backup journal format. Run Python and shell from the same directory to share
backups and prevent concurrent operations.

`restore` restores the **latest local backup**. It refuses a backup from a
different device/build and refuses to overwrite a game patch that changed after
unlocking. Replacement preserves file ownership/permissions and is atomic, with
rollback attempted on write errors. Power loss or forced process termination can
interrupt an operation. If a killed process leaves `.operation.lock/`, confirm
neither implementation is running before using `rmdir .operation.lock`.

An already assigned profile is a no-op; it does not create another backup or
restart the game. The tool checks local file integrity; it does not bypass
server-side game checks or guarantee a server accepts a modified resource.

## Validation

```sh
sh -n unlock.sh
python -m unittest -v
```

Tests use synthetic PAKs and isolated Android command/filesystem fixtures. They
cover checksums, truncation, encrypted/unknown formats, profile selection,
idempotency, backup/restore, native/Python byte parity, journal interoperability,
game-update protection, process guards, argument quoting, locks and FPS math.
An offline check also compared both implementations against the same real
downloaded patch. No game assets, libraries, personal presets, logs or local
backups are distributed in this repository.

The test device is one data point, not a guarantee for every Android device or
game release. See the repository's verification notes for live-test results.

### Login diagnostic observed during testing

One restart showed the game's `UIBP_Login_Notice_C` Lua-reference leak diagnostic.
Restoring the original patch and restarting cleared the screen. A repeated
unlock/restart reached the lobby with zero UI-leak diagnostics, and the game's
login-stage check reported no UI-instance leak. The cause has not been established;
the tool does not claim to fix the game's UI code. If this diagnostic appears,
run `restore --restart` and retain the backup. `status` reports the current log's
UI-leak diagnostic count.

## References

- [Epic: Android device profiles and scalability](https://dev.epicgames.com/documentation/en-us/unreal-engine/customizing-device-profiles-and-scalability-in-unreal-engine-projects-for-android)
- [Epic: INI configuration files](https://dev.epicgames.com/documentation/en-us/unreal-engine/configuration-files-in-unreal-engine)
- [repak: Unreal PAK format tooling](https://github.com/trumank/repak)
