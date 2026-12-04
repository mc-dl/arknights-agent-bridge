"""List/download PRTS copilot jobs for a stage and audit their requirements.

Usage:
  python scripts/prts_jobs.py list act55side_ex07 [pages]
  python scripts/prts_jobs.py get <job_id> [outfile]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prts_copilot import get, query  # noqa: E402

BANNED_BOTH = ('遥', '结城理')


def describe(item: dict) -> dict:
    try:
        data = json.loads(item.get('content') or '{}')
    except json.JSONDecodeError:
        data = {}
    doc = data.get('doc') or {}
    opers = [o.get('name', '') for o in (data.get('opers') or []) if isinstance(o, dict)]
    difficulty = data.get('difficulty') or ''
    return {'id': item.get('id'),
            'stage': data.get('stage_name') or data.get('stageId') or '',
            'title': doc.get('title', ''),
            'details': (doc.get('details') or '')[:60],
            'difficulty': difficulty,
            'opers': opers,
            'n_opers': len(opers),
            'needs_yao': '遥' in opers,
            'needs_yuki': '结城理' in opers,
            'both_banned': ('遥' in opers and '结城理' in opers),
            'views': item.get('views'),
            'rating_level': item.get('rating_level'),
            'upload_time': item.get('upload_time'),
            'min_req': data.get('minimum_required', '')}


def cmd_list(stage: str, pages: int):
    rows = []
    for page in range(1, pages + 1):
        result = query(stage, page=page, limit=50, order_by='views', desc=True)
        payload = result.get('data') or {}
        items = payload.get('data') or []
        if not items:
            break
        for item in items:
            rows.append(describe(item))
    rows.sort(key=lambda r: -(r['views'] or 0))
    print(f'stage={stage} jobs={len(rows)}')
    for r in rows:
        flag = 'BOTH-BANNED' if r['both_banned'] else ('1-borrow' if (r['needs_yao'] or r['needs_yuki']) else 'no-borrow')
        print(f"{r['id']}\t{r['difficulty'] or '?'}\t{r['n_opers']}人\t{flag}\t"
              f"★{r['rating_level']}\t{r['views']}view\t{r['title'][:44]}\t| {'、'.join(r['opers'])}")
    return rows


def cmd_get(job_id: int, outfile: str | None):
    item = get(f'/copilot/get/{job_id}')
    data = item.get('data') or {}
    content = data.get('content') or ''
    parsed = json.loads(content) if content else {}
    target = Path(outfile) if outfile else Path('data/copilot') / f'copilot_{job_id}.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding='utf-8')
    info = describe({'content': content, **data})
    print(json.dumps({'saved': str(target), **info}, ensure_ascii=False))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    cmd = sys.argv[1]
    if cmd == 'list':
        cmd_list(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2)
    elif cmd == 'get':
        cmd_get(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        raise SystemExit('usage: list <stage> [pages] | get <id> [outfile]')


if __name__ == '__main__':
    main()
