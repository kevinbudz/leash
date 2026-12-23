# Setup and measurement

[Back to the readme](../README.md)

## Choose the install

- `./install.sh --dry-run` previews the default installation. `./install.sh`
  installs `engineer`, `scout`, `verifier`, three Python files and `bin/leash`.
  It leaves global instructions and settings alone. Ask Claude to use the named
  subagent or add your own delegation instructions.
- `./install.sh --full` also installs the personal `CLAUDE.md` and settings.
  Use `--full --dry-run` to preview this option.
- `./build.sh` regenerates `cloud.sh`, a self-contained **full** setup script.
- `./sync.sh` mirrors a full live configuration into this checkout. Review
  local edits first. It can remove files under `home/`.

Run `./leash` from the checkout or `"${CLAUDE_CONFIG_DIR:-$HOME/.claude}/bin/leash"`
after installation. The examples below use the checkout.

## Measure the effect

```sh
./leash stats --subagents --days 7
./leash stats --days 7 --json
./leash stats /path/to/project-or-session.jsonl
```

The default source is `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects`.
A directory scan includes nested JSONL files. `--subagents` restricts it to
paths under `subagents/`. A run is one transcript with a Haiku 5.5 request
inside the selected period. With `--days`, records without timestamps are
excluded and peaks cover only the selected period. File counts cover all
scanned files. Repeated request IDs (or message IDs when missing) count once,
using the largest recorded output count.

The report counts runs reaching each threshold, including jumps over it.
Compactions and tool result characters cover **all models** in the selection.
Characters are a rough signal of which tools produce large results. They do
not measure token counts. The JSON report also breaks down token categories.

[Anthropic API rates](https://platform.claude.com/docs/en/about-claude/pricing)
used by the analyzer, in USD per million tokens:

| Model and prompt size | Input | Output | 5m write | 1h write | Cache read |
| --- | ---: | ---: | ---: | ---: | ---: |
| Haiku 5.5 up to 100K | $0.10 | $0.50 | $0.125 | $0.20 | $0.01 |
| Haiku 5.5 over 100K | $0.50 | $2.50 | $0.625 | $1.00 | $0.05 |
| Opus 5.5 and 5.6 | $4 | $20 | $5 | $8 | $0.20 |

The threshold includes fresh input, cache reads and writes. Output is charged
at the selected rate. Writes without a recorded lifetime use the 5-minute
rate. Unsupported models are counted separately and excluded from cost.
The estimate uses standard rates for the whole history. Provider adjustments,
subscription limits and activity missing from the transcript can affect billing.

For a baseline, save the JSON report before installing. Compare similar batches
of completed tasks with and without Leash. Include lead costs, retries and
unfinished work. Opus totals cover every observed priced Opus request. The
analyzer cannot infer which lead turns were handoffs or whether a task succeeded.
The premium is the extra cost of the same tokens over the short rate. Avoiding
that premium may require additional work.

## How the hooks work

Each supplied agent sets its own `autoCompactWindow` to 128,000. In earlier
runs that often triggered compaction near 95K. The actual point can vary.
[Claude Code supports per-agent windows](https://code.claude.com/docs/en/sub-agents#auto-compaction)
from v2.1.296. A model override or a project agent with the same name can
change what runs.

| Agent | Target prompt size | Effort |
| --- | ---: | --- |
| engineer | 60K | xhigh |
| scout | 40K | high |
| verifier | 25K | medium |

These are starting targets. Check whether lower effort leads to more retries
before drawing conclusions about cost. A checkpoint goes in the engineer’s
report so the lead can pass it directly to the next agent without writing
project files.

[`headroom.py`](../home/hooks/headroom.py) uses the last recorded request’s
input count. At 65K it tells the agent to stop exploring and start the main
work. From 80K it asks for the current piece and its checks to be finished, and
tells an agent that has written nothing to write the change instead of
reporting notes. No message counts down to a limit: a premium Haiku turn is
usually far cheaper than the extra Opus turn an early stop causes. Parallel calls
share warning state under `$CLAUDE_CONFIG_DIR/leash/state/` (by default
`~/.claude/leash/state/`). Each file stores a warning threshold and a transcript
offset. A new compaction boundary resets warnings.

| Last prompt | Read lines | Grep results | Bash characters |
| ---: | ---: | ---: | ---: |
| Below 75K | unchanged | unchanged | unchanged |
| 75K–84,999 | 400 | 80 | 12,000 |
| 85K–94,999 | 150 | 40 | 4,000 |
| 95K and up | 60 | 20 | 2,000 |

- [PreToolUse](https://code.claude.com/docs/en/hooks#pretooluse) narrows large
  text reads and searches, keeping smaller explicit requests and offsets.
  Requests still go through Claude Code’s permission checks.
- [PostToolUse](https://code.claude.com/docs/en/hooks#posttooluse) keeps the
  beginning and end of large plain-text Bash output. Each shortened stream
  links to a private, complete copy in Claude’s session scratchpad. Treat these
  temporary files as sensitive. If the scratchpad is unavailable or writing
  fails, the original output passes through. The command and exit status are
  unchanged.
- These limits apply per call. Parallel tools, very long lines, failed commands
  or a missing transcript can still cause overshoot. There is no hard stop.
- [`guard_git.py`](../home/hooks/guard_git.py) catches common accidental
  destructive Git operations by engineers. It is not a sandbox.

## Diagnostics

`./leash doctor` checks the installed files, Claude Code version, user hook
setting and agent declarations. It runs the installed headroom hook on a
temporary synthetic 82K transcript. It does not call a model. To verify actual
hook delivery, create `hooks/headroom.debug` under the config directory, run a
named subagent and inspect the file. It logs numeric usage, warning and
shortening flags, and missing data events. Remove the debug file when done.
Run the automated tests with `python3 -B -m unittest discover -s tests`.

## What is included, and what is not

`home/` mirrors the parts of `~/.claude` that are configuration:

- `CLAUDE.md`, `settings.json`
- `agents/` (subagent definitions)
- `bin/leash`, `hooks/headroom.py`, `hooks/leash_stats.py` and `hooks/guard_git.py`

Excluded, and never copied:

- Credentials and login state: `.credentials.json`, `~/.claude.json`, `settings.local.json`
- Session data: `projects/`, `history.jsonl`, `file-history/`, `sessions/`, `session-env/`, `paste-cache/`
- Skills: `skills/`
- Machine state: `plugins/`, `cache/`, `spares/`, `backups/`

`.gitignore` also blocks `backups/`, `*.debug`, `settings.local.json` and
`.credentials.json`. Check `git status` before every commit anyway.

## Laptop install

```sh
./install.sh --dry-run   # list what would change; writes nothing
./install.sh             # install into ${CLAUDE_CONFIG_DIR:-~/.claude}
```

- A file that would be overwritten is first copied to
  `<target>/backups/claude-config-<timestamp>/`. Re-running with nothing changed
  writes nothing and makes no backups.
- In full mode, `settings.json` is merged with `jq` when a settings file already exists. Repo
  values win for `env`, `model`, `modelSettings`, `theme` and `hooks`. Every
  other key you already have is kept. Without `jq`, the repo copy is written to
  `settings.json.claude-config` for you to merge by hand.
- Run `claude auth login` on a new machine. Login is never part of this repo.

## Cloud sessions

`cloud.sh` is generated from `home/` by `./build.sh`. It is
self-contained: no network fetches and no `jq`. Paste the whole file into the
setup script field of a Claude Code cloud environment. It writes the same files
as `install.sh --full` under `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`.

- It refuses to generate if any file in `home/` contains a literal `/home/kevin`
  path. Fix the file first.
- Regenerate after every change to `home/`, then commit `cloud.sh`.
- Unverified: which user the setup script runs as, and whether it runs before
  Claude starts. Check with `ls ~/.claude/agents` from a cloud session.
- Unverified: the size limit on the setup script field. The generator warns above 100 KB.
- Unlike `install.sh`, the cloud script does not back up or merge. It overwrites
  managed files. If `settings.json` exists and differs from the repo copy, it
  writes the repo copy to `settings.json.claude-config` and leaves yours alone.
- Secrets are never placed in a cloud environment by this repo. Add them in the
  environment's own settings.

## Keeping in sync

For a full install, edit on the live machine (`~/.claude`), then run

```sh
./sync.sh     # copies the live config into home/ (read only on ~/.claude)
git diff      # review
./build.sh    # if home/ changed, regenerate cloud.sh
```

`sync.sh` mirrors `agents/` and `hooks/`, so files removed
upstream are removed here. Older installs without the CLI or analyzer keep the repo copies of those two files. The `## Commits` section in `home/CLAUDE.md` exists
only in this repo; the sync keeps it.

## Notes

- Auto memory (`projects/*/memory/`) is per machine and is not in this repo.
- If you set `CLAUDE_CONFIG_DIR`, export it for both installation and Claude Code.
- Docs: [cloud environments](https://code.claude.com/docs/en/cloud-environments.md),
  [settings](https://code.claude.com/docs/en/settings.md),
  [memory](https://code.claude.com/docs/en/memory.md).
