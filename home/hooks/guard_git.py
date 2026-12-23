#!/usr/bin/env python3
"""PreToolUse hook (Bash): stops engineers discarding work or making commits.

Blocks the common forms of git commands that rewrite the working tree, index or
history. This catches mistakes; it is not a sandbox (scripts and aliases pass).
"""
import json, re, shlex, sys

BLOCKED = {'reset', 'stash', 'restore', 'checkout', 'switch', 'clean', 'commit',
           'merge', 'rebase', 'pull', 'cherry-pick', 'revert', 'am'}
VALUE_OPTS = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--config-env'}
SHELLS = {'sh', 'bash', 'zsh', 'dash'}


def tokenize(command):
    lex = shlex.shlex(command.replace('\\\n', ' ').replace('\n', ' ; '),
                      posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ''
    return list(lex)


def is_separator(tok):
    return bool(tok) and set(tok) <= set('();<>|&')


def find_blocked(command, depth=0):
    """Return the blocked git subcommand in a shell command, or None."""
    try:
        toks = tokenize(command)
    except ValueError:  # unbalanced quotes, e.g. an apostrophe in a heredoc
        m = re.search(r'(?:^|[\s;&|(`/])git\s+(?:-\S+\s+)*(' + '|'.join(BLOCKED) + r')\b', command)
        return m.group(1) if m else None
    for i, tok in enumerate(toks):
        # Look inside `bash -c "..."`, `eval "..."` and "$(...)".
        before = toks[max(0, i - 3):i]
        nested = ('$(' in tok or '`' in tok or 'eval' in before[-1:] or
                  (before and re.fullmatch(r'-\w*c', before[-1]) and
                   any(t.split('/')[-1] in SHELLS for t in before)))
        if nested and depth < 3:
            hit = find_blocked(tok.replace('$(', ' ( ').replace('`', ' ; '), depth + 1)
            if hit:
                return hit
        if tok.strip('`').split('/')[-1] != 'git':
            continue
        j = i + 1
        while j < len(toks) and toks[j].startswith('-'):
            j += 2 if toks[j] in VALUE_OPTS else 1
        if j >= len(toks):
            continue
        sub, args = toks[j].strip('`'), []
        for t in toks[j + 1:]:
            if is_separator(t):
                break
            args.append(t)
        if sub not in BLOCKED:
            continue
        if sub == 'stash' and args[:1] in (['list'], ['show']):
            continue
        if sub == 'clean' and any(a == '--dry-run' or re.fullmatch(r'-[a-zA-Z]*n[a-zA-Z]*', a)
                                  for a in args):
            continue
        return sub
    return None


def main():
    command = (json.load(sys.stdin).get('tool_input') or {}).get('command') or ''
    sub = find_blocked(command)
    if sub:
        print(f'Blocked: engineers may not run `git {sub}`; others may have work in this tree. '
              'Undo your own changes with targeted edits, or report to the lead if this is needed. '
              'Do not work around this block.', file=sys.stderr)
        sys.exit(2)


if __name__ == '__main__':
    main()
