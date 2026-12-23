#!/usr/bin/env python3
"""Limit bulky tool results and advise subagents using the last billed prompt."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

WARNINGS = (65_000, 75_000, 80_000, 90_000, 95_000, 100_001)
# Prompt size, Read lines, Grep results, Bash characters. These are not token caps.
LIMITS = ((95_000, 60, 20, 2_000), (85_000, 150, 40, 4_000), (75_000, 400, 80, 12_000))
CONFIG = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')


def debug(event, **fields):
    # Opt-in only. Do not record prompts, commands, tool output or file paths.
    log = CONFIG / 'hooks/headroom.debug'
    if log.is_file():
        with log.open('a') as f:
            print(json.dumps(dict(event=event, **fields)), file=f)


def reverse_lines(path):
    """Walk complete JSONL records backwards, even past very large tool results."""
    with path.open('rb') as f:
        pos = f.seek(0, 2)
        parts = []
        while pos:
            size = min(pos, 65536)
            pos -= size
            f.seek(pos)
            chunk = f.read(size)
            end = size
            while True:
                start = chunk.rfind(b'\n', 0, end)
                if start < 0:
                    parts.append(chunk[:end])
                    break
                parts.append(chunk[start + 1:end])
                yield pos + start + 1, b''.join(reversed(parts))
                parts = []
                end = start
        yield 0, b''.join(reversed(parts))


def recent_usage(path):
    """Return newest prompts first, ignoring duplicate content blocks and pre-compaction requests."""
    history = []
    seen = set()
    for offset, line in reverse_lines(path):
        if b'"usage"' not in line and b'compact_boundary' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if row.get('type') == 'system' and row.get('subtype') == 'compact_boundary':
            return history, offset
        msg = row.get('message')
        if row.get('type') != 'assistant' or not isinstance(msg, dict):
            continue
        key = row.get('requestId') or msg.get('id') or offset
        usage = msg.get('usage')
        if not isinstance(key, (str, int)) or key in seen or not isinstance(usage, dict):
            continue
        values = [usage.get(k) or 0 for k in
                  ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')]
        if not all(isinstance(v, int) and v >= 0 for v in values):
            continue
        count = sum(values)
        if count:
            history.append(count)
            seen.add(key)
        if len(history) == 6:  # far enough back to notice a recent compaction
            break
    return history, None


def limited_input(tool, args, limits):
    """Restrict broad text queries. Leave approval to Claude Code's normal checks."""
    _, lines, matches, _ = limits
    if tool == 'Read':
        path = Path(args.get('file_path', ''))
        if 'pages' in args or path.suffix.lower() in {
                '.pdf', '.ipynb', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svgz'}:
            return {}
        field, cap = 'limit', lines
    elif tool == 'Grep':
        field, cap = 'head_limit', matches
    else:
        return {}
    if 0 < (args.get(field) or 0) <= cap:
        return {}
    return {'updatedInput': {**args, field: cap},
            'additionalContext': f'Leash limited {tool} to {field}={cap}. Use offset for more.'}


def short_bash(response, budget, scratch):
    """Only shorten plain-text logs when an exact copy can be kept privately."""
    if not isinstance(response, dict) or response.get('isImage') or not scratch:
        return None
    streams = ('stdout', 'stderr')
    if any(not isinstance(response.get(k), str) for k in streams):
        return None
    if sum(len(response[k]) for k in streams) <= budget:
        return None
    result = response.copy()
    directory = Path(scratch)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep short streams intact and split the remaining space between long streams.
    for k in streams:
        other = 'stderr' if k == 'stdout' else 'stdout'
        cap = max(budget // 2, budget - len(response[other]))
        value = response[k]
        if len(value) <= cap:
            continue
        with tempfile.NamedTemporaryFile(mode='w', dir=directory, prefix='leash-',
                                         suffix='.' + k, encoding='utf-8', delete=False) as f:
            f.write(value)
        notice = f'\n[Leash shortened {k}. Full {len(value)} characters in {f.name}]\n'
        keep = max(2, cap - len(notice))
        result[k] = value[:keep // 3] + notice + value[-(keep - keep // 3):]
    return result


def warning(used):
    """Steer toward finished work. An early stop costs a lead turn, which is worth many
    Haiku turns over 100K, so no band tells an agent with nothing written to quit."""
    prefix = f'Context: ~{used // 1000}K. '
    if used < 80_000:
        return prefix + ('Stop exploring and start the main work now: write the change, run the '
                         'check or draft the findings. This is not a reason to stop or report early.')
    unwritten = 'If the brief asks for changes and you have written none, write them now'
    if used <= 100_000:
        return prefix + (f'Time to finish. {unwritten} instead of reporting notes. Otherwise complete '
                         'the current piece and its checks, then report, listing anything left.')
    return prefix + ('This request was past the 100K Haiku 5.5 price threshold. '
                     f'{unwritten}, check them and report. Otherwise start nothing new: '
                     'finish the immediate fix or check and report.')


def post_tool(path, data):
    # Parallel tool calls share one warning per band. Read under the lock to avoid
    # replacing newer state with an older snapshot. A fresh session has a new path.
    key = hashlib.sha256(str(path.resolve()).encode()).hexdigest()
    directory = CONFIG / 'leash' / 'state'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    output = {}
    with (directory / key).open('a+') as state:
        fcntl.flock(state, fcntl.LOCK_EX)
        history, boundary = recent_usage(path)
        state.seek(0)
        try:
            previous = json.load(state)
        except ValueError:
            previous = {}
        if not isinstance(previous, dict) or not isinstance(previous.get('band', 0), int):
            previous = {}
        band = previous.get('band', 0)
        if boundary is not None and boundary != previous.get('boundary'):
            band = 0
        if not history:
            debug('no_usage')
            return {}
        used = history[0]
        current = max((x for x in WARNINGS if used >= x), default=0)
        if current > band:
            output['additionalContext'] = warning(used)
        updated = {'band': max(current, band) if current else 0,
                   'boundary': boundary if boundary is not None else previous.get('boundary')}
        if previous != updated:
            state.seek(0)
            state.truncate()
            json.dump(updated, state)
    if data.get('tool_name') == 'Bash':
        for threshold, _, _, budget in LIMITS:
            if used >= threshold:
                try:
                    short = short_bash(data.get('tool_response'), budget, data.get('scratchpad_dir'))
                    if short:
                        output['updatedToolOutput'] = short
                except OSError as error:
                    debug('log_unavailable', error=type(error).__name__)
                break
    debug('usage', tokens=used, warning='additionalContext' in output,
          shortened='updatedToolOutput' in output)
    return output


def main():
    data = json.load(sys.stdin)
    agent = data.get('agent_id')
    if not agent or not data.get('transcript_path'):
        return
    path = Path(data['transcript_path'])
    if path.parent.name != 'subagents':
        path = path.with_suffix('') / 'subagents' / f'agent-{agent}.jsonl'
    if not path.is_file():
        debug('missing_transcript')
        return
    event = data.get('hook_event_name', 'PostToolUse')
    output = {}
    if event == 'PreToolUse':
        history, _ = recent_usage(path)
        for limits in LIMITS:
            if history and history[0] >= limits[0]:
                output = limited_input(data.get('tool_name'), data.get('tool_input') or {}, limits)
                break
    elif event == 'PostToolUse':
        output = post_tool(path, data)
    if output:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': event, **output}}))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Fail open without leaking tool input or transcript contents to stderr.
        print(f'Leash could not process this event ({type(error).__name__}). '
              'Run leash doctor.', file=sys.stderr)
