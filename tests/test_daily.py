import tempfile
import unittest
from pathlib import Path

from arkbridge.bridge import Bridge
from arkbridge.config import Config
from arkbridge.state import StateStore


class FakeKnowledge:
    def search(self, query, limit=3):
        return []

    def lookup(self, table, entity_id):
        return {'name': entity_id, 'table': table}

    def plan_mastery(self, **kwargs):
        return {'operator_id': kwargs['operator_id'], 'current_mastery': kwargs['current_mastery'],
                'target_mastery': kwargs['target_mastery'], 'can_fund_plan': False,
                'leaf_shortages': {}, 'base_training_seconds': 3600}


class FakeDevice:
    def __init__(self, root):
        self.root = root

    def capture(self):
        self.root.mkdir(parents=True, exist_ok=True)
        p = self.root / 'capture.png'
        p.write_bytes(b'fake-png')
        return {'id': 'abc', 'image': str(p.resolve()), 'width': 1920, 'height': 1080,
                'captured_at': 1762000000.0, 'sha256': 'fixture',
                'coordinate_frame': 'android_guest_pixels'}


class DailyTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = Config(dataset_root=self.root / 'dataset',
                             maa_project_root=self.root / 'maa',
                             mastery_project_root=self.root / 'mastery',
                             output_dir=self.root / 'out')
        self.bridge = Bridge(self.config, knowledge=FakeKnowledge(), device=FakeDevice(self.config.output_dir))
        self.store = StateStore(self.config.output_dir / 'state.sqlite')

    def tearDown(self):
        self.temp.cleanup()

    def _preview(self, module, **extra):
        return self.bridge.call('preview_daily', dict(module=module, **extra))

    def _registered_observation(self):
        return self.bridge.call('observe_game', {})

    def test_checkin_preview_is_dry_run_and_records_pending_evidence(self):
        result = self._preview('activity-checkin')
        self.assertFalse(result['executed'])
        self.assertEqual(result['mode'], 'dry_run')
        self.assertEqual(result['page_identity'], 'none_captured_pending_observation')
        self.assertIsNone(result['observation'])
        self.assertIn('no_active_event', result['legal_terminal_states'])
        row = self.store.get('CN', self.store.game_day(), 'daily/activity-checkin')
        self.assertEqual(row['status'], 'pending')
        self.assertTrue(row['evidence']['recorded_by'] == 'preview_daily')
        self.assertTrue(row['evidence']['recorded_by'], 'pending evidence documents the preview only')

    def test_checkin_preview_with_observation_carries_candidate_metadata(self):
        captured = self._registered_observation()
        result = self._preview('activity-checkin', observation_id=captured['id'])
        observation = result['observation']
        self.assertEqual(observation['observation_id'], 'abc')
        self.assertEqual(observation['width'], 1920)
        self.assertEqual(observation['page_identity'], 'candidate_pending_visual_verification')
        self.assertFalse(result['executed'])
        row = self.store.get('CN', self.store.game_day(), 'daily/activity-checkin')
        self.assertEqual(row['evidence']['observation_id'], 'abc')

    def test_free_pull_never_claims_qualification_and_lists_forbidden_payments(self):
        result = self._preview('free-pull')
        self.assertEqual(result['qualifies'], 'unknown')
        forbidden = result['forbidden_payments']
        self.assertIn('合成玉', forbidden['names'])
        self.assertIn('源石', forbidden['names'])
        self.assertIn('寻访凭证', forbidden['names'])
        self.assertIn('不回退消耗付费资源', forbidden['rule'] + result['anti_repeat_rule'])
        self.assertFalse(result['executed'])
        row = self.store.get('CN', self.store.game_day(), 'daily/free-pull')
        self.assertEqual(row['status'], 'pending')

    def test_mastery_preview_requires_operator_and_plans_hypothetically(self):
        with self.assertRaises(ValueError):
            self._preview('mastery-start')
        result = self._preview('mastery-start', operator_id='char_136_hsguma',
                               skill_index=3, current_mastery=0, target_mastery=3,
                               inventory={'3303': 5, '4001': 100000})
        self.assertEqual(result['plan']['operator_id'], 'char_136_hsguma')
        keys = {step['key'] for step in result['steps']}
        self.assertIn('skill_level_7', keys)
        self.assertIn('training_slot_free', keys)
        self.assertIn('hours_horizon', keys)
        self.assertIn('precondition_missing', result['legal_terminal_states'])
        self.assertFalse(result['executed'])
        row = self.store.get('CN', self.store.game_day(), 'daily/mastery-start/char_136_hsguma')
        self.assertEqual(row['status'], 'pending')
        self.assertEqual(row['evidence']['module'], 'mastery-start')

    def test_preview_does_not_overwrite_completed_evidence(self):
        self.store.update('CN', self.store.game_day(), 'daily/free-pull', 'complete',
                          {'manual': 'already claimed with in-game verification'},
                          updated_at=1700000000.0)
        result = self._preview('free-pull')
        self.assertFalse(result['state_record']['recorded'])
        self.assertIn('explicit reset', result['state_record']['reason'])
        row = self.store.get('CN', self.store.game_day(), 'daily/free-pull')
        self.assertEqual(row['evidence'], {'manual': 'already claimed with in-game verification'})

    def test_repeat_preview_bumps_pending_row_without_duplicating(self):
        first = self._preview('activity-checkin')
        second = self._preview('activity-checkin')
        self.assertTrue(second['state_record']['recorded'])
        self.assertGreaterEqual(second['state_record']['row']['updated_at'],
                                first['state_record']['row']['updated_at'])
        rows = self.store.list_tasks('CN', self.store.game_day())
        self.assertEqual([row['task_id'] for row in rows].count('daily/activity-checkin'), 1)

    def test_observation_id_must_be_registered(self):
        with self.assertRaises(KeyError):
            self._preview('free-pull', observation_id='zzz_unknown')


if __name__ == '__main__':
    unittest.main()
