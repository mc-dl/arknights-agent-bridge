import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arkbridge.config import Config
from arkbridge.bridge import Bridge
from arkbridge.maa import admission_report


class FakeKnowledge:
    def search(self, query, limit=3):
        return [{'text': query, 'source_url': 'https://example.test', 'limit': limit}]

    def lookup(self, table, entity_id):
        return {'name': entity_id, 'table': table}

    def plan_mastery(self, **kwargs):
        return dict(kwargs, can_fund_plan=False)


class FakeDevice:
    def __init__(self, root):
        self.root = root

    def capture(self):
        self.root.mkdir(parents=True, exist_ok=True)
        p = self.root / 'capture.png'
        p.write_bytes(b'fake-png')
        return {'id': 'abc', 'image': str(p.resolve()), 'width': 1920, 'height': 1080,
                'sha256': 'fixture', 'coordinate_frame': 'android_guest_pixels'}


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = Config(dataset_root=self.root / 'dataset',
                             maa_project_root=self.root / 'maa',
                             mastery_project_root=self.root / 'mastery',
                             output_dir=self.root / 'out')
        self.bridge = Bridge(self.config, knowledge=FakeKnowledge(), device=FakeDevice(self.config.output_dir))

    def tearDown(self):
        self.temp.cleanup()

    def test_config_resolves_paths_at_config_location(self):
        p = self.root / 'config.json'
        p.write_text(json.dumps({'dataset_root': 'dataset', 'output_dir': 'runs'}))
        cfg = Config.load(p)
        self.assertEqual(cfg.dataset_root, self.root / 'dataset')
        self.assertEqual(cfg.output_dir, self.root / 'runs')

    def test_only_readonly_tools_are_exposed_and_validate_arguments(self):
        names = {x['function']['name'] for x in self.bridge.schemas()}
        self.assertEqual(names, {'search_knowledge', 'lookup_game_data', 'plan_mastery',
                                'observe_game', 'get_task_state', 'locate_ui', 'maa_status',
                                'preview_daily', 'search_ops', 'plan_craft', 'craft_status',
                                'plan_maa', 'get_run_report', 'list_tasks',
                                'describe_task', 'plan_task'})
        for name, args in [('shell', {}), ('search_knowledge', {'query': 'a', 'command': 'x'}),
                           ('search_knowledge', {'query': 'a', 'limit': True}),
                           ('observe_game', {'serial': 'other'})]:
            with self.assertRaises(ValueError):
                self.bridge.call(name, args)
        result = self.bridge.call('search_knowledge', {'query': '专精', 'limit': 2})
        self.assertEqual(result['matches'][0]['text'], '专精')

    def test_maa_plan_reuses_runner_without_executing(self):
        job = self.root / 'job.json'
        job.write_text('{}', encoding='utf-8')
        with patch('arkbridge.maa_runner.MaaRunner._execute') as execute:
            result = self.bridge.call('plan_maa', {'module': 'copilot', 'filename': str(job),
                                                   'use_sanity_potion': False})
        self.assertEqual(result['status'], 'preview')
        self.assertEqual(result['task_type'], 'Copilot')
        self.assertFalse(result['params']['use_sanity_potion'])
        execute.assert_not_called()
        with self.assertRaises(ValueError):
            self.bridge.call('plan_maa', {'module': 'inventory', 'execute': True})

    def test_observation_is_registered_across_bridge_instances(self):
        result = self.bridge.call('observe_game', {})
        self.assertEqual(self.bridge.image_path(result['id']).name, 'capture.png')
        other = Bridge(self.config, knowledge=FakeKnowledge(), device=FakeDevice(self.config.output_dir))
        self.assertEqual(other.image_path(result['id']), self.bridge.image_path(result['id']))
        with self.assertRaises(KeyError):
            other.image_path('../../anyfile')

    def test_capture_obeys_controller_lock(self):
        from arkbridge.device import ControllerLock
        self.config.output_dir.mkdir(parents=True, exist_ok=True)
        with ControllerLock(self.config.output_dir / 'controller.lock'):
            with self.assertRaises((RuntimeError, FileExistsError)):
                self.bridge.call('observe_game', {})

    def test_locating_requires_configured_vision_and_known_observation(self):
        self.bridge.call('observe_game', {})
        result = self.bridge.call('locate_ui', {'observation_id': 'abc', 'target': '签到'})
        self.assertFalse(result['executed'])
        self.assertEqual(result['error'], 'vision_not_configured')

    def test_existing_maa_entry_is_not_assumed_bluestacks_ready(self):
        entry = self.config.maa_project_root / 'skill/runtime/run_daily_v146.py'
        entry.parent.mkdir(parents=True)
        entry.write_text('def full(): pass')
        result = admission_report(self.config)
        self.assertFalse(result['execution_ready'])
        self.assertTrue(result['legacy_entry_exists'])
        self.assertIn('BlueStacks', ' '.join(result['blockers']))

    def test_vision_coordinates_map_to_valid_inclusive_guest_pixels(self):
        class Vision:
            def complete(self, messages, tools=None):
                return {'content': '{"point":[1000,1000],"bbox":[0,0,1000,1000],"coordinate_space":"image_0_1000"}'}
        self.bridge.vision_client = Vision()
        self.bridge.call('observe_game', {})
        proposal = self.bridge.call('locate_ui', {'observation_id': 'abc', 'target': 'screen'})
        self.assertEqual(proposal['guest_point'], [1919, 1079])
        self.assertEqual(proposal['guest_bbox'], [0, 0, 1919, 1079])
        self.assertFalse(proposal['executed'])

    def test_state_without_observation_is_empty_and_task_lookup_has_consistent_shape(self):
        result = self.bridge.call('get_task_state', {})
        self.assertEqual(result['tasks'], [])
        self.assertEqual(self.bridge.call('get_task_state', {'task_id': 'not_observed'})['tasks'], [])

    def test_preview_daily_module_enum_is_enforced(self):
        for args in ({'module': 'shell'}, {'module': 'run-daily'}, {'module': ''}):
            with self.assertRaises(ValueError):
                self.bridge.call('preview_daily', args)
        with self.assertRaises(ValueError):
            self.bridge.call('preview_daily', {'module': 'free-pull', 'executed': True})

    def test_search_ops_reports_missing_index_instead_of_failing(self):
        result = self.bridge.call('search_ops', {'query': '任务tile坐标'})
        self.assertEqual(result['matches'], [])
        self.assertIn('rebuild-ops', result['note'])

    def test_search_ops_queries_real_index(self):
        from arkbridge.ops_kb import OpsKB
        index = self.config.output_dir.parent / 'ops_index.sqlite'
        kb = OpsKB(index)
        kb.rebuild([Path(__file__).parent / 'fixtures_ops_facts.json'])
        bridge = Bridge(self.config, knowledge=FakeKnowledge(),
                        device=FakeDevice(self.config.output_dir),
                        ops_kb=OpsKB(index))
        result = bridge.call('search_ops', {'query': 'touchscreen 输入编码', 'limit': 2})
        self.assertTrue(result['matches'])
        self.assertIn('touchscreen', result['matches'][0]['text'])


if __name__ == '__main__':
    unittest.main()
