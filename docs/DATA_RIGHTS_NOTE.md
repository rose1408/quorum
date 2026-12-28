# Data-rights note (2026-12-28)

Study figures derived from owner-local Exness data (strategy backtest lines, verdict sentences, the `research/offline-study-2026-12` directory) were
removed from the current tree. Strategy rules and code are unchanged. Limits of this correction:

- Git history still contains the removed text; history is not rewritten (standing rule). Treat earlier public exposure as a limitation.
- The restricted-derived material was NOT copied to the private repository.
- `cloud/advisory-evidence.sql` and the D1 table `quorum_advisory_evidence` hold curated findings that may paraphrase the same studies. They are
  listed for the owner to review; production rows are not modified here (no destructive production change).
- Whether the earlier disclosures were authorised is an owner/legal question; this note does not decide it.
