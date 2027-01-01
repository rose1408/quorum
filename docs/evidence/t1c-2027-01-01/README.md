# T1C evidence (live rehearsal completed 2027-01-01; owner-run)
Archive: `t1c-evidence.zip`, SHA-256 `552968cf97d1b409161d2d4473809c664518f85e2982f2f2ce8beb9a183e3c8d` (reported by the owner; recorded here as reported).
Tool: `docs/owner-tools/t1c.mjs` from kit `quorum-t1c-kit.zip` SHA-256 `64175a4b1e9d9408669e6ffac9524aa5343a31af797f3d2ee3953028c5d92d11` (`t1c.mjs` `a1ab115ee763dde76a66f5e8bd1a2072160341f76dee83b966e17f87bfeea7f7`).

Status of this folder: it holds NO evidence files. The archive was not supplied to Claude in this session, so Claude has not inspected it and cannot publish its manifest. Nothing here is a restatement of its contents beyond what the owner and ChatGPT reported (see `docs/T1_CERTIFICATION_RECORD.md`, label OWNER / CHATGPT).

When the archive is supplied, the review is mechanical and the result is added to this folder as `MANIFEST.sha256` (archive entry names and hashes only, taken from the archive's own `MANIFEST.sha256`), after:
1. SHA-256 of the archive equals the value above.
2. Entry list contains `T1C-ACCEPTANCE.json`, `final-state.json`, `t1c-state.json`, `t1c-evidence/events.jsonl`, `upload-evidence/*`, the snapshot folders and per-command logs; no `.salt`, no token, no e-mail address (`tools/leak_scan.py` on the extracted copy).
3. `T1C-ACCEPTANCE.json` lists C1 to C13 all `ok` (20 results including the per-cycle ones) and `T1C-ACCEPTANCE-FINAL.json` (outside the archive) carries C14 and the same archive hash.
4. `events.jsonl` shows: two cycles; every runtime attempt with UTC time, elapsed ms, HTTP status, response and match flag; `cron_drift_introduced` (`*/10 * * * *`) before the second rollback; the second rollback's runtime matches v1 while the cron is still `*/10 * * * *`; `cron_restored_via_api` (`0 3 * * *`) afterwards with the active version unchanged; production read-only checks before and after at `43b343b6-dd9e-4c16-a169-25a7a839e200`.
5. The final compare of each cycle is IDENTICAL with `--expect-active` (a `domains.json UNVERIFIED` note is the only tolerated exception and must be stated).
No credential, salt or restricted data is ever published in this repository.
