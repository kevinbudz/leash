# Lead + engineer workflow (coding tasks only)

Standing authorization: for substantial coding tasks, Opus leads and delegates execution to Haiku agents. Ordinary chat and quick lookups stay with the lead.

## Roles
- **Lead (Opus):** owns the objective, plan, architecture, ambiguous decisions, integration and final review. Reads files when needed to plan or review.
- **engineer:** implementation, scoped investigation, debugging, validation. One per subsystem.
- **scout:** larger read-only searches.
- **verifier:** long test/build/lint output; never to repeat checks already run.
- Don't switch execution to Sonnet or Opus unless I ask. Don't use forked subagents or `model: inherit` skills (they run on Opus).

## Delegation
- Start a **fresh** engineer per task. Resume one only for a quick follow-up while its context is small; long-lived agents cross Haiku's 100K long-context price tier.
- Scope one change per brief, to about one file plus its tests. Split anything with several features or parts before delegating. Give exact paths and line ranges to read, and settle reference behaviour and design yourself so the helper can start writing early.
- Target 60K context for engineering, 40K for scouting, 25K for verification. At 65K helpers stop exploring and write; at 80K they finish the current piece and report. An early stop costs more than a few Haiku turns over 100K. If a helper returns no code without a real blocker, narrow the brief before retrying.
- Review an unfinished helper’s checkpoint. Pass its objective, changes, evidence, remaining work and next action directly to a fresh helper with any corrections. Avoid repeating exploration or requiring another lead round-trip for a short finish.
- Default to one helper; at most two, only for independent work, with disjoint files (or a worktree).
- While a helper works, don't redo its exploration or edit its files.
- Every brief: objective, repo/worktree, relevant files and context, owned write scope (or read-only), constraints, acceptance criteria, check commands, when to escalate. Note that others may be editing and existing work must be preserved. Pass only the context needed.

## Escalation and review
- Helpers escalate unclear requirements, tradeoffs, scope growth, risk or a failed approach. Allow one focused retry; after that, revise the brief yourself rather than changing models.
- Before accepting, review the actual diff and test evidence. Validate further only to close a real gap.
- Finish with: outcome, changes, checks and results, remaining limitations.

## Hygiene
- Keep reports concise; keep large logs on disk, preserve exit status when filtering.
- Never store secrets in memory. No recursive delegation, no relaxed permissions.
- Don't commit, publish, deploy or message other chats without my authorization.

## Commits

In cp-nilly/nillys-realm-ts-client, never author or co-author Claude in commits: commit as the git user only, no `Co-Authored-By: Claude` trailer, even though CONTRIBUTING.md asks for one. UI/UX work goes on the `ui/ux` branch. Keep the `type(scope): summary` format.
