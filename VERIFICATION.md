# Verification

## Automated checks

21 tests passed on Android/Termux. They exercise synthetic PAKs and isolated
Android command/filesystem fixtures through both Python and native shell. Shell
syntax validation passed.

Both implementations produced byte-identical patched output for an offline copy
of a real 766,668-byte ReApex preload patch. Restoring that copy reproduced the
original bytes exactly. No proprietary game data is distributed here.

## Authorized device restart tests

Tested December 9, 2026, on a rooted Xiaomi 24129RT7CC running game versionCode
64003147. The implementation contains no model/version allowlist; other hardware
and game releases have not been live-tested.

The native shell assigned the existing Grade10 profile, saved a backup and
restarted the game. The startup log confirmed:

```text
FindMatchingProfile assigned profile, IsUse[1] ProfileName[Android_Grade10]
Setting CVar [[fp.MaxSupportFPS:120]]
```

The same startup listed graphics levels 1–6 with `MaxFPS[120]` and `IsShow[1]`.
The game applied the previously selected 120-FPS preference, while the lobby later
applied its separate 30-FPS cap. These are configuration observations, not a
sustained performance benchmark.

### UI diagnostic and restore control

The first run later displayed `UIBP_Login_Notice_C` in a Lua-reference/UI-leak
diagnostic. The original patch was restored through the Python implementation;
its SHA-256 and complete bytes matched the pre-test original. After restarting,
the settings screen was normal and the game's login-stage leak check reported
no UI-instance leak.

The Python implementation then repeated the profile assignment and restart. It
reached `mp_lobby` with Grade10 active and zero UI-leak diagnostics. The game's
login-stage monitor again reported no UI-instance leak. The first diagnostic was
not reproduced in this repeat; its cause remains uncertain. See the README's
recovery instructions if it appears.

The final installation retained the assigned Grade10 profile. Backups remained
local. Python and shell restore interoperability is also covered by isolated
tests. No live gameplay benchmark was performed after the general profile patch.
