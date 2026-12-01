# Session close-out checklist

Run when a task is finished or the session's context passes the agreed threshold.
A script should perform the mechanical steps; the model only drafts the summary.

1. **Summarize** facts vs hypotheses, changed files, checks actually run, unverified
   items and the next step (no raw logs or source bodies).
2. **Write back** durable facts to the canonical docs in Git (status file, decision
   record, troubleshooting KB). Superseded decisions are marked, not silently edited.
3. **Refresh retrieval**: re-sync or rebuild the index/memory entries for the docs
   changed in step 2, so search does not return the old snapshot.
4. **Record usage** for the run: calls, sub-agents, tokens by category, largest
   single context.
5. **Record the session id** in the project card's history (resumable fallback).
6. **Start fresh**: the next session loads only the project card plus the latest
   status/log entries.

Done when: canonical docs committed, index refreshed, card updated, new session
started (or explicitly deferred with a reason).
