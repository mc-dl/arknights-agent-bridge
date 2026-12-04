"""Validate the repo's skill package (agent-facing contract).

Checks:
* ``skill/SKILL.md`` exists and has YAML front-matter with ``name`` + ``description``
* every ``references/*.md`` linked from SKILL.md exists
* ``skill/templates/`` contains only JSON files that parse
* the task names mentioned in ``capability-map.md`` exist in ``arkbridge.tasks``

Usage: ``python tools/validate_skill.py`` (exit 1 on problems).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skill'


def parse_front_matter(text: str) -> dict:
    if not text.startswith('---'):
        return {}
    end = text.find('\n---', 3)
    if end < 0:
        return {}
    block = text[3:end].strip().splitlines()
    data = {}
    for line in block:
        if ':' in line and not line.startswith(' '):
            key, _, value = line.partition(':')
            data[key.strip()] = value.strip().strip('"')
    return data


def linked_references(text: str) -> set[str]:
    return set(re.findall(r'references/([\w.-]+\.md)', text))


def main() -> int:
    problems = []
    skill_md = SKILL / 'SKILL.md'
    if not skill_md.is_file():
        problems.append('missing skill/SKILL.md')
    else:
        text = skill_md.read_text(encoding='utf-8')
        meta = parse_front_matter(text)
        if not meta.get('name'):
            problems.append('SKILL.md front-matter missing name')
        if not meta.get('description'):
            problems.append('SKILL.md front-matter missing description')
        for ref in sorted(linked_references(text)):
            if not (SKILL / 'references' / ref).is_file():
                problems.append(f'missing references/{ref}')

    templates = SKILL / 'templates'
    if templates.is_dir():
        for path in templates.rglob('*'):
            if path.is_file() and path.suffix == '.json':
                try:
                    json.loads(path.read_text(encoding='utf-8'))
                except json.JSONDecodeError as exc:
                    problems.append(f'invalid JSON template {path.name}: {exc}')

    cap = SKILL / 'references' / 'capability-map.md'
    if cap.is_file():
        sys.path.insert(0, str(ROOT))
        from arkbridge import tasks as tasklib
        known = set(tasklib.TASKS)
        for name in re.findall(r'`tasks run ([a-z0-9-]+)', cap.read_text(encoding='utf-8')):
            if name not in known:
                problems.append(f'capability-map references unknown task: {name}')

    if problems:
        print('SKILL PACKAGE INVALID')
        for item in problems:
            print(' -', item)
        return 1
    print('SKILL PACKAGE OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
