#!/usr/bin/env python
"""Reject commits whose message is not detailed enough.

The team convention (docs/records/commit-style.md) requires a subject line plus a
Chinese body with the sections 背景 / 改动 / 关键决策 / 验证 / 影响与风险 / 后续.
A commit whose body is empty is exactly what this hook blocks, because those are
impossible to review later.

Usage:
  python scripts/check_commit_msg.py .git/COMMIT_EDITMSG
  # exit 0 = accept, exit 1 = reject with an explanation on stderr

Install as a hook (per clone, not committed):
  cp scripts/check_commit_msg.py .git/hooks/commit-msg   # plus the sh shim below
  # .git/hooks/commit-msg:
  #   #!/bin/sh
  #   exec python "$(dirname "$0")/../../scripts/check_commit_msg.py" "$1"

Bypass for genuinely trivial commits (use sparingly):
  git commit --no-verify -m "chore: 修正错别字"
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SECTIONS = ("背景", "改动", "关键决策", "验证", "影响与风险", "后续")
MIN_BODY_LINES = 3
MIN_SECTIONS = 2
MERGE = re.compile(r"^(Merge |Revert |fixup! |squash! )")
# Files the message claims to have changed, e.g. docs/records/foo.md or tools/bar.py.
PATH_IN_MESSAGE = re.compile(r"(?<![\w/.-])((?:docs|tools|server|datasets|tests|prompts|scripts|arkbridge)[/\\][\w./-]+\.(?:md|py|sh|json|jsonl|yml|yaml))")


def mentioned_paths(message: str) -> list[str]:
    """Return repository-relative paths the commit message refers to."""
    seen: list[str] = []
    for match in PATH_IN_MESSAGE.finditer(message):
        path = match.group(1).replace("\\\\", "/")
        if path not in seen:
            seen.append(path)
    return seen


def staged_paths() -> list[str]:
    """Paths staged for this commit; empty list when git is unavailable."""
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        if result.returncode != 0:
            return []
        return [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []


def unstaged_mentions(message: str) -> list[str]:
    """Mentioned paths that are not part of this commit.

    A message that names a file it did not change makes history misleading: the reader
    trusts the message, greps for that file in the diff, and finds nothing. We warn rather
    than block because referencing another file can be legitimate context.
    """
    staged = set(staged_paths())
    if not staged:
        return []
    return [path for path in mentioned_paths(message) if path not in staged]
ALLOW_SHORT = ("chore: 修正错别字", "chore: bump version")


def failures(message: str) -> list[str]:
    lines = message.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ["提交信息为空"]
    subject = lines[0].strip()
    if not subject:
        return ["缺少标题行"]
    if len(subject) > 120:
        return [f"标题过长（{len(subject)} 字符，建议 ≤120）"]
    if MERGE.match(subject):
        return []
    if any(subject.startswith(prefix) for prefix in ALLOW_SHORT):
        return []

    body = "\n".join(lines[1:])
    body_lines = [line for line in body.splitlines() if line.strip()]
    problems: list[str] = []
    if len(body_lines) < MIN_BODY_LINES:
        problems.append(f"正文只有 {len(body_lines)} 行（至少 {MIN_BODY_LINES} 行）")
    found = [section for section in SECTIONS if section in body]
    if len(found) < MIN_SECTIONS:
        problems.append(
            f"正文缺少规范小节（找到 {found or '无'}，至少需要 {MIN_SECTIONS} 个：{' / '.join(SECTIONS)}）"
        )
    if "TODO" in body.upper() and len(body_lines) < 8:
        problems.append("正文提到 TODO 但没有展开说明")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: check_commit_msg.py <message-file>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    if not path.is_file():
        print(f"check_commit_msg: 找不到提交信息文件 {path}", file=sys.stderr)
        return 2
    message = path.read_text(encoding="utf-8", errors="replace")
    # Strip git comment lines so the template text does not count as a body.
    message = "\n".join(line for line in message.splitlines() if not line.startswith("#"))
    missing = unstaged_mentions(message)
    if missing:
        print("提交信息提示：以下路径被正文提到，但不在本次改动中：", file=sys.stderr)
        for path in missing:
            print(f"  - {path}", file=sys.stderr)
        print("（这是提醒，不阻止提交；若正文写错了文件请修正后再提交）", file=sys.stderr)

    problems = failures(message)
    if problems:
        print("提交被拒绝：描述不够详细（团队规范 docs/records/commit-style.md）", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("", file=sys.stderr)
        print("需要的结构：标题 + 背景 / 改动 / 关键决策 / 验证 / 影响与风险 / 后续", file=sys.stderr)
        print("确属琐碎提交可临时跳过：git commit --no-verify", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
