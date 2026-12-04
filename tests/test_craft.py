import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from arkbridge.config import Config
from arkbridge.craft import craft_item, craft_status


class CraftTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = Config(output_dir=root / 'runs')
        self.args = (self.config, 'card_vol3', 'skill', 'all', 2)
        templates = root / 'templates'
        templates.mkdir()
        (templates / 'fixture.png').touch()
        (templates / 'index.json').write_text(json.dumps({
            name: {'file': 'fixture.png'} for name in
            ('panel_slot', 'panel_vol3', 'card_vol3', 'plus_btn', 'start_btn', 'popup_title')
        }), encoding='utf-8')

    def test_preview_contacts_no_device(self):
        with patch('arkbridge.craft.Device') as device, patch('arkbridge.craft.ControllerLease') as lease:
            result = craft_item(*self.args, execute=False)
        self.assertEqual(result['status'], 'preview')
        self.assertFalse(result['executed'])
        self.assertFalse(self.config.output_dir.exists())
        device.assert_not_called()
        lease.assert_not_called()

    def replay(self, *, popup_after=False, popup_before=False, maa_running=False):
        device = Mock()
        device.capture.return_value = {'width': 1920, 'height': 1080, 'image': 'frame.png'}
        submissions = []

        def tap(x, y, **kwargs):
            if (x, y) == (999, 999):
                record, = self.config.output_dir.glob('craft_*/report.json')
                submissions.append(json.loads(record.read_text(encoding='utf-8'))['status'])

        def match(config, name, **kwargs):
            popup = popup_before or (popup_after and bool(submissions))
            return {'score': 1.0, 'matched': name != 'popup_title' or popup,
                    'center': (999, 999) if name == 'start_btn' else (10, 10)}

        device.tap.side_effect = tap
        with (patch('arkbridge.craft.Device', return_value=device),
              patch('arkbridge.craft.MaaRunner') as maa,
              patch('arkbridge.templates.locate', side_effect=match),
              patch('arkbridge.craft.time.sleep')):
            maa.return_value._gui_running.return_value = maa_running
            result = craft_item(*self.args, execute=True)
        self.assertEqual(craft_status(self.config, result['run_id']), result)
        return result, submissions, device

    def test_missing_popup_preserves_submission_and_never_repeats_input(self):
        result, submissions, _ = self.replay()
        self.assertEqual(submissions, ['submission_pending'])
        self.assertTrue(result['submitted'])
        self.assertEqual(result['status'], 'needs_review')

    def test_reward_popup_does_not_certify_amount(self):
        result, submissions, _ = self.replay(popup_after=True)
        self.assertEqual(submissions, ['submission_pending'])
        self.assertEqual(result['status'], 'reward_popup_observed')
        self.assertFalse(result['completed'])
        self.assertFalse(result['business_verified'])
        self.assertIsNone(result['confirmed_batches'])

    def test_existing_popup_blocks_submission(self):
        result, submissions, device = self.replay(popup_before=True)
        self.assertFalse(submissions)
        self.assertFalse(result['submission_attempted'])
        self.assertEqual(result['status'], 'blocked')
        device.tap.assert_not_called()

    def test_maa_gui_blocks_all_input(self):
        result, _, device = self.replay(maa_running=True)
        self.assertEqual(result['status'], 'blocked')
        device.tap.assert_not_called()
