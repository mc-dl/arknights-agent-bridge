"""Package the agent-facing skill as a portable ZIP.

Contents (paths inside the archive):

    arknights-agent-bridge-skill/
      SKILL.md
      references/*.md
      templates/*.json
      config.example.json
      README-skill.md

Usage::

    python tools/package_skill.py                  # -> dist/arknights-agent-bridge-skill-<ver>.zip
    python tools/package_skill.py --out some.zip

The version comes from the ``version`` key in SKILL.md front-matter when present,
otherwise ``0.1.0``.
"""
from __future__ import annotations

import argparse
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skill'
DEFAULT_VERSION = '0.1.0'

README = """# arknights-agent-bridge skill

这是 `arknights-agent-bridge` 的 Agent 技能包（Skill）。解压后：

1. 读 `SKILL.md`，按里面的流程调用 `python ark.py tasks ...`
2. 需要工具层时用 `python -m arkbridge ...`
3. 本机配置参见 `config.example.json` 与仓库 `docs/ldplayer-setup.md`

仓库：https://github.com/mc-dl/arknights-agent-bridge
"""


def skill_version() -> str:
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    match = re.search(r'^version:\s*"?([\w.\-]+)"?', text, re.MULTILINE)
    return match.group(1) if match else DEFAULT_VERSION


def build_zip(dest: Path) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    prefix = 'arknights-agent-bridge-skill'
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(SKILL.rglob('*')):
            if path.is_file():
                archive.write(path, f'{prefix}/{path.relative_to(SKILL).as_posix()}')
        example = ROOT / 'config.example.json'
        if example.is_file():
            archive.write(example, f'{prefix}/config.example.json')
        archive.writestr(f'{prefix}/README-skill.md', README)
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description='Package the skill directory as a ZIP')
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()
    dest = args.out or (ROOT / 'dist' / f'arknights-agent-bridge-skill-{skill_version()}.zip')
    path = build_zip(dest)
    print(f'{path} ({path.stat().st_size} bytes)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
