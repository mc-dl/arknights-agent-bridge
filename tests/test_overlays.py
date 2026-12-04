"""Overlay detection tests using synthetic frames built from the real templates."""
from pathlib import Path

from PIL import Image

from arkbridge import overlays


def _frame_with(template_name: str, path: Path) -> Path:
    template = Image.open(overlays.TEMPLATES / template_name).convert('RGB')
    image = Image.new('RGB', (1920, 1080), (15, 15, 20))
    image.paste(template, (700, 455))
    image.save(path)
    return path


def test_detects_sync_dialog(tmp_path):
    frame = _frame_with('overlay_sync.png', tmp_path / 'sync.png')
    found = overlays.detect(frame)
    assert any(item['name'] == 'sync_dialog' for item in found)


def test_detects_announcement(tmp_path):
    template = Image.open(overlays.TEMPLATES / 'overlay_announce.png').convert('RGB')
    image = Image.new('RGB', (1920, 1080), (15, 15, 20))
    image.paste(template, (555, 150))
    frame = tmp_path / 'ann.png'
    image.save(frame)
    assert any(item['name'] == 'announcement' for item in overlays.detect(frame))


def test_plain_screen_has_no_overlay(tmp_path):
    frame = tmp_path / 'plain.png'
    Image.new('RGB', (1920, 1080), (20, 20, 20)).save(frame)
    assert overlays.detect(frame) == []


def test_missing_image_is_empty():
    assert overlays.detect('/no/such/file.png') == []


def test_ensure_ready_dismisses_settlement(tmp_path, monkeypatch):
    import contextlib
    from arkbridge import device, verify

    class FakeDevice:
        def __init__(self, adb_path, serial, out_dir):
            self.taps = []
            self.calls = 0

        def capture(self):
            self.calls += 1
            shot = tmp_path / f'shot_{self.calls}.png'
            shot.write_bytes(b'x')
            return {'image': str(shot)}

        def tap(self, x, y):
            self.taps.append((x, y))

    class FakeLease:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    states = iter([{'status': 'full_clear'}, {'status': 'unknown'}])
    monkeypatch.setattr(device, 'Device', FakeDevice)
    monkeypatch.setattr(device, 'ControllerLease', FakeLease)
    monkeypatch.setattr(verify, 'settlement_check', lambda path: next(states))
    from arkbridge import overlays
    config = type('C', (), {'adb_path': 'adb', 'serial': 's', 'output_dir': tmp_path})()
    result = overlays.ensure_ready(config, tmp_path)
    assert result['status'] == 'ready'
    assert result['settlement_screens_dismissed'] == 1


def test_ensure_ready_plain_screen(tmp_path, monkeypatch):
    import contextlib
    from arkbridge import device, verify

    class FakeDevice:
        def __init__(self, *a, **k):
            pass

        def capture(self):
            shot = tmp_path / 'plain.png'
            shot.write_bytes(b'x')
            return {'image': str(shot)}

        def tap(self, x, y):
            raise AssertionError('must not tap')

    class FakeLease:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(device, 'Device', FakeDevice)
    monkeypatch.setattr(device, 'ControllerLease', FakeLease)
    monkeypatch.setattr(verify, 'settlement_check', lambda path: {'status': 'unknown'})
    from arkbridge import overlays
    config = type('C', (), {'adb_path': 'adb', 'serial': 's', 'output_dir': tmp_path})()
    result = overlays.ensure_ready(config, tmp_path)
    assert result['settlement_screens_dismissed'] == 0
