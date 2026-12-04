"""Aggregate captions into a page->button coordinate map (majority vote per button name).

Reads captions.jsonl, groups by page name, clusters button coordinates within
tolerance, writes data/kb/page_map.json + a RAG-friendly facts file.
"""
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(r'<REPO_ROOT>')
SRC = ROOT / 'data/dataset/captions.jsonl'
OUT_JSON = ROOT / 'data/kb/page_map.json'
OUT_FACTS = ROOT / 'data/kb/page_map_facts.json'
CLUSTER_PX = 90


def cluster(points):
    """Group (x, y) points into clusters within CLUSTER_PX, return centroids + counts."""
    clusters = []
    for x, y in points:
        for cluster_entry in clusters:
            if abs(cluster_entry['x'] - x) <= CLUSTER_PX and abs(cluster_entry['y'] - y) <= CLUSTER_PX:
                cluster_entry['pts'].append((x, y))
                cluster_entry['x'] = statistics.median(p[0] for p in cluster_entry['pts'])
                cluster_entry['y'] = statistics.median(p[1] for p in cluster_entry['pts'])
                break
        else:
            clusters.append({'x': x, 'y': y, 'pts': [(x, y)]})
    return [c for c in clusters if len(c['pts']) >= 2]


def main():
    pages = defaultdict(lambda: defaultdict(list))
    captioned = 0
    for line in SRC.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        caption = record.get('caption')
        if not isinstance(caption, dict):
            continue
        captioned += 1
        page = (caption.get('page') or '').strip()
        if not page:
            continue
        for button in caption.get('key_buttons') or []:
            name = (button.get('name') or '').strip()
            x, y = button.get('x'), button.get('y')
            if not name or not isinstance(x, int) or not isinstance(y, int):
                continue
            if not (0 <= x < 1920 and 0 <= y < 1080):
                continue
            pages[page][name].append((x, y))

    page_map = {}
    for page, buttons in sorted(pages.items()):
        entries = []
        for name, points in sorted(buttons.items()):
            for cluster_entry in cluster(points):
                entries.append({'button': name, 'x': int(cluster_entry['x']),
                                'y': int(cluster_entry['y']), 'votes': len(cluster_entry['pts'])})
        entries.sort(key=lambda e: -e['votes'])
        if entries:
            page_map[page] = entries[:12]

    OUT_JSON.write_text(json.dumps(page_map, ensure_ascii=False, indent=2), encoding='utf-8')

    facts = []
    for index, (page, entries) in enumerate(sorted(page_map.items(),
                                                   key=lambda kv: -sum(e['votes'] for e in kv[1]))):
        if index >= 12:  # keep the most-seen pages as retrieval facts
            break
        lines = '；'.join(f"{e['button']}({e['x']},{e['y']})×{e['votes']}" for e in entries)
        facts.append({'id': f'page_map_{index+1:02d}',
                      'title': f'{page} 页面按钮坐标表（多帧投票）',
                      'tags': ['页面坐标', page, '按钮定位'],
                      'text': f'{page} 页实测按钮位置（194 张标注投票，格式 名称(x,y)×票数）：{lines}。'
                              '坐标取自 1920×1080 guest 像素；点击前仍应做轮廓校验。'})
    OUT_FACTS.write_text(json.dumps({'schema': 'arkbridge.ops_facts.v1', 'facts': facts},
                                    ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'captioned={captioned} pages={len(page_map)} facts={len(facts)}')
    for f in facts[:3]:
        print(' -', f['title'])


if __name__ == '__main__':
    main()
