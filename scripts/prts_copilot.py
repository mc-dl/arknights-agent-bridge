"""Query the PRTS copilot server (prts.maa.plus) for Arknights auto-battle jobs.

The MAA GUI talks to https://prts.maa.plus using GET requests, e.g.
/copilot/query?page=1&limit=20&desc=true&orderBy=views[&levelKeyword=...]
and /copilot/get/{id} for the full JSON content.
"""
import json
import sys
import urllib.parse
import urllib.request

BASE = 'https://prts.maa.plus'
UA = 'MAA/6.22 (arkbridge)'


def get(path: str, params: dict | None = None) -> dict:
    url = BASE + path
    if params:
        url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read()
    return json.loads(raw.decode('utf-8', 'replace'))


def query(level_keyword: str = '', page: int = 1, limit: int = 20,
          order_by: str = 'views', desc: bool = True) -> dict:
    params = {'page': page, 'limit': limit, 'desc': str(desc).lower(), 'orderBy': order_by}
    if level_keyword:
        params['levelKeyword'] = level_keyword
    return get('/copilot/query', params)


def job(copilot_id: int) -> dict:
    return get(f'/copilot/get/{copilot_id}')


def summarize(item: dict) -> dict:
    content = item.get('content') or '{}'
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        data = {}
    stage = data.get('stage_name') or data.get('stageId') or ''
    title = (data.get('doc') or {}).get('title', '')
    opers = data.get('opers') or []
    names = [o.get('name', '') for o in opers if isinstance(o, dict)]
    return {'id': item.get('id'), 'stage': stage, 'title': title, 'opers': names,
            'views': item.get('views'), 'rating_level': item.get('rating_level'),
            'rating_ratio': item.get('rating_ratio'), 'upload_time': item.get('upload_time'),
            'available': item.get('available'),
            'challenge': data.get('minimum_required', ''), 'raw_keys': list(data.keys())}


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    keyword = sys.argv[1] if len(sys.argv) > 1 else ''
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    result = query(keyword, limit=limit)
    payload = result.get('data') or {}
    print(f"status={result.get('status_code')} total={payload.get('total')} page={payload.get('page')}")
    for item in payload.get('data', []):
        s = summarize(item)
        print(json.dumps(s, ensure_ascii=False))


if __name__ == '__main__':
    main()
