"""Extra MAA module tests: fight/recruit/mall/startup/close previews and overrides."""
import tempfile
import unittest
from pathlib import Path

from arkbridge.config import Config
from arkbridge.maa_runner import TASKS, MaaRunner


class MaaExtraTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(output_dir=self.root / 'runs', maa_install_dir=self.root / 'maa',
                             adb_path=self.root / 'adb.exe')
        self.config.maa_install_dir.mkdir()
        (self.config.maa_install_dir / 'Python/asst').mkdir(parents=True)
        (self.config.maa_install_dir / 'MaaCore.dll').touch()
        (self.config.maa_install_dir / 'Python/asst/asst.py').touch()
        self.config.adb_path.touch()
        self.runner = MaaRunner(self.config)

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_task_types(self):
        self.assertEqual(TASKS['fight'][0], 'Fight')
        self.assertEqual(TASKS['recruit'][0], 'Recruit')
        self.assertEqual(TASKS['mall'][0], 'Mall')
        self.assertEqual(TASKS['startup'][0], 'StartUp')
        self.assertEqual(TASKS['close'][0], 'CloseDown')

    def test_fight_preview_with_stage(self):
        plan = self.runner.run('fight', params={'stage': 'OS-8', 'times': 2})
        self.assertEqual(plan['task_type'], 'Fight')
        self.assertEqual(plan['params']['stage'], 'OS-8')
        self.assertEqual(plan['params']['times'], 2)
        self.assertFalse(plan['executed'])

    def test_fight_execute_requires_stage(self):
        with self.assertRaises(ValueError):
            self.runner.run('fight', execute=True, params={'stage': '  '})

    def test_fight_rejects_negative_limits(self):
        with self.assertRaises(ValueError):
            self.runner.run('fight', params={'stage': 'OS-8', 'medicine': -1})
        with self.assertRaises(ValueError):
            self.runner.run('fight', params={'stage': 'OS-8', 'stone': -1})

    def test_recruit_override(self):
        plan = self.runner.run('recruit', params={'times': 1, 'refresh': False})
        self.assertEqual(plan['params']['times'], 1)
        self.assertFalse(plan['params']['refresh'])

    def test_rejects_unknown_override_key(self):
        with self.assertRaises(ValueError):
            self.runner.run('recruit', params={'tags': [1]})

    def test_mall_override(self):
        plan = self.runner.run('mall', params={'shopping': False})
        self.assertFalse(plan['params']['shopping'])


    def test_fight_stage_pattern(self):
        for bad in ['..', 'a b', 'OS/8']:
            with self.assertRaises(ValueError):
                self.runner.run('fight', params={'stage': bad})
        plan = self.runner.run('fight', params={'stage': 'act46side_s01'})
        self.assertEqual(plan['params']['stage'], 'act46side_s01')
