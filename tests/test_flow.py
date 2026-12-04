import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arkbridge.config import Config
from arkbridge.flow import load_flow, run_flow
from arkbridge.runs import read_run


class FakeDevice:
    def __init__(self, captures):
        self._captures = list(captures)
        self.taps = []

    def capture(self):
        return dict(self._captures.pop(0))

    def tap(self, x, y, kind='touchscreen'):
        self.taps.append((x, y, kind))


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = Config(dataset_root=self.root / 'd', maa_project_root=self.root / 'm',
                             mastery_project_root=self.root / 'k', output_dir=self.root / 'runs')
        self.config.output_dir.mkdir(parents=True, exist_ok=True)

    def test_settle_step_waits_for_stable_frames(self):
        # frames: moving, moving, then two identical (settled)
        frames = [{'sha256': f'f{i}', 'image': f'f{i}.png'} for i in range(4)]
        device = FakeDevice(frames)
        flow = {'name': 't', 'steps': [
            {'action': 'settle', 'max_wait_ms': 20000, 'threshold': 0.03},
            {'action': 'tap', 'x': 100, 'y': 200, 'reason': 'tap after settle'},
        ]}
        with patch('arkbridge.device.Device', return_value=device), \
             patch('arkbridge.flow._changed_ratio', side_effect=[0.5, 0.01]), \
             patch('arkbridge.flow._fresh_observation', return_value='obs_x'), \
             patch('arkbridge.flow.run_tap_verified') as tap:
            tap.return_value = {'status': 'tapped', 'record_path': 'r.json'}
            result = run_flow(self.config, flow)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['steps'][0]['settled'], True)
        self.assertEqual(device.taps, [])
        tap.assert_called_once()

    def test_min_step_sleep_enforced(self):
        flow = {'name': 't2', 'steps': [
            {'action': 'tap', 'x': 1, 'y': 2, 'after_sleep_ms': 0, 'reason': 'step one here'},
            {'action': 'tap', 'x': 3, 'y': 4, 'after_sleep_ms': 0, 'reason': 'step two here'},
        ]}
        sleeps = []
        with patch('arkbridge.device.Device', return_value=FakeDevice([])), \
             patch('arkbridge.flow._fresh_observation', return_value='obs_y'), \
             patch('arkbridge.flow.run_tap_verified') as tap, \
             patch('arkbridge.flow.time.sleep', side_effect=lambda s: sleeps.append(s)):
            tap.return_value = {'status': 'tapped', 'record_path': 'r.json'}
            run_flow(self.config, flow)
        self.assertEqual(sleeps, [0.5, 0.5], 'every step must wait >=500ms')

    def test_template_tap_honors_maa_ownership(self):
        flow = {'steps': [{'action': 'tap-template', 'template': 'popup_ok'}]}
        device = FakeDevice([])
        with patch('arkbridge.device.Device', return_value=device), \
             patch('arkbridge.flow._maa_gui_running', return_value=True):
            result = run_flow(self.config, flow, execute=True)
        self.assertEqual(result['status'], 'paused_blocked_maa_gui')
        self.assertFalse(result['executed'])
        self.assertFalse(result['resumable'])
        self.assertEqual(device.taps, [])

    def test_interrupted_input_preserves_checkpoint_without_replaying(self):
        flow = {'steps': [{'x': 1, 'y': 2}, {'x': 3, 'y': 4}, {'x': 5, 'y': 6}]}

        def tap(*args, **kwargs):
            path, = self.config.output_dir.glob('flow_*/report.json')
            report = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(report['status'], 'input_pending')
            if report['active_step'] == 2:
                raise OSError('input outcome unknown')
            return {'status': 'tapped', 'record_path': 'action.json'}

        with patch('arkbridge.flow._fresh_observation', return_value='obs_fixture'), \
             patch('arkbridge.flow.run_tap_verified', side_effect=tap) as action, \
             patch('arkbridge.flow.time.sleep'):
            result = run_flow(self.config, flow, execute=True)
        self.assertEqual(action.call_count, 2)
        self.assertEqual(result['status'], 'needs_review')
        self.assertEqual(result['active_step'], 2)
        self.assertEqual(len(result['steps']), 1)
        self.assertTrue(result['input_uncertain'])
        self.assertEqual(read_run(self.config, result['run_id']), result)


if __name__ == '__main__':
    unittest.main()
