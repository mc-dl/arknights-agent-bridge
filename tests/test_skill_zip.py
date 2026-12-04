"""Skill ZIP packaging tests: archive layout and required entries."""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import package_skill  # noqa: E402


def test_build_zip_layout(tmp_path):
    dest = package_skill.build_zip(tmp_path / 'skill.zip')
    assert dest.is_file()
    with zipfile.ZipFile(dest) as archive:
        names = set(archive.namelist())
    prefix = 'arknights-agent-bridge-skill/'
    assert f'{prefix}SKILL.md' in names
    assert f'{prefix}config.example.json' in names
    assert f'{prefix}README-skill.md' in names
    assert any(n.startswith(f'{prefix}references/') for n in names)
    assert any(n.startswith(f'{prefix}templates/') for n in names)


def test_skill_version_default():
    assert package_skill.skill_version()


def test_cli_writes_default_path(tmp_path, monkeypatch):
    out = tmp_path / 'x.zip'
    monkeypatch.setattr(sys, 'argv', ['package_skill.py', '--out', str(out)])
    assert package_skill.main() == 0
    assert out.is_file()
