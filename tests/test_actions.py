import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from arkbridge.actions import run_tap_verified
from arkbridge.config import Config


WIDTH, HEIGHT = 640, 360


class FakeDevice:
    """Sequence-driven fake returning pre-built capture dicts with real image files."""

    def __init__(self, captures):
        self._captures = list(captures)
        self.taps = []

    def capture(self):
        return dict(self._captures.pop(0))

    def tap(self, x, y, kind='tap'):
        self.taps.append((x, y, kind))


def _png(path: Path, furniture_fill=245, body_fill=200, target_style='claimed', anim=False, seed=0):
    """Render a synthetic game page: white furniture strips + darker body."""
    image = Image.new('L', (WIDTH, HEIGHT), body_fill)
    px = image.load()
    for x in range(WIDTH):
        for y in range(112):
            px[x, y] = furniture_fill
    # decorative animated-style shimmer in the body right of the rail
    for x in range(572, WIDTH):
        for y in range(117, HEIGHT):
            if (x * 7 + y * 13) % 61 == 0:
                px[x, y] = min(255, body_fill + 20)
    if anim:
        # emulate a fully animated background (like the home page): noise
        # everywhere except the static anchor zone used by the caller
        import hashlib
        for x in range(WIDTH):
            for y in range(112, HEIGHT):
                if (x * 31 + y * 17) % 5 == 0 and not (550 <= x < 660 and 150 <= y < 260):
                    px[x, y] = (hashlib.sha256(f'{x}:{y}:{seed}'.encode()).digest()[0] % 128) + 60
    # the claim button around (600, 200), fully right of the static rail
    if target_style == 'claimed':
        for x in range(565, min(660, WIDTH)):
            for y in range(160, 240):
                px[x, y] = 120
    elif target_style == 'missing':
        for x in range(565, min(660, WIDTH)):
            for y in range(160, 240):
                px[x, y] = 200
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format='PNG')
    return path


class ActionsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = Config(dataset_root=self.root / 'dataset',
                             maa_project_root=self.root / 'maa',
                             mastery_project_root=self.root / 'mastery',
                             output_dir=self.root / 'out')
        import hashlib
        self.registry = self.config.output_dir / 'observation_registry'
        self.registry.mkdir(parents=True)
        reference_path = _png(self.config.output_dir / 'observations' / 'ref.png')
        self.reference = {'id': 'obs_ref', 'image': str(reference_path),
                          'width': WIDTH, 'height': HEIGHT, 'captured_at': 1762000000.0,
                          'sha256': hashlib.sha256(reference_path.read_bytes()).hexdigest(),
                          'coordinate_frame': 'android_guest_pixels'}
        (self.registry / 'obs_ref.json').write_text(json.dumps(self.reference), encoding='utf-8')
        self.counter = [0]

    def tearDown(self):
        self.temp.cleanup()

    def _live_capture(self, target_style='claimed', furniture_fill=245, body_fill=200, anim=False, seed=0):
        self.counter[0] += 1
        path = _png(self.config.output_dir / 'observations' / f'live{self.counter[0]}.png',
                    furniture_fill=furniture_fill, body_fill=body_fill, target_style=target_style,
                    anim=anim, seed=seed)
        import hashlib
        return {'id': f'obs_live{self.counter[0]}', 'image': str(path),
                'width': WIDTH, 'height': HEIGHT, 'captured_at': 1762000005.0 + self.counter[0],
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                'coordinate_frame': 'android_guest_pixels'}

    def test_unknown_or_invalid_arguments_are_rejected(self):
        with self.assertRaises(KeyError):
            run_tap_verified(self.config, 'obs_missing', 10, 10, 'reason here')
        with self.assertRaises(KeyError):
            run_tap_verified(self.config, '../ref', 10, 10, 'reason here')
        with self.assertRaises(ValueError):
            run_tap_verified(self.config, 'obs_ref', WIDTH + 10, 10, 'reason here')
        with self.assertRaises(ValueError):
            run_tap_verified(self.config, 'obs_ref', 10, 10, 'ok')

    def test_registered_image_integrity_is_checked(self):
        Path(self.reference['image']).write_bytes(b'corrupted')
        with self.assertRaises(ValueError):
            run_tap_verified(self.config, 'obs_ref', 10, 10, 'reason here',
                             device=FakeDevice([self._live_capture()]))

    def test_dry_run_default_does_not_tap(self):
        device = FakeDevice([self._live_capture()])
        result = run_tap_verified(self.config, 'obs_ref', 600, 200, 'dry run check', device=device)
        self.assertEqual(result['status'], 'preview')
        self.assertFalse(result['executed'])
        self.assertEqual(device.taps, [])
        record = json.loads(Path(result['record_path']).read_text(encoding='utf-8'))
        self.assertEqual(record['reason'], 'dry run check')
        self.assertTrue(record['identity_check']['identity_ok'])

    def test_page_changed_aborts_before_tap(self):
        device = FakeDevice([self._live_capture(body_fill=180)])
        with patch('arkbridge.actions._maa_gui_running', return_value=False):
            result = run_tap_verified(self.config, 'obs_ref', 600, 200, 'page changed', execute=True, device=device)
        self.assertEqual(result['status'], 'stale_reference')
        self.assertEqual(device.taps, [], 'no input may be sent against a mismatched page')
        record = json.loads(Path(result['record_path']).read_text(encoding='utf-8'))
        self.assertFalse(record['identity_check']['identity_ok'])

    def test_target_missing_aborts_even_when_page_identical(self):
        device = FakeDevice([self._live_capture(target_style='missing')])
        with patch('arkbridge.actions._maa_gui_running', return_value=False):
            result = run_tap_verified(self.config, 'obs_ref', 600, 200, 'target gone', execute=True, device=device)
        self.assertEqual(result['status'], 'stale_reference')
        record = json.loads(Path(result['record_path']).read_text(encoding='utf-8'))
        self.assertTrue(record['identity_check']['crop_0_changed'] == 0)
        self.assertFalse(record['identity_check']['target_plausible'])

    def test_execute_taps_once_and_records_after_evidence(self):
        device = FakeDevice([self._live_capture(), self._live_capture(target_style='missing')])
        with patch('arkbridge.actions._maa_gui_running', return_value=False):
            result = run_tap_verified(self.config, 'obs_ref', 600, 200, 'claim weekly reward', execute=True,
                                      device=device, input_kind='tap')
        self.assertEqual(result['status'], 'tapped')
        self.assertEqual(device.taps, [(600, 200, 'tap')])
        record = json.loads(Path(result['record_path']).read_text(encoding='utf-8'))
        self.assertTrue(record['identity_check']['identity_ok'])
        self.assertTrue(record['executed'])
        self.assertEqual(record['observation_after']['observation_id'], 'obs_live2')

    def test_anchor_rule_passes_on_animated_background(self):
        device = FakeDevice([self._live_capture(anim=True, seed=2), self._live_capture(anim=True, seed=4)])
        with patch('arkbridge.actions._maa_gui_running', return_value=False):
            result = run_tap_verified(self.config, 'obs_ref', 600, 200, 'anim home tile tap',
                                      execute=True, device=device, anchor=(565, 150, 640, 255))
        self.assertEqual(result['status'], 'tapped')
        record = json.loads(Path(result['record_path']).read_text(encoding='utf-8'))
        self.assertEqual(record['identity_check']['method'], 'anchor_crop')
        self.assertTrue(record['identity_check']['identity_ok'])
        self.assertTrue(record['identity_check']['anchor_plausible'])

    def test_anchor_drift_aborts(self):
        device = FakeDevice([self._live_capture(anim=True, seed=3)])
        with patch('arkbridge.actions._maa_gui_running', return_value=False):
            result = run_tap_verified(self.config, 'obs_ref', 600, 200, 'anchor drifted check',
                                      execute=True, device=device, anchor=(0, 150, 400, 260))
        self.assertEqual(result['status'], 'stale_reference')
        record = json.loads(Path(result['record_path']).read_text(encoding='utf-8'))
        self.assertEqual(record['identity_check']['method'], 'anchor_crop')
        self.assertFalse(record['identity_check']['anchor_plausible'])
        self.assertEqual(device.taps, [])

    def test_blocking_maa_gui_never_taps(self):
        device = FakeDevice([self._live_capture()])
        with patch('arkbridge.actions._maa_gui_running', return_value=True):
            result = run_tap_verified(self.config, 'obs_ref', 600, 200, 'gui conflict', execute=True, device=device)
        self.assertEqual(result['status'], 'blocked_maa_gui')
        self.assertEqual(device.taps, [])
        record = json.loads(Path(result['record_path']).read_text(encoding='utf-8'))
        self.assertEqual(record['status'], 'blocked_maa_gui')


if __name__ == '__main__':
    unittest.main()
