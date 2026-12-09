#!/usr/bin/env python3
"""Activate an existing Apex/ReApex graphics profile in a plaintext v8 patch PAK."""
import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
PKG = 'com.ea.gp.apexlegendsmobilefps'
SAVED = Path('/sdcard/Android/data') / PKG / 'files/UE4Game/AClient/AClient/Saved'
MAGIC = b'\xe1\x12\x6f\x5a'
MATCH = 'AClient/Config/DefaultFastPictureMatch.ini'
PROFILES = ('Android_Grade10', 'Android_Grade09', 'Android_Grade08')

def command(*args, check=True):
    return subprocess.run(args, capture_output=True, text=True, check=check, timeout=30).stdout

def sha(data):
    return hashlib.sha256(data).hexdigest()

def identity():
    package = command('dumpsys', 'package', PKG)
    version = re.search(r'\bversionCode=(\d+)', package)
    if not version or not (SAVED/'Paks').is_dir():
        raise RuntimeError('Apex game data missing. Start/update the game first.')
    return {'package': PKG, 'version_code': version.group(1),
            'model': command('getprop', 'ro.product.model').strip()}

def read_entry(stream):
    start = stream.tell()
    offset, size, rawsize, method = struct.unpack('<QQQI', stream.read(28))
    digest = stream.read(20)
    if method:
        count, = struct.unpack('<I', stream.read(4))
        if count > 100000: raise ValueError('Invalid block count.')
        stream.seek(count*16, 1)
    flags, blocksize = struct.unpack('<BI', stream.read(5))
    return {'offset': offset, 'size': size, 'rawsize': rawsize, 'method': method,
            'digest': digest, 'flags': flags, 'hash_at': start+28}

def read_string(stream):
    length, = struct.unpack('<i', stream.read(4))
    if not 0 < length < 100000: raise ValueError('Unsupported PAK filename encoding.')
    return stream.read(length).removesuffix(b'\0').decode('utf-8')

def inspect_pak(data):
    tail_start = max(0, len(data)-512)
    magic = data.rfind(MAGIC, tail_start)
    if magic < 17: raise ValueError('No supported PAK footer.')
    if len(data)-magic not in (172,204): raise ValueError('Truncated or unsupported v8 footer.')
    version, index_at, index_size = struct.unpack_from('<IQQ', data, magic+4)
    if version != 8 or data[magic-1] != 0:
        raise ValueError('Only unencrypted v8 PAK indexes are supported.')
    if index_at+index_size > magic-17: raise ValueError('Invalid PAK index range.')
    index = data[index_at:index_at+index_size]
    if hashlib.sha1(index).digest() != data[magic+24:magic+44]:
        raise ValueError('PAK index checksum mismatch.')
    stream = io.BytesIO(index)
    mount = read_string(stream)
    if mount != '../../../': raise ValueError('Unexpected PAK mount point.')
    count, = struct.unpack('<I', stream.read(4))
    if count > 100000: raise ValueError('Invalid PAK entry count.')
    entries = {}
    for _ in range(count):
        name = read_string(stream)
        entry = read_entry(stream)
        if name in entries: raise ValueError('Duplicate PAK filename.')
        entry['hash_at'] += index_at
        entries[name] = entry
    if MATCH not in entries: raise ValueError('Graphics matching config absent.')
    entry = entries[MATCH]
    if entry['method'] or entry['flags'] or entry['size'] != entry['rawsize']:
        raise ValueError('Graphics matching config must be plaintext and uncompressed.')
    offset, size = entry['offset'], entry['size']
    if offset+53+size > index_at: raise ValueError('Invalid graphics entry range.')
    header = read_entry(io.BytesIO(data[offset:offset+53]))
    # Unreal serializes the payload header with offset=0; the index owns its location.
    if header['offset'] not in (0, offset): raise ValueError('Invalid entry payload header.')
    for key in ('size', 'rawsize', 'method', 'digest', 'flags'):
        if header[key] != entry[key]: raise ValueError('Entry header/index mismatch.')
    content = data[offset+53:offset+53+size]
    if hashlib.sha1(content).digest() != entry['digest']:
        raise ValueError('Graphics config checksum mismatch.')
    profiles = [profile for profile in PROFILES
                if ('['+profile+' FPSwitch]').encode() in data
                and ('['+profile+' DeviceProfile]').encode() in data]
    if not profiles: raise ValueError('No supported high graphics profile in this patch.')
    return {'magic':magic, 'index_at':index_at, 'index_size':index_size,
            'entry':entry, 'content':content, 'profiles':profiles}

def assign_profile(content, profile):
    section = re.search(rb'(?m)^\[/Script/FastPicture\.AssignProfile\]\r?$[\s\S]*?(?=^\[|\Z)', content)
    if not section: raise ValueError('AssignProfile config section missing.')
    old = section.group()
    updated, count = re.subn(rb'(?m)^AssignProfile=[^\r\n]*', b'AssignProfile='+profile.encode(), old)
    if count != 1: raise ValueError('Expected exactly one AssignProfile setting.')
    start, end = section.span()
    result = content[:start]+updated+content[end:]
    extra = len(result)-len(content)
    if extra > 0:
        # Consume only ASCII comment text; all settings and entry sizes remain intact.
        filler = next((m for m in re.finditer(rb'(?m)^;[ -~]+\r?$', result)
                       if len(m.group().rstrip(b'\r')) > extra), None)
        if filler is None: raise ValueError('No harmless comment padding available.')
        at = filler.start()+1
        result = result[:at]+result[at+extra:]
    elif extra < 0:
        result += b' '*(-extra)
    if len(result) != len(content): raise ValueError('Config byte length changed.')
    return result

def patch_pak(data, profile=None):
    info = inspect_pak(data)
    profile = profile or info['profiles'][0]
    if profile not in info['profiles']: raise ValueError('Requested profile is absent from this patch.')
    content = assign_profile(info['content'], profile)
    if content == info['content']: return data, profile
    result = bytearray(data)
    entry = info['entry']
    offset = entry['offset']
    result[offset+53:offset+53+entry['size']] = content
    digest = hashlib.sha1(content).digest()
    result[offset+28:offset+48] = digest
    result[entry['hash_at']:entry['hash_at']+20] = digest
    index = result[info['index_at']:info['index_at']+info['index_size']]
    result[info['magic']+24:info['magic']+44] = hashlib.sha1(index).digest()
    inspect_pak(result)
    return bytes(result), profile

def candidates():
    for path in sorted((SAVED/'Paks').glob('*Preload*.pak')):
        if path.is_symlink() or path.stat().st_size > 16*1024*1024: continue
        try:
            data = path.read_bytes()
            info = inspect_pak(data)
            yield path, data, info
        except (ValueError, struct.error, UnicodeError):
            continue

@contextmanager
def operation_lock():
    lock = HERE/'.operation.lock'
    try: lock.mkdir(mode=0o700)
    except FileExistsError as error: raise RuntimeError('Another operation is in progress.') from error
    try: yield
    finally: lock.rmdir()

def atomic_write(path, data):
    original = path.stat()
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.apex-profile-', delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(data); out.flush(); os.fsync(out.fileno())
            os.chown(temp, original.st_uid, original.st_gid)
            os.chmod(temp, original.st_mode & 0o777)
            os.replace(temp, path)
        finally: temp.unlink(missing_ok=True)
    if path.read_bytes() != data: raise RuntimeError('Post-write verification failed.')

def stop_if_requested(restart):
    if command('pidof', PKG, check=False).strip():
        if not restart: raise RuntimeError('Game is running. Use --restart only outside a match.')
        command('am', 'force-stop', PKG)
        if command('pidof', PKG, check=False).strip(): raise RuntimeError('Game did not stop.')

def unlock(restart=False, profile=None):
    device = identity()
    available = list(candidates())
    if not available: raise RuntimeError('Unsupported installation: no validated plaintext graphics patch. Update the game; encrypted archives are not modified.')
    if len(available) != 1: raise RuntimeError('Multiple graphics patches found; cannot determine load priority safely.')
    path, before, _ = available[0]
    after, selected = patch_pak(before, profile)
    if after == before:
        print(json.dumps({'profile':selected, 'changed':False, 'note':'Profile already assigned; choose graphics/FPS in the game.'})); return
    with operation_lock():
        stop_if_requested(restart)
        if path.read_bytes() != before: raise RuntimeError('Game patch changed while preparing; retry.')
        backup = HERE/'backups'/str(time.time_ns())
        backup.mkdir(parents=True, mode=0o700)
        (backup/'original.pak').write_bytes(before)
        metadata = {**device, 'target':str(path), 'sha256':sha(before), 'patched_sha256':sha(after), 'profile':selected}
        (backup/'metadata.json').write_text(json.dumps(metadata,indent=2)+'\n')
        (backup/'metadata.txt').write_text('\n'.join(f'{k}={v}' for k,v in metadata.items())+'\n')
        try: atomic_write(path, after)
        except BaseException:
            atomic_write(path, before)
            raise
        print(json.dumps({'profile':selected,'changed':True,'backup':str(backup),
                          'note':'Profile assignment written. Runtime acceptance and achievable FPS require in-game verification.'},indent=2))
        if restart: command('am','start','-n',PKG+'/com.epicgames.ue4.GameActivity')

def restore(restart=False):
    device = identity()
    backups = sorted((HERE/'backups').glob('*/metadata.txt'), key=lambda x:x.stat().st_mtime_ns)
    if not backups: raise RuntimeError('No local backup available.')
    metadata = dict(line.split('=',1) for line in backups[-1].read_text().splitlines())
    for key in ('package','version_code','model'):
        if metadata[key] != device[key]: raise RuntimeError('Backup belongs to a different device or game build.')
    path = Path(metadata['target'])
    if path.parent.resolve() != (SAVED/'Paks').resolve(): raise RuntimeError('Invalid backup target.')
    before = (backups[-1].parent/'original.pak').read_bytes()
    if sha(before) != metadata['sha256']: raise RuntimeError('Backup checksum mismatch.')
    current = path.read_bytes()
    if sha(current) not in (metadata['sha256'], metadata['patched_sha256']):
        raise RuntimeError('Game patch has changed; refusing to overwrite a newer update.')
    with operation_lock():
        stop_if_requested(restart)
        if path.read_bytes() != current: raise RuntimeError('Game patch changed while preparing; retry.')
        try: atomic_write(path,before)
        except BaseException:
            atomic_write(path,current)
            raise
        print(json.dumps({'restored':str(path),'sha256':metadata['sha256']}))
        if restart: command('am','start','-n',PKG+'/com.epicgames.ue4.GameActivity')

def status():
    device = identity()
    path = SAVED/'Logs/AClient.log'
    log = path.read_text(errors='replace') if path.exists() else ''
    def last(pattern):
        found = re.findall(pattern,log)
        return found[-1] if found else None
    result = {**device,'running':bool(command('pidof',PKG,check=False).strip()),
              'profile':last(r'Set DeviceProfileSectionName\[([^\]]+)\]'),
              'render':last(r'Map\[([^\]]*)\], TargetRnederLevel\[(\d+)\]'),
              'logged_fps_cap':last(r'Apply FPS\[(\d+)\]'),
              'ui_leak_diagnostics':log.count('LogUILeakMonitor: leak ui:'),
              'supported_patches':[{'path':str(p),'profiles':i['profiles']} for p,_,i in candidates()],
              'note':'Logged caps are settings, not measured FPS. Logs may be from an earlier session.'}
    print(json.dumps(result,indent=2))

def sample_frames():
    line = next((x for x in command('dumpsys','SurfaceFlinger','--list').splitlines()
                 if PKG in x and 'SurfaceView[' in x and '(BLAST)' in x), None)
    if line is None: return {'available':False,'reason':'No game SurfaceView found.'}
    name = line.split('{',1)[-1].split(' parentId=',1)[0]
    values = set()
    for row in command('dumpsys','SurfaceFlinger','--latency',name).splitlines()[1:]:
        fields = row.split()
        if len(fields)==3 and fields[1].isdigit() and 0<int(fields[1])<9223372036854775807: values.add(int(fields[1]))
    values = sorted(values)
    if len(values)<2: return {'available':False,'reason':'No usable presentation timestamps.'}
    seconds = (values[-1]-values[0])/1e9
    return {'available':True,'frames':len(values),'presented_fps':round((len(values)-1)/seconds,1),
            'recent_window_seconds':round(seconds,3),'last_presentation_ns':values[-1],
            'note':'Short presentation window, not a full-match benchmark.'}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action',required=True)
    sub.add_parser('status')
    for action in ('unlock','restore'):
        item = sub.add_parser(action)
        item.add_argument('--restart',action='store_true')
        if action=='unlock': item.add_argument('--profile',choices=PROFILES)
    sample = sub.add_parser('sample')
    sample.add_argument('--count',type=int,choices=range(1,31),default=1)
    sample.add_argument('--interval',type=float,default=2)
    args = parser.parse_args()
    if args.action=='sample' and not 0.5<=args.interval<=30: parser.error('Interval must be between 0.5 and 30 seconds.')
    if os.geteuid()!=0:
        os.execvp('su',['su','-c',shlex.join([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:]])])
    if args.action=='unlock': unlock(args.restart,args.profile)
    elif args.action=='restore': restore(args.restart)
    elif args.action=='status': status()
    else:
        identity()
        for i in range(args.count):
            print(json.dumps(sample_frames()),flush=True)
            if i+1<args.count: time.sleep(args.interval)

if __name__=='__main__':
    try: main()
    except (RuntimeError,ValueError,OSError,KeyError,struct.error,subprocess.SubprocessError) as error:
        print('Error: '+str(error),file=sys.stderr)
        sys.exit(1)
