"""Synthetic PAK fixtures and native-shell/Python integration checks."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import apex_unlocker as app

HERE = Path(__file__).resolve().parent
SHELL = '/system/bin/sh' if Path('/system/bin/sh').exists() else shutil.which('sh')

def string(value):
    raw=value.encode()+b'\0'
    return struct.pack('<i',len(raw))+raw

def entry(offset, content):
    return struct.pack('<QQQI',offset,len(content),len(content),0)+hashlib.sha1(content).digest()+struct.pack('<BI',0,0)

def make_pak(profiles=app.PROFILES):
    content=(b'; harmless ASCII comment padding for same-size configuration edits\r\n'
             b'[Other]\r\nSomeSetting=unchanged\r\n'
             b'[/Script/FastPicture.AssignProfile]\r\nAssignProfile=\r\n\r\n'
             b'[After]\r\nAnotherSetting=unchanged\r\n')
    files={'AClient/Config/DefaultDeviceProfiles.ini': ''.join('['+p+' DeviceProfile]\r\n' for p in profiles).encode(),
           'AClient/Config/DefaultFastPictureSwitch.ini': ''.join('['+p+' FPSwitch]\r\n' for p in profiles).encode(),
           app.MATCH:content}
    data=bytearray(); records=[]
    for name,value in files.items():
        offset=len(data)
        data+=entry(0,value)+value
        records.append(string(name)+entry(offset,value))
    index=string('../../../')+struct.pack('<I',len(files))+b''.join(records)
    index_at=len(data); data+=index
    data+=b'\0'*17+app.MAGIC+struct.pack('<IQQ',8,index_at,len(index))+hashlib.sha1(index).digest()+b'\0'*160
    return bytes(data)

class PakTests(unittest.TestCase):
    def test_assign_existing_profile_and_all_checksums(self):
        original=make_pak()
        result,profile=app.patch_pak(original)
        self.assertEqual(profile,'Android_Grade10')
        self.assertEqual(len(result),len(original))
        content=app.inspect_pak(result)['content']
        self.assertIn(b'AssignProfile=Android_Grade10\r\n',content)
        self.assertIn(b'SomeSetting=unchanged\r\n',content)
        self.assertIn(b'AnotherSetting=unchanged\r\n',content)
        self.assertEqual(app.patch_pak(result)[0],result)

    def test_only_existing_profiles_can_be_selected(self):
        original=make_pak(('Android_Grade08',))
        self.assertEqual(app.patch_pak(original)[1],'Android_Grade08')
        with self.assertRaisesRegex(ValueError,'absent'):
            app.patch_pak(original,'Android_Grade10')

    def test_corrupt_index_rejected(self):
        data=bytearray(make_pak()); info=app.inspect_pak(data)
        data[info['index_at']+20]^=1
        with self.assertRaisesRegex(ValueError,'index checksum'):
            app.inspect_pak(data)

    def test_corrupt_payload_rejected(self):
        data=bytearray(make_pak()); info=app.inspect_pak(data)
        data[info['entry']['offset']+55]^=1
        with self.assertRaisesRegex(ValueError,'config checksum'):
            app.inspect_pak(data)

    def test_encrypted_and_newer_versions_rejected(self):
        for encrypted,version in [(1,8),(0,11)]:
            data=bytearray(make_pak()); info=app.inspect_pak(data)
            data[info['magic']-1]=encrypted
            struct.pack_into('<I',data,info['magic']+4,version)
            with self.assertRaisesRegex(ValueError,'unencrypted v8'):
                app.inspect_pak(data)

    def test_truncated_footer_rejected(self):
        with self.assertRaisesRegex(ValueError,'footer'):
            app.inspect_pak(make_pak()[:-100])

class ShellTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='apex-general-')
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.tool=self.base/"tool's directory"; self.tool.mkdir()
        self.saved=self.base/'saved'; (self.saved/'Paks').mkdir(parents=True)
        self.target=self.saved/'Paks/test_Preload_011_P.pak'
        self.original=make_pak(); self.target.write_bytes(self.original)
        self.script=self.tool/'unlock.sh'
        self.script.write_text((HERE/'unlock.sh').read_text().replace(str(app.SAVED),str(self.saved)))
        self.bin=self.base/'bin'; self.bin.mkdir()
        self.running=self.base/'running'; self.calls=self.base/'am-calls'
        self.env=dict(os.environ,PATH=str(self.bin)+os.pathsep+os.environ['PATH'],TEST_BASE=str(self.base),TEST_MV=shutil.which('mv'))
        self.stub('id','echo 0')
        self.stub('getprop',"echo 'Example Phone'")
        self.stub('pidof','[ -f "$TEST_BASE/running" ] && echo 123')
        self.stub('chown','exit 0')
        self.stub('am','echo "$*" >> "$TEST_BASE/am-calls"\nif [ "$1" = force-stop ]; then rm -f "$TEST_BASE/running"; fi')
        self.stub('dumpsys','''case "$1" in
package) echo 'versionCode=123456 targetSdk=33';;
SurfaceFlinger)
 if [ "$2" = --list ]; then echo 'RequestedLayerState{game SurfaceView[com.ea.gp.apexlegendsmobilefps/Activity](BLAST)#7 parentId=1}'
 else printf '8333333\\n0 0 0\\n1 1000000000 2\\n1 1008333333 2\\n1 1016666666 2\\n1 1016666666 2\\n1 9223372036854775807 2\\n'; fi;;
esac''')

    def stub(self,name,body):
        path=self.bin/name; path.write_text('#!'+SHELL+'\n'+body+'\n'); path.chmod(0o700)

    def run_tool(self,*args):
        return subprocess.run([SHELL,str(self.script),*args],env=self.env,text=True,capture_output=True,timeout=30)

    def test_native_output_exactly_matches_python_and_restores(self):
        result=self.run_tool('unlock')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.target.read_bytes(),app.patch_pak(self.original)[0])
        self.assertIn('Android_Grade10',result.stdout)
        result=self.run_tool('restore')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.target.read_bytes(),self.original)
        self.assertFalse((self.tool/'.operation.lock').exists())
        self.assertFalse(list(self.tool.glob('.scratch.*')))

    def test_running_match_refused_before_writing(self):
        self.running.touch(); result=self.run_tool('unlock')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Game is running',result.stderr)
        self.assertEqual(self.target.read_bytes(),self.original)
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.tool/'backups').exists())

    def test_explicit_restart_stops_then_starts(self):
        self.running.touch(); result=self.run_tool('unlock','--restart')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(),[
            'force-stop com.ea.gp.apexlegendsmobilefps',
            'start -n com.ea.gp.apexlegendsmobilefps/com.epicgames.ue4.GameActivity'])

    def test_game_update_is_not_overwritten_by_restore(self):
        self.assertEqual(self.run_tool('unlock').returncode,0)
        updated=self.target.read_bytes()+b'new update'; self.target.write_bytes(updated)
        result=self.run_tool('restore')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('newer update',result.stderr)
        self.assertEqual(self.target.read_bytes(),updated)

    def test_corrupt_backup_rejected(self):
        self.assertEqual(self.run_tool('unlock').returncode,0)
        backup=next((self.tool/'backups').glob('*/original.pak')); backup.write_bytes(b'corrupt')
        before=self.target.read_bytes(); result=self.run_tool('restore')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Backup checksum',result.stderr)
        self.assertEqual(self.target.read_bytes(),before)

    def test_corrupt_pak_rejected_without_writes(self):
        corrupt=self.original[:-100]; self.target.write_bytes(corrupt)
        result=self.run_tool('unlock')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(self.target.read_bytes(),corrupt)

    def test_multiple_patches_refused(self):
        (self.saved/'Paks/other_Preload_002_P.pak').write_bytes(self.original)
        result=self.run_tool('unlock')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(self.target.read_bytes(),self.original)

    def test_native_profile_choice(self):
        result=self.run_tool('unlock','--profile','Android_Grade09')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.target.read_bytes(),app.patch_pak(self.original,'Android_Grade09')[0])

    def test_native_repeated_unlock_is_idempotent(self):
        self.assertEqual(self.run_tool('unlock').returncode,0)
        result=self.run_tool('unlock')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('already assigned',result.stdout)
        self.assertEqual(len(list((self.tool/'backups').iterdir())),1)

    def test_failed_replace_rolls_back(self):
        self.stub('mv','''if [ ! -f "$TEST_BASE/fail-mv" ]; then touch "$TEST_BASE/fail-mv"; exit 1; fi
exec "$TEST_MV" "$@"''')
        result=self.run_tool('unlock')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(self.target.read_bytes(),self.original)
        self.assertFalse((self.tool/'.operation.lock').exists())

    def test_lock_blocks_operation(self):
        (self.tool/'.operation.lock').mkdir()
        result=self.run_tool('unlock')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Another operation',result.stderr)
        self.assertEqual(self.target.read_bytes(),self.original)

    def test_sample_math(self):
        result=self.run_tool('sample')
        self.assertEqual(result.returncode,0,result.stderr)
        sample=json.loads(result.stdout)
        self.assertEqual(sample['frames'],3)
        self.assertEqual(sample['presented_fps'],120.0)

    def test_status_reports_ui_leak_diagnostic(self):
        logs=self.saved/'Logs'; logs.mkdir()
        (logs/'AClient.log').write_text('Set DeviceProfileSectionName[Android_Grade10]\nApply FPS[120]\nLogUILeakMonitor: leak ui: TestWidget\n')
        result=self.run_tool('status')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Profile: Android_Grade10',result.stdout)
        self.assertIn('UI leak diagnostics: 1',result.stdout)

    def test_root_command_quotes_spaces_and_apostrophes(self):
        self.stub('id','echo 12345'); self.stub('su','printf "%s\\n" "$2"')
        result=self.run_tool('status')
        self.assertEqual(shlex.split(result.stdout),['exec','/system/bin/sh',str(self.script),'status'])

    def test_python_and_native_share_restore_journals(self):
        identity={'package':app.PKG,'version_code':'123456','model':'Example Phone'}
        with patch.object(app,'HERE',self.tool),patch.object(app,'SAVED',self.saved),patch.object(app,'identity',return_value=identity),patch.object(app,'command',return_value=''),contextlib.redirect_stdout(io.StringIO()):
            app.unlock()
        result=self.run_tool('restore')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.target.read_bytes(),self.original)
        self.assertEqual(self.run_tool('unlock').returncode,0)
        with patch.object(app,'HERE',self.tool),patch.object(app,'SAVED',self.saved),patch.object(app,'identity',return_value=identity),patch.object(app,'command',return_value=''),contextlib.redirect_stdout(io.StringIO()):
            app.restore()
        self.assertEqual(self.target.read_bytes(),self.original)

if __name__=='__main__': unittest.main()
