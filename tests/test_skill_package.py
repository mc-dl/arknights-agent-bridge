"""Skill package structure validation (agent-facing deliverable)."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skill'


def test_skill_layout_exists():
    assert (SKILL / 'SKILL.md').is_file()
    assert (SKILL / 'references' / 'capability-map.md').is_file()
    assert (SKILL / 'references' / 'task-contracts.md').is_file()
    assert (SKILL / 'references' / 'runtime-integration.md').is_file()
    assert (SKILL / 'templates').is_dir()


def test_skill_front_matter():
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    assert text.startswith('---')
    assert 'name:' in text.split('---')[1]
    assert 'description:' in text.split('---')[1]


def test_templates_are_json():
    for path in (SKILL / 'templates').rglob('*.json'):
        json.loads(path.read_text(encoding='utf-8'))


def test_validator_passes():
    proc = subprocess.run([sys.executable, str(ROOT / 'tools' / 'validate_skill.py')],
                          capture_output=True, text=True, encoding='utf-8', errors='replace')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'SKILL PACKAGE OK' in proc.stdout
