from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from arkbridge.config import Config
from arkbridge.event_runtime import EventBlocked, EventRun
from arkbridge.runs import read_run


class EventRuntimeTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = Config(output_dir=folder / 'runs')
        self.device = Mock()
        self.device.capture.return_value = dict(width=1920, height=1080, id='obs_fixture')
        self.enterContext(patch('arkbridge.event_runtime.Device', return_value=self.device))

    def test_preview_and_gui_block_send_no_input(self):
        for execute in (False, True):
            with self.subTest(execute=execute):
                with patch('arkbridge.event_runtime._maa_gui_running', return_value=True), \
                     self.assertRaises(EventBlocked), \
                     EventRun(self.config, 'test', execute=execute) as run:
                    run.tap(10, 20)
                self.assertEqual(read_run(self.config, run.report['run_id'])['status'], 'blocked')
        self.device.tap.assert_not_called()

    def test_uncertain_input_is_persisted_for_review(self):
        self.device.tap.side_effect = OSError
        with patch('arkbridge.event_runtime._maa_gui_running', return_value=False), \
             self.assertRaises(OSError), EventRun(self.config, 'test', execute=True) as run:
            run.tap(10, 20)
        saved = read_run(self.config, run.report['run_id'])
        self.assertEqual(saved['status'], 'needs_review')
        self.assertEqual(saved['active_action']['args'], [10, 20])
        self.device.tap.assert_called_once()

    def test_copilot_records_child_report_and_disables_potions(self):
        with patch('arkbridge.event_runtime.MaaRunner') as maa, \
             EventRun(self.config, 'test', execute=True) as run:
            maa.return_value.run.return_value = dict(executed=True, run_id='maa_test',
                                                      status='chain_completed')
            run.copilot(Path('job.json'))
        self.assertFalse(maa.return_value.run.call_args.kwargs['params']['use_sanity_potion'])
        self.assertEqual(run.report['actions'][0]['result']['run_id'], 'maa_test')

    def test_exact_stage_id_ignores_a_longer_id_with_same_prefix(self):
        with EventRun(self.config, 'test', execute=False) as run, \
             patch.object(run, 'text', return_value=[('OS-10', 0, 0, 1), ('OS-1', 1, 2, 1)]):
            self.assertEqual(run.find('OS-1', exact=True), (1, 2, 'OS-1'))
