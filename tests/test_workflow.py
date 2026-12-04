import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

from arkbridge.config import Config
from arkbridge.maa_runner import MaaRunner


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Config(output_dir=Path(self.tmp.name) / 'runs')

    def test_preview_builds_concrete_plans_without_device_or_output(self):
        from arkbridge.workflow import run_workflow
        result = run_workflow(self.config)
        self.assertEqual(result['status'], 'preview')
        self.assertEqual([x['task_type'] for x in result['plans']], ['Depot', 'Award'])
        self.assertFalse(result['executed'])
        self.assertFalse(self.config.output_dir.exists())

    def test_duplicate_or_out_of_scope_tasks_rejected_before_side_effect(self):
        from arkbridge.workflow import run_workflow
        for modules in ([], ['awards', 'awards'], ['copilot'], ['Fight']):
            with self.subTest(modules=modules), self.assertRaises(ValueError):
                run_workflow(self.config, modules=modules)
        self.assertFalse(self.config.output_dir.exists())

    def test_failed_preflight_never_executes_task_and_saves_reason(self):
        from arkbridge.workflow import run_workflow
        with patch.object(MaaRunner, '_gui_running', return_value=False), \
             patch('arkbridge.workflow.smoke', return_value={'ok': False, 'steps': {'ocr': {'ok': False}}}), \
             patch.object(MaaRunner, '_execute', side_effect=AssertionError('must not execute')):
            result = run_workflow(self.config, execute=True)
        self.assertEqual(result['status'], 'blocked_preflight')
        self.assertFalse(result['executed'])
        self.assertEqual(json.loads(Path(result['report_path']).read_text(encoding='utf8'))['status'], 'blocked_preflight')

    def test_gui_blocks_before_any_preflight_device_access(self):
        from arkbridge.workflow import run_workflow
        with patch.object(MaaRunner, '_gui_running', return_value=True), \
             patch('arkbridge.workflow.smoke', side_effect=AssertionError('no device access')):
            result = run_workflow(self.config, execute=True)
        self.assertEqual(result['status'], 'blocked_gui_running')
        self.assertFalse(result['executed'])

    def run_with_child(self, code):
        from arkbridge.workflow import run_workflow
        self.config.maa_install_dir = Path(self.tmp.name) / 'maa'
        self.config.adb_path = Path(self.tmp.name) / 'adb.exe'
        for path in (self.config.adb_path, self.config.maa_install_dir / 'MaaCore.dll',
                     self.config.maa_install_dir / 'Python/asst/asst.py'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        with patch.object(MaaRunner, '_gui_running', return_value=False), \
             patch('arkbridge.workflow.smoke', return_value={'ok': True}), \
             patch.object(MaaRunner, '_worker_command', return_value=[sys.executable, '-c', code]), \
             patch('arkbridge.maa_runner.Device.capture', return_value={'image': 'test-boundary.png'}), \
             patch('arkbridge.workflow.scan', return_value={'rows': [['candidate']]}), \
             patch('arkbridge.device.tempfile.gettempdir', return_value=str(Path(self.tmp.name) / 'host')):
            return run_workflow(self.config, execute=True, timeout=5)

    def test_worker_failure_stops_sequence_without_replaying_first_task(self):
        result = self.run_with_child('import sys,json;json.load(sys.stdin);print(json.dumps({"status":"unverified_or_failed","chain_completed":False}))')
        self.assertEqual(result['status'], 'stopped_at_task')
        self.assertEqual(len(result['results']), 1)
        self.assertEqual(result['active_module'], 'inventory')
        self.assertTrue(result['executed'])
        self.assertFalse(result['business_verified'])

    def test_two_successful_workers_save_both_evidence_sets_without_claiming_business_success(self):
        code = '''import sys,json,pathlib,time
p=json.load(sys.stdin)
d={"what":"DepotInfo","taskchain":"Depot","details":{"done":True,"data":json.dumps({"3303":65})}}
pathlib.Path(p["callback_path"]).write_text(json.dumps({"message":20003,"at":time.time(),"details_truncated":False,"details_json_excerpt":json.dumps(d)})+"\\n",encoding="utf8")
print(json.dumps({"status":"chain_completed","chain_completed":True}))
'''
        result = self.run_with_child(code)
        self.assertEqual(result['status'], 'chains_completed_needs_review')
        self.assertEqual([r['module'] for r in result['results']], ['inventory', 'awards'])
        self.assertTrue(all(set(r['ocr_evidence']) == {'before', 'after'} for r in result['results']))
        saved = json.loads(Path(result['report_path']).read_text(encoding='utf8'))
        self.assertFalse(saved['business_verified'])
        self.assertEqual(saved['status'], 'chains_completed_needs_review')
        self.assertEqual(saved['results'][0]['inventory_snapshot']['counts'], {'3303': 65})


if __name__ == '__main__':
    unittest.main()
