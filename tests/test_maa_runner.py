import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

from arkbridge.config import Config
from arkbridge.device import ControllerLock, ControllerLease
from arkbridge.maa_runner import MaaRunner, classify_callbacks


class MaaRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.config=Config(output_dir=self.root/'runs',maa_install_dir=self.root/'maa',adb_path=self.root/'adb.exe')
        self.config.maa_install_dir.mkdir();(self.config.maa_install_dir/'Python/asst').mkdir(parents=True)
        for p in [self.config.maa_install_dir/'MaaCore.dll',self.config.maa_install_dir/'Python/asst/asst.py',self.config.adb_path]:p.touch()
        self.runner=MaaRunner(self.config)
        self.capture_patch=patch('arkbridge.maa_runner.Device.capture',return_value={'id':'fake_obs','image':'fake.png'})
        self.capture=self.capture_patch.start()
    def tearDown(self): self.capture_patch.stop();self.tmp.cleanup()
    def test_preview_only_has_concrete_safe_parameters_and_creates_nothing(self):
        with patch.object(self.runner,'_gui_running',side_effect=AssertionError('preview probed GUI')):
            p=self.runner.run('awards')
        self.assertFalse(p['executed']);self.assertEqual(p['task_type'],'Award')
        self.assertTrue(p['params']['award']);self.assertFalse(p['params']['recruit'])
        self.assertFalse(p['params']['mail']);self.assertFalse(self.config.output_dir.exists())
        self.capture.assert_not_called()
    def test_rejects_unapproved_modules_and_implicit_execution_values(self):
        for module in ['Fight','Recruit','daily','../Award']:
            with self.assertRaises(ValueError):self.runner.run(module)
        with self.assertRaises(ValueError):self.runner.run('inventory',execute=1)
        with self.assertRaises(ValueError):self.runner.run('inventory',timeout=0)
    def test_gui_presence_blocks_without_spawning_or_killing(self):
        with patch.object(self.runner,'_gui_running',return_value=True),patch.object(self.runner,'_worker_command',side_effect=AssertionError('spawned')):
            r=self.runner.run('inventory',True)
        self.assertEqual(r['status'],'blocked_gui_running');self.assertFalse(r['executed'])
    def test_gui_check_failure_after_lock_is_fail_closed(self):
        with patch.object(self.runner,'_gui_running',side_effect=[False,OSError('probe failed')]),patch.object(self.runner,'_worker_command',side_effect=AssertionError('spawned')):
            r=self.runner.run('inventory',True)
        self.assertEqual(r['status'],'blocked_gui_check_failed')
        self.assertFalse((self.config.output_dir/'controller.lock').exists())
    def test_shared_controller_lock_blocks_before_worker(self):
        with ControllerLock(self.config.output_dir/'controller.lock'),patch.object(self.runner,'_gui_running',return_value=False):
            r=self.runner.run('inventory',True)
        self.assertEqual(r['status'],'blocked_controller_busy')
    def test_host_controller_lock_blocks_different_output_directory(self):
        lease=ControllerLease(self.config.output_dir)
        self.assertEqual(self.runner.run('inventory')['host_controller_lock'],str(lease.host_lock_path))
        with ControllerLock(lease.host_lock_path),patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',side_effect=AssertionError('spawned')):
            r=self.runner.run('inventory',True)
        self.assertEqual(r['status'],'blocked_controller_busy')
    def test_unconfirmed_worker_exit_retains_both_locks(self):
        for failure in ['terminate','kill','wait']:
            with self.subTest(failure=failure):
                output=self.root/failure
                self.config.output_dir=output
                process=Mock()
                process.pid=123456
                process.communicate.side_effect=subprocess.TimeoutExpired('fake',.1)
                if failure=='terminate':process.terminate.side_effect=OSError('fake secret')
                if failure=='kill':process.kill.side_effect=OSError('fake secret')
                with patch.object(self.runner,'_gui_running',return_value=False),patch('arkbridge.maa_runner.subprocess.Popen',return_value=process),patch('arkbridge.device.tempfile.gettempdir',return_value=str(self.root/failure/'host')):
                    lease=ControllerLease(output)
                    try:
                        r=self.runner.run('inventory',True,.1)
                        self.assertEqual(r['status'],'blocked_worker_exit_unknown')
                        self.assertTrue(r['executed']);self.assertFalse(r['business_verified'])
                        self.assertEqual(r['worker_pid'],123456)
                        self.assertTrue(lease.local_lock_path.exists())
                        self.assertTrue(lease.host_lock_path.exists())
                        self.assertNotIn('fake secret',json.dumps(r))
                        self.assertEqual(json.loads((Path(r['run_dir'])/'result.json').read_text(encoding='utf8'))['status'],'blocked_worker_exit_unknown')
                    finally:
                        # Explicitly recover only this test's isolated simulated locks.
                        lease.local_lock_path.unlink(missing_ok=True)
                        lease.host_lock_path.unlink(missing_ok=True)
    def test_fake_worker_completion_is_not_business_verification(self):
        code = (
            'import sys,json,pathlib; json.load(sys.stdin); '
            'assert json.loads(pathlib.Path("result.json").read_text(encoding="utf-8"))'
            '["status"] == "worker_launch_pending"; '
            'print(json.dumps({"status":"chain_completed","chain_completed":True,"task_id":1}))'
        )
        with patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',return_value=[sys.executable,'-c',code]):
            r=self.runner.run('inventory',True,5)
        self.assertTrue(r['chain_completed']);self.assertFalse(r['business_verified'])
        from arkbridge.runs import read_run
        self.assertEqual(read_run(self.config, r['run_id']), r)
        self.assertFalse((self.config.output_dir/'controller.lock').exists())
    def test_fake_worker_timeout_receives_stop_request_and_lock_released(self):
        code='import sys,json,time,pathlib; p=json.load(sys.stdin); s=pathlib.Path(p["stop_file"]);\nwhile not s.exists(): time.sleep(.01)\nprint(json.dumps({"status":"stopped","stop_called":True}))'
        with patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',return_value=[sys.executable,'-c',code]):
            r=self.runner.run('inventory',True,.15)
        self.assertEqual(r['status'],'timed_out');self.assertTrue(r['stop_called'])
        self.assertFalse((self.config.output_dir/'controller.lock').exists())
    def test_worker_failure_or_malformed_reply_cannot_complete(self):
        with patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',return_value=[sys.executable,'-c','print("invalid")']):
            r=self.runner.run('inventory',True,3)
        self.assertFalse(r['chain_completed']);self.assertFalse(r['business_verified'])
    def test_worker_launch_failure_has_after_capture_and_structured_error(self):
        with patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',return_value=[str(self.root/'missing.exe')]):
            r=self.runner.run('inventory',True,3)
        self.assertEqual(r['status'],'worker_launch_failed')
        self.assertFalse(r['executed']);self.assertEqual(self.capture.call_count,2)
        self.assertEqual(set(r['observations']),{'before','after'})
    def test_before_after_capture_occurs_under_lease_and_preserves_worker_failure(self):
        def capture():
            self.assertTrue((self.config.output_dir/'controller.lock').exists())
            return {'id':'evidence','image':'evidence.png'}
        self.capture.side_effect=capture
        with patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',return_value=[sys.executable,'-c','print("invalid")']):
            r=self.runner.run('inventory',True,3)
        self.assertEqual(self.capture.call_count,2)
        self.assertEqual(r['observations']['before']['id'],'evidence')
        self.assertEqual(r['observations']['after']['id'],'evidence')
        self.assertEqual(r['status'],'worker_protocol_error')
        self.assertFalse(r['business_verified'])
    def test_capture_failures_do_not_mask_worker_error(self):
        self.capture.side_effect=OSError('capture unavailable')
        with patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',return_value=[sys.executable,'-c','print("invalid")']):
            r=self.runner.run('inventory',True,3)
        self.assertEqual(r['status'],'worker_protocol_error')
        self.assertFalse(r['chain_completed'])
        self.assertEqual(set(r['observation_errors']),{'before','after'})
    def test_worker_environment_and_result_never_include_secrets_or_raw_diagnostics(self):
        secret='fake-private-secret-91827'
        code='import os,sys,json; p=json.load(sys.stdin); forbidden=[k for k in os.environ if any(t in k.upper() for t in ["TOKEN","PASSWORD","API_KEY","DEEPSEEK","ARK_VISION"])]; assert not forbidden,forbidden; sys.stderr.write("'+secret+'"); print(json.dumps({"status":"worker_failed","error":"'+secret+'"}))'
        self.capture.side_effect=OSError(secret)
        with patch.dict('os.environ',{'DEEPSEEK_API_KEY':secret,'ARK_VISION_API_KEY':secret,'OTHER_TOKEN':secret,'PASSWORD':secret}),patch.object(self.runner,'_gui_running',return_value=False),patch.object(self.runner,'_worker_command',return_value=[sys.executable,'-c',code]):
            r=self.runner.run('inventory',True,3)
        self.assertNotIn(secret,json.dumps(r));self.assertTrue(r['stderr_present'])
        self.assertEqual(len(r['stderr_sha256']),64)
        self.assertEqual(r['worker_exit_code'],0)
        self.assertNotIn('worker_stderr_tail',r)
        for p in Path(r['run_dir']).glob('*.json'):
            self.assertNotIn(secret,p.read_text(encoding='utf8'))
    def test_callback_classifier_requires_target_chain_and_no_failure(self):
        self.assertFalse(classify_callbacks([(3,{})],'Award')['chain_completed'])
        self.assertFalse(classify_callbacks([(10002,{'taskchain':'Fight'})],'Award')['chain_completed'])
        self.assertTrue(classify_callbacks([(10002,{'taskchain':'Award'})],'Award')['chain_completed'])
        r=classify_callbacks([(10002,{'taskchain':'Award'}),(10000,{'taskchain':'Award'})],'Award')
        self.assertFalse(r['chain_completed']);self.assertTrue(r['chain_error'])

if __name__=='__main__':unittest.main()


def test_extract_drops_bounded_and_validated():
    from arkbridge.maa_runner import extract_drops
    details = {'drops': [
        {'itemName': '龙门币', 'quantity': 252, 'itemId': '4001', 'dropType': 'NORMAL_DROP'},
        {'itemName': 'RMA70-12', 'quantity': 1, 'itemId': '30103'},
        {'bad': True},
        {'itemName': 'x', 'quantity': '3'},
    ]}
    drops = extract_drops(details, [])
    assert len(drops) == 2
    assert drops[0] == {'item': '龙门币', 'itemId': '4001', 'quantity': 252,
                        'type': 'NORMAL_DROP'}
    assert extract_drops({'drops': 'no'}, drops) == drops
