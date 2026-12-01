---
name: session-token-economy
description: Cut token spend of long-running or delegating AI agents without losing quality. Use when usage or quota is high, sessions run for days, a memory/knowledge layer or "basic RAG" is being considered, or someone proposes a fix for agent cost before measuring it. Covers measurement, session lifecycle, knowledge layers, cache stability, delegation budgets and a quality guardrail.
---

# Session Token Economy

Measure first, then change the biggest driver, then prove quality did not drop. This skill changes how agents are run; it does not authorize interrupting running work, switching accounts, deploying, or editing another owner's configuration.

## 1. Measure the whole fleet before proposing anything

A fix aimed at the wrong consumer is the most common waste. Audit **every** account and entry point (chat bots, background jobs, delegated sub-agents, CI), not the one you happen to look at.

```sh
python scripts/usage_audit.py --root main=~/.claude --days 7 --top 15
python scripts/usage_audit.py --root a=/path/one/.claude --root b=/path/two/.claude --days 7 --json > usage.json
```

Read the output for: share by entry point/project, top sessions, sub-agent share, model mix, and the **context-size buckets** (tokens read per call). Typical findings that matter more than prompt trimming:
- a few long-lived sessions dominate;
- sub-agents fan out without a cap;
- most spend sits in calls that read >200k tokens of context.

Report what was *not* covered (other vendors, other machines). Shares are relative cost units derived from token categories, not a vendor quota percentage; subscription quota formulas are generally unpublished. Re-run the same command after a change to compare.

## 2. Session lifecycle: bounded context, explicit close-out

Long sessions get expensive because every call re-reads the whole history.

- **Compaction threshold** on every heavy project, not only the one you tested: compact (or summarize-and-restart) once context passes a fixed size. Prefer the platform's existing setting over writing a new one — check what is already configured first.
- **Close-out on task completion** (`templates/SESSION_CLOSEOUT.md`): write durable facts back to the project's canonical docs, refresh the retrieval index, record the old session id, then start a **fresh** session.
- A fresh session loads only the **project card** (`templates/PROJECT_CARD.md`) plus the latest log entries, not the previous transcript. Keep old session ids so work can be resumed if the card proves insufficient.
- Never cut a running task to apply a new rule; new limits apply from the next run.

## 3. Knowledge layers: one source of truth

| Layer | What lives there | Rule |
| --- | --- | --- |
| Canonical docs in Git | Project card, current state, decisions, troubleshooting KB, contracts | Reviewed, versioned, the only source of truth |
| Retrieval index (search/memory service, optional) | An index **of** the canonical docs | Rebuilt or re-synced at close-out; never the only copy of a fact |
| Session transcript | Working state of one task | Disposable after close-out |

- Writes to memory must be performed by the close-out step (a script or checklist), not left to the model "remembering to save". Audit it: a memory that is queried but never written is a stale cache.
- Imported pages are snapshots. If a document changes, re-sync it, or the agent will cite a superseded decision. Prefer storing a link plus a short summary over a full copy.
- Do not add a new knowledge system when the canonical docs plus an index already exist.

## 4. Basic RAG = small card + retrieval on demand

Load a short, stable card into context; fetch everything else by search when a question needs it (`rg`/LSP for code, the retrieval index for docs). A vector database is optional and only justified by measured recall problems on real questions. Quote retrieved sources with their path and date so stale material is visible.

## 5. Keep the prompt cache warm

Prompt caches are keyed on the exact prefix, model and account. Every switch of account or model, and every edit to the stable prefix (system prompt, tool list, project card), forces a cold cache write.
- Put stable content first and volatile content (timestamps, queue state) last.
- Avoid rotating accounts/models mid-task; pin a session to one until close-out.
- Check the audit's cache-write share: a high share means the cache keeps going cold.

## 6. Delegation budgets

- Cap the number of sub-agents per run and set a token budget; on reaching it, stop and report instead of continuing.
- Give sub-agents a narrow brief, not the parent's full history.
- Print the run's usage (calls, sub-agents, tokens by category, largest single context) in the run result, so heavy tasks are visible without a separate audit.

## 7. Quality guardrail and rollback

Saving tokens is a regression if quality drops.
- Before changing a project, record a baseline from existing run logs: failure rate, rework/redo rate, human corrections per task, and tokens per completed task.
- Roll out to projects you own first; run for a few days; compare against the baseline on similar tasks. Ask the owner of any other project to review before extending.
- If quality worsens, revert the setting; old sessions remain resumable.
- Report measured savings only. "Should save" is a hypothesis.

## Order of work

1. Full-fleet audit (section 1) and baseline (section 7).
2. Enable compaction + close-out on owned heavy projects (sections 2-3).
3. Cache stability and delegation caps (sections 5-6).
4. Compare, then extend or roll back.
