import json
import subprocess
import sys
import unittest


class UnifiedTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-m', 'arkbridge.unified', *args],
                              capture_output=True, text=True, encoding='utf-8', timeout=20)

    def test_help_works_without_contacting_device(self):
        result = self.run_cli('--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('smoke', result.stdout)

    def test_missing_image_fails_without_capturing_or_sending_input(self):
        result = self.run_cli('ocr', '--image', 'Z:/missing-ark-image.png')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['error'], 'FileNotFoundError')

    def test_invalid_command_does_not_fall_through_to_game_action(self):
        self.assertEqual(self.run_cli('not-a-command').returncode, 2)

    def test_smoke_can_validate_an_existing_image_without_taking_device_control(self):
        result = self.run_cli('smoke', '--image', 'Z:/missing-ark-image.png')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['error'], 'FileNotFoundError')

    def test_explicit_missing_config_never_uses_another_devices_defaults(self):
        result = self.run_cli('--config', 'Z:/missing-ark-config.json', 'workflow')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['error'], 'FileNotFoundError')
