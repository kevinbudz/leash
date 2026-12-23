#!/usr/bin/env python3
"""Read-only cost summaries for local Claude Code JSONL transcripts."""
import argparse
import datetime as dt
import json
import os
import re
import statistics
from pathlib import Path

RATES = {'haiku': (0.10, 0.50, 0.125, 0.20, 0.01),
         'opus': (4.0, 20.0, 5.0, 8.0, 0.20)}
THRESHOLDS = (65, 75, 80, 85, 95)
TOKEN_LABELS = ['input', 'output', 'cache_write_5m', 'cache_write_1h', 'cache_read']


def _model_kind(model):
    # Accept provider prefixes/suffixes, but only the explicitly priced snapshots.
    match = re.search(r'(?<![a-z0-9])claude-(haiku-5-5|opus-5-[56])(?![a-z0-9])',
                      (model or '').lower())
    return match.group(1).split('-')[0] if match else None


def _usage(message):
    u = message.get('usage') or {}
    if not isinstance(u, dict):
        raise ValueError('usage is not an object')
    creation = u.get('cache_creation') or {}
    if not isinstance(creation, dict):
        creation = {}
    c5 = u.get('cache_creation_5m_input_tokens', creation.get('ephemeral_5m_input_tokens', 0)) or 0
    c1 = u.get('cache_creation_1h_input_tokens', creation.get('ephemeral_1h_input_tokens', 0)) or 0
    total = u.get('cache_creation_input_tokens', 0) or 0
    c5, c1, total = int(c5), int(c1), int(total)
    c5 += max(0, total - c5 - c1)  # unclassified writes use the 5m rate
    vals = [int(u.get('input_tokens') or 0), int(u.get('output_tokens') or 0), c5, c1,
            int(u.get('cache_read_input_tokens') or 0)]
    if any(v < 0 for v in vals):
        raise ValueError('negative token count')
    return vals


def _cost(tokens, rate):
    return sum(t * r for t, r in zip(tokens, rate)) / 1_000_000


def _tools(row, msg, tool_ids, counts):
    content = msg.get('content')
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict):
            continue
        if row.get('type') == 'assistant' and block.get('type') == 'tool_use':
            name = block.get('name')
            tool_ids[block.get('id')] = name if name in counts else 'Other'
        elif row.get('type') == 'user' and block.get('type') == 'tool_result':
            category = tool_ids.get(block.get('tool_use_id'), 'Other')
            value = block.get('content')
            if isinstance(value, list):
                counts[category] += sum(len(x['text']) for x in value
                                        if isinstance(x, dict) and isinstance(x.get('text'), str))
            elif isinstance(value, str):
                counts[category] += len(value)


def _record(row, result, cutoff, seen, tool_ids):
    """Account for one record. Return prompt length only for priced Haiku calls."""
    if not isinstance(row, dict):
        raise ValueError('row is not an object')
    if cutoff:
        timestamp = row.get('timestamp')
        if not timestamp:
            return
        when = dt.datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        if when < cutoff:
            return
    if row.get('type') == 'system' and row.get('subtype') == 'compact_boundary':
        result['compactions'] += 1
    msg = row.get('message')
    if not isinstance(msg, dict):
        return
    _tools(row, msg, tool_ids, result['tool_result_chars'])
    if row.get('type') != 'assistant' or not msg.get('usage'):
        return
    result['records'] += 1
    identity = row.get('requestId') or msg.get('id')
    tokens = _usage(msg)
    kind = _model_kind(msg.get('model') or row.get('model'))
    prompt = sum(tokens) - tokens[1]
    if identity:
        # Streaming content blocks can repeat a request with a growing output
        # count. Price only the additional output, never the same prompt twice.
        if identity in seen:
            previous = seen[identity]
            if tokens[1] > previous:
                delta = tokens[1] - previous
                seen[identity] = tokens[1]
                result[kind or 'other']['tokens']['output'] += delta
                if kind:
                    _charge(result[kind], kind, prompt, delta * RATES[kind][1] / 1_000_000)
            return
        seen[identity] = tokens[1]
    result['requests'] += 1
    bucket = result[kind or 'other']
    for label, value in zip(TOKEN_LABELS, tokens):
        bucket['tokens'][label] += value
    if not kind:
        result['unsupported'] += 1
        return
    _charge(bucket, kind, prompt, _cost(tokens, RATES[kind]))
    if kind == 'haiku':
        if prompt > 100_000:
            bucket['long_requests'] += 1
        return prompt


def _charge(bucket, kind, prompt, standard):
    bucket['cost'] += standard
    if kind == 'haiku':
        bucket['short_cost'] += standard
        if prompt > 100_000:
            bucket['premium'] += standard * 4
            bucket['cost'] += standard * 4
            bucket['long_spend'] += standard * 5


def analyze(paths, days=None, subagents=False):
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days) if days else None
    haiku = dict(tokens=dict.fromkeys(TOKEN_LABELS, 0), cost=0.0, short_cost=0.0,
                 premium=0.0, long_requests=0, long_spend=0.0)
    result = {
        'files': 0, 'records': 0, 'malformed': 0, 'unsupported': 0, 'requests': 0,
        'compactions': 0, 'haiku': haiku,
        'opus': {'tokens': dict.fromkeys(TOKEN_LABELS, 0), 'cost': 0.0},
        'other': {'tokens': dict.fromkeys(TOKEN_LABELS, 0)},
        'tool_result_chars': dict.fromkeys(('Read', 'Bash', 'Grep', 'Glob', 'Other'), 0),
    }
    peaks = []
    seen = {}
    for path in paths:
        p = Path(path).expanduser()
        for file in sorted(p.rglob('*.jsonl')) if p.is_dir() else [p]:
            if subagents and 'subagents' not in file.parts:
                continue
            result['files'] += 1
            peak = None
            tool_ids = {}
            try:
                with file.open(encoding='utf-8', errors='replace') as stream:
                    for line in stream:
                        try:
                            prompt = _record(json.loads(line), result, cutoff, seen, tool_ids)
                            if prompt is not None:
                                peak = max(peak or 0, prompt)
                        except (ValueError, TypeError, AttributeError, OverflowError):
                            result['malformed'] += 1
            except OSError:
                result['malformed'] += 1
            if peak is not None:
                peaks.append(peak)
    haiku['runs'] = len(peaks)
    haiku['runs_over_100k'] = sum(x > 100_000 for x in peaks)
    haiku['median_peak_input_tokens'] = statistics.median(peaks) if peaks else 0
    result['threshold_replay'] = {
        f'reached_{k}k': sum(x >= k * 1000 for x in peaks) for k in THRESHOLDS
    }
    return result


def _render(stats):
    h = stats['haiku']
    replay = stats['threshold_replay']
    bands = '   '.join(f"{k}K {replay[f'reached_{k}k']}" for k in THRESHOLDS)
    sizes = '   '.join(f'{tool} {n:,}' for tool, n in stats['tool_result_chars'].items())
    return '\n'.join([
        f"Scanned {stats['files']:,} files   {stats['requests']:,} requests   "
        f"{stats['compactions']:,} compactions",
        f"Haiku 5.5    {h['runs']} runs   {h['runs_over_100k']} over 100K   "
        f"{h['median_peak_input_tokens']:,} median peak input tokens",
        f"Runs reaching each threshold    {bands}",
        f"Haiku API estimate    ${h['cost']:.4f} total   ${h['long_spend']:.4f} "
        f"across {h['long_requests']} requests over 100K",
        f"Premium vs identical tokens at short rates    ${h['premium']:.4f}",
        f"Opus 5.5/5.6 API estimate (all observed)    ${stats['opus']['cost']:.4f}",
        f"Tool result characters (all models)    {sizes}",
        f"Unpriced requests {stats['unsupported']}   Malformed records or unreadable files {stats['malformed']}",
    ])


def main(argv=None):
    parser = argparse.ArgumentParser(prog='leash stats', description=__doc__)
    base = os.environ.get('CLAUDE_CONFIG_DIR') or '~/.claude'
    parser.add_argument('path', nargs='?', default=str(Path(base) / 'projects'),
                        help='transcript or directory (default: Claude projects directory)')
    parser.add_argument('--days', type=int, help='include only records from the last N days')
    parser.add_argument('--subagents', action='store_true', help='only scan subagents/ transcripts')
    parser.add_argument('--json', action='store_true', help='include per-model token breakdowns')
    args = parser.parse_args(argv)
    if args.days is not None and not 1 <= args.days <= 365000:
        parser.error('--days must be between 1 and 365000')
    path = Path(args.path).expanduser()
    if not (path.is_file() or path.is_dir()):
        parser.error(f'no such file or directory: {args.path}')
    stats = analyze([path], args.days, args.subagents)
    print(json.dumps(stats, indent=2) if args.json else _render(stats))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
