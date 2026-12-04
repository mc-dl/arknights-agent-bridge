"""Prepare and run PRTS copilot jobs with MAA's formation/borrow/trust options.

MAA's copilot JSON accepts these top-level flags, which mirror the GUI checkboxes:
  formation, ignore_requirements, add_trust, support_unit, support_unit_usage
support_unit_usage: 0 never, 1 first time, 2 every time, 3 only when missing.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare(src: Path, dst: Path, *, formation=True, ignore_requirements=True,
            add_trust=True, support_unit=None, support_unit_usage=3) -> dict:
    data = json.loads(src.read_text(encoding='utf-8'))
    data['formation'] = formation
    data['ignore_requirements'] = ignore_requirements
    data['add_trust'] = add_trust
    if support_unit:
        data['support_unit'] = support_unit
        data['support_unit_usage'] = support_unit_usage
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'dst': str(dst), 'stage': data.get('stage_name'), 'difficulty': data.get('difficulty'),
            'opers': [o.get('name') for o in data.get('opers', [])],
            'support_unit': data.get('support_unit')}


def run(job_path: Path, timeout: float = 2400) -> dict:
    cmd = [sys.executable, '-m', 'arkbridge']
    local_config = ROOT / 'config.local.json'
    if local_config.is_file():
        cmd += ['--config', str(local_config)]
    cmd += ['maa-run', 'copilot', '--file', str(job_path.resolve()),
            '--execute', '--timeout', str(timeout)]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                          env=dict(os.environ, PYTHONIOENCODING='utf-8'),
                          encoding='utf-8', errors='replace')
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = {'status': 'unparsed', 'stdout_tail': proc.stdout[-500:],
                   'stderr_tail': proc.stderr[-500:]}
    return payload


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('--src', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--support-unit', default=None)
    parser.add_argument('--no-run', action='store_true')
    args = parser.parse_args()
    info = prepare(Path(args.src), Path(args.out), support_unit=args.support_unit)
    print(json.dumps({'prepared': info}, ensure_ascii=False))
    if args.no_run:
        return 0
    result = run(Path(args.out))
    print(json.dumps({'run': {k: result.get(k) for k in
                              ('status', 'run_id', 'record_path', 'chain_completed',
                               'business_verified', 'core_version', 'error', 'error_category')}},
                     ensure_ascii=False))
    return 0 if result.get('status') == 'chain_completed' and result.get('chain_completed') else 3


if __name__ == '__main__':
    raise SystemExit(main())
