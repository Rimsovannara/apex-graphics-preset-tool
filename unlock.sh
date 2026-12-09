#!/system/bin/sh
# Native shell activator for existing plaintext Apex/ReApex graphics profiles.
set -u
umask 077
APEX_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
APEX_SELF=$APEX_DIR/$(basename -- "$0")
APEX_PKG=com.ea.gp.apexlegendsmobilefps
APEX_SAVED=/sdcard/Android/data/com.ea.gp.apexlegendsmobilefps/files/UE4Game/AClient/AClient/Saved
APEX_MATCH=AClient/Config/DefaultFastPictureMatch.ini
APEX_WORK=
APEX_LOCKED=0
APEX_WRITING=0
APEX_TEMP=
APEX_BACKUP=
fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }
usage() { printf '%s\n' 'Usage: sh unlock.sh status | sample' '       sh unlock.sh unlock [--profile Android_Grade10|Android_Grade09|Android_Grade08] [--restart]' '       sh unlock.sh restore [--restart]' 'Existing game profiles only. --restart permits stopping the game; use outside a match.'; }
quote_arg() { printf "'"; printf '%s' "$1" | sed "s/'/'\\\\''/g"; printf "'"; }
APEX_ACTION=${1:-help}
case "$APEX_ACTION" in help|-h|--help) usage; exit 0;; status|sample|unlock|restore) shift;; *) usage >&2; exit 2;; esac
APEX_RESTART=0
APEX_PROFILE=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --restart) case "$APEX_ACTION" in unlock|restore) APEX_RESTART=1;; *) fail 'Invalid --restart.';; esac; shift;;
        --profile)
            [ "$APEX_ACTION" = unlock ] && [ "$#" -ge 2 ] || fail 'Invalid --profile.'
            case "$2" in Android_Grade10|Android_Grade09|Android_Grade08) APEX_PROFILE=$2;; *) fail 'Unsupported profile name.';; esac
            shift 2;;
        *) fail "Unknown argument: $1";;
    esac
done
if [ "$(id -u)" != 0 ]; then
    APEX_CMD="exec /system/bin/sh $(quote_arg "$APEX_SELF") $(quote_arg "$APEX_ACTION")"
    [ -z "$APEX_PROFILE" ] || APEX_CMD="$APEX_CMD --profile $(quote_arg "$APEX_PROFILE")"
    [ "$APEX_RESTART" = 0 ] || APEX_CMD="$APEX_CMD --restart"
    exec su -c "$APEX_CMD"
fi
u8() { od -An -tu1 -j "$2" -N1 "$1" | tr -d '[:space:]'; }
u32() { od -An -tu4 -j "$2" -N4 "$1" | tr -d '[:space:]'; }
u64() { od -An -tu8 -j "$2" -N8 "$1" | tr -d '[:space:]'; }
hash256() { sha256sum "$1" | awk '{print $1}'; }
read_range() { dd if="$1" bs=1 skip="$2" count="$3" 2>/dev/null; }
put_bytes() { dd if="$1" of="$2" bs=1 seek="$3" conv=notrunc 2>/dev/null; }
metadata() { sed -n "s/^$1=//p" "$2"; }
replace_file() {
    APEX_META=$(stat -c '%u:%g %a' "$2") || return 1
    APEX_TEMP=$(mktemp "$APEX_SAVED/Paks/.apex-profile.XXXXXX") || return 1
    cat "$1" > "$APEX_TEMP" || return 1
    chown "${APEX_META% *}" "$APEX_TEMP" || return 1
    chmod "${APEX_META#* }" "$APEX_TEMP" || return 1
    sync "$APEX_TEMP" || return 1
    mv -f "$APEX_TEMP" "$2" || return 1
    APEX_TEMP=
    cmp -s "$1" "$2"
}
cleanup() {
    APEX_EXIT=$?
    trap - EXIT HUP INT TERM
    [ -z "$APEX_TEMP" ] || rm -f "$APEX_TEMP"
    APEX_TEMP=
    if [ "$APEX_WRITING" = 1 ]; then
        replace_file "$APEX_BACKUP/original.pak" "$APEX_TARGET" || printf 'Rollback failed; retain backup %s\n' "$APEX_BACKUP" >&2
    fi
    [ -z "$APEX_TEMP" ] || rm -f "$APEX_TEMP"
    if [ -n "$APEX_WORK" ]; then rm -f "$APEX_WORK"/*; rmdir "$APEX_WORK"; fi
    [ "$APEX_LOCKED" = 0 ] || rmdir "$APEX_DIR/.operation.lock"
    exit "$APEX_EXIT"
}
trap cleanup EXIT
trap 'exit 130' HUP INT TERM
APEX_VERSION=$(dumpsys package "$APEX_PKG" | sed -n 's/.*versionCode=\([0-9]*\).*/\1/p' | head -n1)
APEX_MODEL=$(getprop ro.product.model)
[ -n "$APEX_VERSION" ] && [ -d "$APEX_SAVED/Paks" ] || fail 'Game data missing. Start/update Apex first.'

inspect_pak() {
    APEX_FILE=$1
    APEX_SIZE=$(stat -c %s "$APEX_FILE") || return 1
    [ "$APEX_SIZE" -ge 221 ] && [ "$APEX_SIZE" -le 16777216 ] || return 1
    APEX_TAIL=$(tail -c 512 "$APEX_FILE" | xxd -p | tr -d '\n')
    case "$APEX_TAIL" in *e1126f5a*) :;; *) return 1;; esac
    APEX_PREFIX=${APEX_TAIL%%e1126f5a*}
    APEX_MAGIC=$((APEX_SIZE-${#APEX_TAIL}/2+${#APEX_PREFIX}/2))
    [ "$((APEX_SIZE-APEX_MAGIC))" = 172 ] || [ "$((APEX_SIZE-APEX_MAGIC))" = 204 ] || return 1
    [ "$(u32 "$APEX_FILE" "$((APEX_MAGIC+4))")" = 8 ] || return 1
    [ "$(u8 "$APEX_FILE" "$((APEX_MAGIC-1))")" = 0 ] || return 1
    APEX_INDEX=$(u64 "$APEX_FILE" "$((APEX_MAGIC+8))") || return 1
    APEX_INDEX_SIZE=$(u64 "$APEX_FILE" "$((APEX_MAGIC+16))") || return 1
    [ "$APEX_INDEX" -ge 0 ] && [ "$APEX_INDEX" -le "$APEX_SIZE" ] && [ "$APEX_INDEX_SIZE" -gt 0 ] && [ "$APEX_INDEX_SIZE" -le "$APEX_SIZE" ] || return 1
    [ "$((APEX_INDEX+APEX_INDEX_SIZE))" -le "$((APEX_MAGIC-17))" ] || return 1
    read_range "$APEX_FILE" "$APEX_INDEX" "$APEX_INDEX_SIZE" > "$APEX_WORK/index"
    APEX_INDEX_HASH=$(read_range "$APEX_FILE" "$((APEX_MAGIC+24))" 20 | xxd -p | tr -d '\n')
    [ "$(sha1sum "$APEX_WORK/index" | awk '{print $1}')" = "$APEX_INDEX_HASH" ] || return 1
    [ "$(u32 "$APEX_FILE" "$APEX_INDEX")" = 10 ] || return 1
    [ "$(read_range "$APEX_FILE" "$((APEX_INDEX+4))" 10 | xxd -p | tr -d '\n')" = 2e2e2f2e2e2f2e2e2f00 ] || return 1
    APEX_NAME_AT=$(grep -aboF "$APEX_MATCH" "$APEX_FILE" | awk -F: -v low="$APEX_INDEX" -v high="$((APEX_INDEX+APEX_INDEX_SIZE))" '$1>=low && $1<high {print $1}')
    case "$APEX_NAME_AT" in ''|*[!0-9]*) return 1;; esac
    [ "$(u32 "$APEX_FILE" "$((APEX_NAME_AT-4))")" = "$((${#APEX_MATCH}+1))" ] || return 1
    APEX_RECORD=$((APEX_NAME_AT+${#APEX_MATCH}+1))
    [ "$((APEX_RECORD+53))" -le "$((APEX_INDEX+APEX_INDEX_SIZE))" ] || return 1
    APEX_OFFSET=$(u64 "$APEX_FILE" "$APEX_RECORD")
    APEX_LENGTH=$(u64 "$APEX_FILE" "$((APEX_RECORD+8))")
    [ "$APEX_LENGTH" -gt 0 ] && [ "$APEX_LENGTH" -le 2097152 ] || return 1
    [ "$(u64 "$APEX_FILE" "$((APEX_RECORD+16))")" = "$APEX_LENGTH" ] || return 1
    [ "$(u32 "$APEX_FILE" "$((APEX_RECORD+24))")" = 0 ] || return 1
    [ "$(u8 "$APEX_FILE" "$((APEX_RECORD+48))")" = 0 ] || return 1
    [ "$((APEX_OFFSET+53+APEX_LENGTH))" -le "$APEX_INDEX" ] || return 1
    [ "$(u64 "$APEX_FILE" "$((APEX_OFFSET+8))")" = "$APEX_LENGTH" ] || return 1
    [ "$(u64 "$APEX_FILE" "$((APEX_OFFSET+16))")" = "$APEX_LENGTH" ] || return 1
    [ "$(u32 "$APEX_FILE" "$((APEX_OFFSET+24))")" = 0 ] || return 1
    [ "$(u8 "$APEX_FILE" "$((APEX_OFFSET+48))")" = 0 ] || return 1
    APEX_ENTRY_HASH=$(read_range "$APEX_FILE" "$((APEX_RECORD+28))" 20 | xxd -p | tr -d '\n')
    [ "$(read_range "$APEX_FILE" "$((APEX_OFFSET+28))" 20 | xxd -p | tr -d '\n')" = "$APEX_ENTRY_HASH" ] || return 1
    read_range "$APEX_FILE" "$((APEX_OFFSET+53))" "$APEX_LENGTH" > "$APEX_WORK/content"
    [ "$(sha1sum "$APEX_WORK/content" | awk '{print $1}')" = "$APEX_ENTRY_HASH" ] || return 1
    APEX_AVAILABLE=
    for APEX_GRADE in Android_Grade10 Android_Grade09 Android_Grade08; do
        if grep -aFq "[$APEX_GRADE FPSwitch]" "$APEX_FILE" && grep -aFq "[$APEX_GRADE DeviceProfile]" "$APEX_FILE"; then APEX_AVAILABLE="$APEX_AVAILABLE $APEX_GRADE"; fi
    done
    [ -n "$APEX_AVAILABLE" ]
}
find_patch() {
    APEX_VALID=0
    APEX_PICK=
    for APEX_CANDIDATE in "$APEX_SAVED"/Paks/*Preload*.pak; do
        [ -f "$APEX_CANDIDATE" ] && [ ! -L "$APEX_CANDIDATE" ] || continue
        if inspect_pak "$APEX_CANDIDATE"; then APEX_VALID=$((APEX_VALID+1)); APEX_PICK=$APEX_CANDIDATE; fi
    done
    [ "$APEX_VALID" = 1 ] || return 1
    APEX_TARGET=$APEX_PICK
    inspect_pak "$APEX_TARGET"
}
stop_game() {
    if pidof "$APEX_PKG" >/dev/null 2>&1; then
        [ "$APEX_RESTART" = 1 ] || fail 'Game is running. Use --restart only outside a match.'
        am force-stop "$APEX_PKG" || fail 'Cannot stop game.'
        if pidof "$APEX_PKG" >/dev/null 2>&1; then fail 'Game did not stop.'; fi
    fi
}
if [ "$APEX_ACTION" = sample ]; then
    APEX_LAYER=$(dumpsys SurfaceFlinger --list | awk -v pkg="$APEX_PKG" 'index($0,pkg) && index($0,"SurfaceView[") && index($0,"(BLAST)") {sub(/^[^{]*\{/, ""); sub(/ parentId=.*/, ""); print; exit}')
    if [ -z "$APEX_LAYER" ]; then printf '%s\n' '{"available":false,"reason":"No game SurfaceView found."}'; exit 0; fi
    dumpsys SurfaceFlinger --latency "$APEX_LAYER" | awk 'NR>1 && NF==3 && $2~/^[0-9]+$/ && $2>0 && $2<9e18 {print $2}' | sort -n -u | awk '{t[++n]=$0} END {if(n<2) {print "{\"available\":false}"; exit}; printf "{\"available\":true,\"frames\":%d,\"presented_fps\":%.1f,\"recent_window_seconds\":%.3f,\"last_presentation_ns\":%.0f}\n",n,(n-1)*1e9/(t[n]-t[1]),(t[n]-t[1])/1e9,t[n]}'
    exit 0
fi
APEX_WORK=$(mktemp -d "$APEX_DIR/.scratch.XXXXXX") || fail 'Cannot create workspace.'
if [ "$APEX_ACTION" = status ]; then
    printf 'Model: %s\nGame versionCode: %s\n' "$APEX_MODEL" "$APEX_VERSION"
    if find_patch; then printf 'Supported patch: %s\nAvailable profiles:%s\n' "$APEX_TARGET" "$APEX_AVAILABLE"; else printf 'Validated graphics patch count: %s (unlock requires exactly one)\n' "$APEX_VALID"; fi
    if [ -f "$APEX_SAVED/Logs/AClient.log" ]; then
        awk '/Set DeviceProfileSectionName\[/ {p=$0; sub(/^.*Set DeviceProfileSectionName\[/,"",p); sub(/\].*$/,"",p)} /Apply FPS\[/ {f=$0; sub(/^.*Apply FPS\[/,"",f); sub(/\].*$/,"",f)} /LogUILeakMonitor: leak ui:/ {leaks++} END {printf "Profile: %s\nLogged FPS cap: %s\nUI leak diagnostics: %d\n",p,f,leaks}' "$APEX_SAVED/Logs/AClient.log"
    fi
    printf '%s\n' 'Logged caps are settings, not measured FPS; logs may be from an earlier session.'
    exit 0
fi
mkdir "$APEX_DIR/.operation.lock" 2>/dev/null || fail 'Another operation is in progress.'
APEX_LOCKED=1
if [ "$APEX_ACTION" = unlock ]; then
    find_patch || fail 'Unsupported installation: exactly one validated plaintext graphics patch is required. Update the game; encrypted archives are not modified.'
    if [ -z "$APEX_PROFILE" ]; then for APEX_GRADE in $APEX_AVAILABLE; do APEX_PROFILE=$APEX_GRADE; break; done; fi
    case " $APEX_AVAILABLE " in *" $APEX_PROFILE "*) :;; *) fail 'Requested profile is absent from this patch.';; esac
    APEX_OLD=$(awk '/^\[/ {on=($0~/^\[\/Script\/FastPicture[.]AssignProfile\]\r?$/)} on && /^AssignProfile=/ {sub(/^AssignProfile=/,""); sub(/\r$/,""); print}' "$APEX_WORK/content")
    if [ "$APEX_OLD" = "$APEX_PROFILE" ]; then printf 'Profile already assigned: %s\n' "$APEX_PROFILE"; exit 0; fi
    APEX_DELTA=$((${#APEX_PROFILE}-${#APEX_OLD}))
    LC_ALL=C awk -v profile="$APEX_PROFILE" -v delta="$APEX_DELTA" '
        /^\[/ {on=($0~/^\[\/Script\/FastPicture[.]AssignProfile\]\r?$/)}
        {line=$0; if(on && line~/^AssignProfile=/) {sub(/^AssignProfile=[^\r]*/,"AssignProfile="profile,line); changed++}
         size=length(line); if(line~/\r$/) size--
         if(delta>0 && !removed && line~/^;[ -~]+\r?$/ && size>delta) {line=substr(line,1,1) substr(line,delta+2); removed=1}; print line}
        END {if(changed!=1 || (delta>0 && !removed)) exit 1; for(i=0;i<(-delta);i++) printf " "}
    ' "$APEX_WORK/content" > "$APEX_WORK/modified" || fail 'Cannot edit AssignProfile without changing unrelated settings.'
    [ "$(stat -c %s "$APEX_WORK/modified")" = "$APEX_LENGTH" ] || fail 'Config byte length changed.'
    APEX_BEFORE_HASH=$(hash256 "$APEX_TARGET")
    cp "$APEX_TARGET" "$APEX_WORK/new.pak" || fail 'Cannot stage patch.'
    put_bytes "$APEX_WORK/modified" "$APEX_WORK/new.pak" "$((APEX_OFFSET+53))" || fail 'Cannot stage config.'
    sha1sum "$APEX_WORK/modified" | awk '{print $1}' | xxd -r -p > "$APEX_WORK/hash"
    put_bytes "$APEX_WORK/hash" "$APEX_WORK/new.pak" "$((APEX_OFFSET+28))" || fail 'Cannot stage entry hash.'
    put_bytes "$APEX_WORK/hash" "$APEX_WORK/new.pak" "$((APEX_RECORD+28))" || fail 'Cannot stage index entry.'
    read_range "$APEX_WORK/new.pak" "$APEX_INDEX" "$APEX_INDEX_SIZE" | sha1sum | awk '{print $1}' | xxd -r -p > "$APEX_WORK/hash"
    put_bytes "$APEX_WORK/hash" "$APEX_WORK/new.pak" "$((APEX_MAGIC+24))" || fail 'Cannot stage index hash.'
    inspect_pak "$APEX_WORK/new.pak" || fail 'Staged PAK failed validation.'
    stop_game
    [ "$(hash256 "$APEX_TARGET")" = "$APEX_BEFORE_HASH" ] || fail 'Game patch changed while preparing; retry.'
    mkdir -p "$APEX_DIR/backups" || fail 'Cannot create backup directory.'
    APEX_BACKUP=$(mktemp -d "$APEX_DIR/backups/$(date +%s)000000000-XXXXXX") || fail 'Cannot create backup.'
    cp -p "$APEX_TARGET" "$APEX_BACKUP/original.pak" || fail 'Cannot back up patch.'
    [ "$(hash256 "$APEX_BACKUP/original.pak")" = "$APEX_BEFORE_HASH" ] || fail 'Backup verification failed.'
    APEX_AFTER_HASH=$(hash256 "$APEX_WORK/new.pak")
    printf 'package=%s\nversion_code=%s\nmodel=%s\ntarget=%s\nsha256=%s\npatched_sha256=%s\nprofile=%s\n' "$APEX_PKG" "$APEX_VERSION" "$APEX_MODEL" "$APEX_TARGET" "$APEX_BEFORE_HASH" "$APEX_AFTER_HASH" "$APEX_PROFILE" > "$APEX_BACKUP/metadata.txt"
    APEX_WRITING=1
    replace_file "$APEX_WORK/new.pak" "$APEX_TARGET" || fail 'Cannot replace patch.'
    APEX_WRITING=0
    printf 'Assigned existing profile: %s\nBackup: %s\n' "$APEX_PROFILE" "$APEX_BACKUP"
else
    APEX_JOURNAL=$(ls -1t "$APEX_DIR"/backups/*/metadata.txt 2>/dev/null | head -n1)
    [ -n "$APEX_JOURNAL" ] || fail 'No local backup available.'
    [ "$(metadata package "$APEX_JOURNAL")" = "$APEX_PKG" ] && [ "$(metadata version_code "$APEX_JOURNAL")" = "$APEX_VERSION" ] && [ "$(metadata model "$APEX_JOURNAL")" = "$APEX_MODEL" ] || fail 'Backup belongs to another device or build.'
    APEX_TARGET=$(metadata target "$APEX_JOURNAL")
    [ "$(dirname -- "$APEX_TARGET")" = "$APEX_SAVED/Paks" ] && [ ! -L "$APEX_TARGET" ] || fail 'Invalid backup target.'
    APEX_RESTORE_DIR=$(dirname -- "$APEX_JOURNAL")
    APEX_EXPECTED=$(metadata sha256 "$APEX_JOURNAL")
    [ "$(hash256 "$APEX_RESTORE_DIR/original.pak")" = "$APEX_EXPECTED" ] || fail 'Backup checksum mismatch.'
    APEX_CURRENT=$(hash256 "$APEX_TARGET")
    [ "$APEX_CURRENT" = "$APEX_EXPECTED" ] || [ "$APEX_CURRENT" = "$(metadata patched_sha256 "$APEX_JOURNAL")" ] || fail 'Game patch changed; refusing to overwrite a newer update.'
    stop_game
    [ "$(hash256 "$APEX_TARGET")" = "$APEX_CURRENT" ] || fail 'Game patch changed while preparing; retry.'
    cp -p "$APEX_TARGET" "$APEX_WORK/original.pak" || fail 'Cannot stage restore rollback.'
    APEX_BACKUP=$APEX_WORK
    APEX_WRITING=1
    replace_file "$APEX_RESTORE_DIR/original.pak" "$APEX_TARGET" || fail 'Cannot restore patch.'
    APEX_WRITING=0
    printf 'Original graphics patch restored: %s\n' "$APEX_TARGET"
fi
printf '%s\n' 'Runtime acceptance and achievable FPS require in-game verification.'
if [ "$APEX_RESTART" = 1 ]; then am start -n "$APEX_PKG/com.epicgames.ue4.GameActivity" || fail 'Patch saved, but launch failed.'; fi
