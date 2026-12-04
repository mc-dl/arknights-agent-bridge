"""Settlement verification tests: star counting and run linkage."""
import json
from pathlib import Path

from PIL import Image

from arkbridge import verify


def _stage_image(path: Path, filled: int, size=(1920, 1080)) -> Path:
    image = Image.new('RGB', size, (20, 20, 30))
    for index, (x, y) in enumerate(verify.STAR_CENTERS):
        color = (40, 170, 200) if index < filled else (30, 30, 45)
        for dx in range(-14, 15):
            for dy in range(-14, 15):
                if abs(dx) + abs(dy) <= 20:
                    image.putpixel((x + dx, y + dy), color)
    image.save(path)
    return path


def test_counts_filled_stars(tmp_path):
    path = _stage_image(tmp_path / 'stage.png', filled=3)
    result = verify.count_stars(path)
    assert result['stars'] == 3


def test_zero_stars_is_unknown_not_defeat(tmp_path):
    path = _stage_image(tmp_path / 'stage.png', filled=0)
    assert verify.count_stars(path)['stars'] == 0
    run = tmp_path / 'maa_zero'
    run.mkdir()
    import json
    (run / 'result.json').write_text(json.dumps({'observations': {'after': {'image': str(path)}}}),
                                     encoding='utf-8')
    result = verify.settle_from_run(run)
    assert result['status'] == 'unknown'
    assert result['business_verified'] is False


def test_settle_from_run_links_after_image(tmp_path):
    image = _stage_image(tmp_path / 'after.png', filled=3)
    run = tmp_path / 'maa_run'
    run.mkdir()
    (run / 'result.json').write_text(json.dumps({
        'observations': {'after': {'image': str(image)}},
    }), encoding='utf-8')
    result = verify.settle_from_run(run)
    assert result['stars'] == 3
    assert result['status'] == 'full_clear'


def test_settle_without_after_image_is_unknown(tmp_path):
    run = tmp_path / 'maa_run'
    run.mkdir()
    (run / 'result.json').write_text(json.dumps({'observations': {}}), encoding='utf-8')
    assert verify.settle_from_run(run)['status'] == 'unknown'


def test_verify_run_uses_task_ledger(tmp_path):
    image = _stage_image(tmp_path / 'after.png', filled=3)
    maa = tmp_path / 'maa_x'
    maa.mkdir()
    (maa / 'result.json').write_text(json.dumps({
        'observations': {'after': {'image': str(image)}},
    }), encoding='utf-8')
    from arkbridge import ledger as runlib
    run = runlib.new_run('maa-fight', {'stage': 'OS-8'}, tmp_path)
    (run.artifacts_dir).mkdir(parents=True, exist_ok=True)
    (run.artifacts_dir / 'stdout.log').write_text(json.dumps({'run_dir': str(maa)}), encoding='utf-8')
    from arkbridge import tasks
    result = tasks.verify_run(run.root)
    assert result['observation_readable'] is True
    assert result['stars'] == 3


def _settlement_image(path, filled=3):
    image = Image.new('RGB', (1920, 1080), (10, 10, 15))
    for index, (x, y) in enumerate(verify.SETTLEMENT_STARS):
        color = (40, 170, 200) if index < filled else (25, 25, 35)
        for dx in range(-30, 31):
            for dy in range(-30, 31):
                if abs(dx) + abs(dy) <= 40:
                    image.putpixel((x + dx, y + dy), color)
    image.save(path)
    return path


def test_settlement_check_verified(tmp_path, monkeypatch):
    path = _settlement_image(tmp_path / 'frame.png', filled=3)
    monkeypatch.setattr(verify, '_title_score', lambda image: 0.9)
    result = verify.settlement_check(path)
    assert result['business_verified'] is True
    assert result['stars'] == 3
    assert result['status'] == 'full_clear'


def test_settlement_check_requires_title(tmp_path, monkeypatch):
    path = _settlement_image(tmp_path / 'frame.png', filled=3)
    monkeypatch.setattr(verify, '_title_score', lambda image: 0.1)
    result = verify.settlement_check(path)
    assert result['business_verified'] is False
    assert result['status'] == 'unknown'


def test_settlement_check_detects_defeat(tmp_path):
    template = Image.open(verify.DEFEAT_TEMPLATE).convert('RGB')
    image = Image.new('RGB', (1920, 1080), (10, 10, 15))
    image.paste(template, (700, 380))
    path = tmp_path / 'failed.png'
    image.save(path)
    result = verify.settlement_check(path)
    assert result['status'] == 'defeat'
    assert result['business_verified'] is False


def test_settle_from_run_detects_defeat_after_image(tmp_path):
    template = Image.open(verify.DEFEAT_TEMPLATE).convert('RGB')
    image = Image.new('RGB', (1920, 1080), (10, 10, 15))
    image.paste(template, (700, 380))
    shot = tmp_path / 'after_failed.png'
    image.save(shot)
    run = tmp_path / 'maa_failed'
    run.mkdir()
    import json
    (run / 'result.json').write_text(json.dumps({
        'observations': {'after': {'image': str(shot)}},
    }), encoding='utf-8')
    result = verify.settle_from_run(run)
    assert result['status'] == 'defeat'
    assert result['business_verified'] is False


def test_settle_groups_multiple_battles(tmp_path, monkeypatch):
    frames = []
    for battle in (1, 2):
        shot = tmp_path / f'settlement_b{battle}_1_0.png'
        Image.new('RGB', (1920, 1080), (0, 0, 0)).save(shot)
        frames.append(str(shot))
    run = tmp_path / 'maa_multi'
    run.mkdir()
    import json
    (run / 'result.json').write_text(json.dumps({
        'params': {'stage': 'OS-8', 'times': 2},
        'settlement_frames': frames,
    }), encoding='utf-8')
    monkeypatch.setattr(verify, 'settlement_check',
                        lambda path: {'status': 'full_clear', 'stars': 3,
                                      'business_verified': True, 'scope': 'settlement_page'})
    result = verify.settle_from_run(run)
    assert len(result['settlements']) == 2
    assert result['business_verified'] is True
    assert result['battle']['times'] == 2


def test_settle_marks_failed_battle_index(tmp_path, monkeypatch):
    frames = []
    for battle in (1, 2):
        shot = tmp_path / f'settlement_b{battle}_1_0.png'
        Image.new('RGB', (1920, 1080), (0, 0, 0)).save(shot)
        frames.append(str(shot))
    run = tmp_path / 'maa_partial'
    run.mkdir()
    import json
    (run / 'result.json').write_text(json.dumps({
        'params': {'stage': 'OS-8', 'times': 2},
        'settlement_frames': frames,
    }), encoding='utf-8')

    def fake_check(path):
        second = 'settlement_b2_' in str(path)
        return {'status': 'defeat' if second else 'full_clear', 'stars': 0 if second else 3,
                'business_verified': not second, 'scope': 'settlement_page'}

    monkeypatch.setattr(verify, 'settlement_check', fake_check)
    result = verify.settle_from_run(run)
    assert result['failed_battles'] == [2]
    assert result['status'] == 'partial'
    assert result['business_verified'] is False


def test_after_image_never_promotes_business(tmp_path, monkeypatch):
    shot = tmp_path / 'after_success.png'
    Image.new('RGB', (1920, 1080), (10, 10, 15)).save(shot)
    run = tmp_path / 'maa_after'
    run.mkdir()
    import json
    (run / 'result.json').write_text(json.dumps({
        'params': {'stage': 'OS-8', 'times': 1},
        'observations': {'after': {'image': str(shot)}},
    }), encoding='utf-8')
    monkeypatch.setattr(verify, 'settlement_check',
                        lambda path: {'status': 'full_clear', 'stars': 3,
                                      'business_verified': True,
                                      'scope': 'settlement_page'})
    result = verify.settle_from_run(run)
    assert result['scope'] == 'after_page'
    assert result['business_verified'] is False
