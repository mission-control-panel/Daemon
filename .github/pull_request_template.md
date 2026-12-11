## GitHub Project and issue

- Project URL:
- Issue: Refs #___ (do **not** automatically close before Chief acceptance)
- Worker run ID / branch:
- Risk: Normal / Elevated / Critical

## Scope and implementation

- Approved issue contract and actual changes:
- Decisions made locally versus escalated to Chief:
- Out-of-scope or deferred work (linked issues):

## Acceptance evidence (exact PR head SHA: `________`)

| Criterion | PASS / FAIL / NOT RUN | Proof / command / artifact |
|---|---|---|
| | | |

- OS/runtime/dependency versions:
- Local test commands + exit codes:
- CI check URLs for exact head:
- Security, privacy, licensing and consent review:
- External/hardware/manual checks NOT RUN with reproducible next action:
- Rollback/revert or migration backout:

## Structured handoff

Copy the block from `.agent/handoff-template.yaml` (head SHA, changed files,
checks with PASS/FAIL/NOT RUN + exits, not-run reasons, risks, rollback,
next owner) and fill it in above/below. No evidence = no merge.

## Reviewer and merge gate

- [ ] Worker posted REVIEW HANDOFF in issue and changed role from `worker` to `chief`.
- [ ] Independent Chief reviewed actual diff and acceptance evidence; comment URL:
- [ ] Required CI is green on exact reviewed head SHA.
- [ ] Required human/owner approval for Elevated/Critical scope is tied to this head SHA (or N/A).
- [ ] No unresolved required PR review threads, blocked dependencies or release gates.
- [ ] Deliberate authorized merge only; no unreviewed auto-merge.

## Closeout (Chief fills after merge)

- Merged commit SHA:
- Final issue comment URL:
- GitHub Project Status after authoritative read-back:
