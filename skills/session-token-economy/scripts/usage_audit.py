#!/usr/bin/env python3
"""Offline token-usage audit for Claude Code style session logs (JSONL).

Reads <root>/projects/**/*.jsonl, counts each assistant message once, and
reports where tokens go: by root, project, session, model, sub-agent vs main,
and by context size per call. Standard library only; never sends data anywhere.

Shares use relative cost units (default weights: input 1, cache write 1.25,
cache read 0.1, output 5). They rank consumers; they are not a quota percentage.
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

DEFAULT_WEIGHTS = {'input': 1.0, 'cache_write': 1.25, 'cache_read': 0.1, 'output': 5.0}
BUCKETS = [(50_000, '<50k'), (200_000, '50k-200k'), (500_000, '200k-500k'), (None, '>500k')]
CATEGORIES = ('input', 'cache_write', 'cache_read', 'output')


def parse_ts(value):
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def bucket(context):
    for limit, label in BUCKETS:
        if limit is None or context < limit:
            return label
    return BUCKETS[-1][1]


def read_calls(path, since):
    """Yield one record per assistant message id (streamed duplicates collapse)."""
    calls = {}
    try:
        handle = open(path, encoding='utf-8', errors='replace')
    except OSError:
        return []
    with handle:
        for line in handle:
            if '"usage"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get('message') if isinstance(entry, dict) else None
            if not isinstance(message, dict) or not isinstance(message.get('usage'), dict):
                continue
            stamp = parse_ts(entry.get('timestamp'))
            if stamp is None or stamp < since:
                continue
            usage = message['usage']
            key = message.get('id') or entry.get('uuid') or len(calls)
            calls[key] = dict(
                t=stamp,
                model=message.get('model') or '?',
                session=entry.get('sessionId') or '?',
                sidechain=bool(entry.get('isSidechain')),
                input=int(usage.get('input_tokens') or 0),
                cache_write=int(usage.get('cache_creation_input_tokens') or 0),
                cache_read=int(usage.get('cache_read_input_tokens') or 0),
                output=int(usage.get('output_tokens') or 0),
            )
    return list(calls.values())


def collect(roots, days, now=None):
    since = (now if now is not None else time.time()) - days * 86400
    rows = []
    for label, root in roots:
        base = Path(root).expanduser() / 'projects'
        if not base.is_dir():
            print(f'warning: no projects/ under {root}', file=sys.stderr)
            continue
        for path in base.rglob('*.jsonl'):
            try:
                if path.stat().st_mtime < since:
                    continue
            except OSError:
                continue
            rel = path.relative_to(base).parts
            subagent = 'subagents' in rel
            for call in read_calls(path, since):
                call.update(root=label, project=rel[0] if len(rel) > 1 else '(root)',
                            subagent=subagent or call['sidechain'])
                rows.append(call)
    return rows


def summarize(rows, weights, top):
    def cost(r):
        return sum(r[c] * weights[c] for c in CATEGORIES)

    total = sum(cost(r) for r in rows) or 1.0
    groups = {name: defaultdict(lambda: [0, 0.0]) for name in
              ('root', 'project', 'session', 'model', 'subagent', 'context')}
    tokens = dict.fromkeys(CATEGORIES, 0)
    largest = 0
    for r in rows:
        c = cost(r)
        context = r['input'] + r['cache_write'] + r['cache_read']
        largest = max(largest, context)
        keys = dict(root=r['root'], project=f"{r['root']}/{r['project']}",
                    session=f"{r['root']}/{r['project']}/{r['session']}", model=r['model'],
                    subagent='sub-agent' if r['subagent'] else 'main', context=bucket(context))
        for name, key in keys.items():
            groups[name][key][0] += 1
            groups[name][key][1] += c
        for cat in CATEGORIES:
            tokens[cat] += r[cat]

    def table(name, limit=None):
        items = sorted(groups[name].items(), key=lambda kv: -kv[1][1])
        if limit:
            items = items[:limit]
        return [dict(key=k, calls=v[0], share=round(v[1] / total, 4)) for k, v in items]

    return dict(
        calls=len(rows), tokens=tokens, largest_context=largest,
        cache_write_share_of_context=round(
            tokens['cache_write'] / ((tokens['input'] + tokens['cache_write'] + tokens['cache_read']) or 1), 4),
        weights=weights,
        by_root=table('root'), by_project=table('project', top), top_sessions=table('session', top),
        by_model=table('model'), by_subagent=table('subagent'), by_context=table('context'),
    )


def render(summary):
    out = [f"calls: {summary['calls']}  largest single context: {summary['largest_context']:,} tokens",
           'tokens: ' + '  '.join(f'{k}={v:,}' for k, v in summary['tokens'].items()),
           f"cache-write share of context tokens: {summary['cache_write_share_of_context']:.1%}",
           'shares are relative cost units, not quota percentages']
    for title, name in (('By root', 'by_root'), ('By project', 'by_project'),
                        ('Top sessions', 'top_sessions'), ('By model', 'by_model'),
                        ('Main vs sub-agent', 'by_subagent'), ('By context size per call', 'by_context')):
        out.append(f'\n{title}')
        for row in summary[name]:
            out.append(f"  {row['share']:6.1%}  {row['calls']:>8,} calls  {row['key']}")
    return '\n'.join(out)


def parse_root(value):
    label, sep, path = value.partition('=')
    if not sep:
        label, path = Path(value).expanduser().parent.name or value, value
    return label, path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', action='append', type=parse_root,
                        help='LABEL=PATH to a Claude config dir (repeatable); default ~/.claude')
    parser.add_argument('--days', type=float, default=7.0)
    parser.add_argument('--top', type=int, default=10)
    parser.add_argument('--weights', help='JSON object overriding input/cache_write/cache_read/output weights')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    weights = dict(DEFAULT_WEIGHTS)
    if args.weights:
        weights.update({k: float(v) for k, v in json.loads(args.weights).items() if k in weights})
    roots = args.root or [('default', os.path.join('~', '.claude'))]
    summary = summarize(collect(roots, args.days), weights, args.top)
    print(json.dumps(summary, indent=2) if args.json else render(summary))
    return 0


if __name__ == '__main__':
    sys.exit(main())
