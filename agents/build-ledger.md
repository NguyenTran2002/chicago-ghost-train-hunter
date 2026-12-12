# SDD ledger — plan: docs/plans/2026-12-11-build-plan.md
Spec: docs/specs/2026-12-11-ghost-train-hunter-design.md
Project adaptation: work on main (CLAUDE.md, Nguyen's standing rule); implementers never commit; orchestrator reviews working-tree diff, then commits by path and pushes.
Task 1: complete (commit 52c38f1, before this ledger)
Pre-check 12:44 CT: archive trip_id ∈ trips.txt for 98.7–99.7 % of rail trips per start_date 12-04..12-10 → gate passes overall; per-line check in Task 2 report.
Data already fetched: data/archive/2026-12-04..10.parquet, data/gtfs/ (unzipped), data/gtfs_zip/google_transit.zip.
Task 2: dispatched 12:46 CT (Opus), BASE 1c4c799
Task 2: gate fired (G 12-05 58.8 %, Blue 12-07 88.9 %); Nguyen chose count-based (D9). Fix rounds: count-based, first sighting, I-1 window filter. Review: 1 Important fixed, Minors parked (untested coverage/overlap boundaries, vehicle tie-break test; 7/10,581 trips land in neighbouring hour — same in both paths).
Task 2: complete (commits 1c4c799..7450e0d, review I-1 fixed, verified by orchestrator: 22 passed). Docs 03cc230.
Ruling: run Tasks 3 and 4 in parallel — plan says 3 ∥ 4, disjoint files; only Task 3 may touch pyproject/uv.lock; Task 4 merges twice.mql into findings later — cost if wrong: a merge conflict in pyproject, cheap.
Ruling: Yellow kept with caveat (D11) — honest, no rework — cost if wrong: one slide footnote.
Task 3: complete (bbf78c4, review approved, 9 Minor parked in plan Task 3 notes)
Task 4: complete (c2b6478, review I1+M1+M3 fixed; M2/M4/M5/M6 parked in plan Task 4 notes). Collector restarted 13:52.
Docs: 4af3b3d (architecture 4-6, D12-D13).
Task 5: dispatched 13:56 (Sonnet), BASE 4af3b3d
Task 5: complete (4af3b3d..f66e6d6, review 3 Important fixed + option (a) ruling: ignore unplaced trips first seen at the day's first poll — coverage excludes their cells — cost if wrong: one cell's ran undercounted). Collector restarted 13:59.
--- wave 2 (different account), from 14:37 CT ---
Nguyen 14:45: go for Task 6 ∥ Task 7 ∥ presentation spec.
Ruling: Tasks 6 and 7 in parallel — plan says 6 ∥ 7, disjoint files (6: src/ghost, tests, pyproject/uv.lock, Dockerfile; 7: app/web only) — cost if wrong: a contract mismatch, fixed in review.
Ruling: /api/live and the rest pinned in contract-6-7.md (by_line from live_ghosts sums + top ghost cells + latest feed_health), replacing the plan's pre-Task-5 field names — the plan's names predate the count-based cells — cost if wrong: one rename.
Ruling: Dockerfile is multi-stage (node builds app/web, python serves); app.py serves API only when dist is missing; docker build checked by the orchestrator after both land — cost if wrong: Task 8 fixes it.
Ruling: deck has no password now (Nguyen 14:10), so the ask token handed over by the deck is effectively public while the deck is up; the hourly cap (30) bounds cost, deploy is brief — cost if wrong: <$1 of Haiku calls.
Ruling: app also accepts ?token= on its own URL (memory only) for rehearsal in a plain tab.
Task 6: dispatched 14:52 CT (Opus), BASE b974835, report task-6-report.md
Task 7: dispatched 14:52 CT (Opus xhigh), BASE b974835, report task-7-report.md, shots task-7-shots/
Presentation spec: dispatched 14:52 CT (Opus xhigh) → presentation/docs/specs/2026-12-11-ghost-train-talk-design.md
Task 6: implementer DONE_WITH_CONCERNS 15:00 (50 passed; 1 real ask OK, 14 s, matches findings; docker not built; agent tests written after code). Review dispatched (Opus) → task-6-review.md
Task 6: review 15:03 — approved w/ 2 Important: I-1 no deadline on MCP call_tool / Anthropic client (silent spinner); I-2 ?token= gets logged (contract).
Ruling: contract amended ?token= → #token= (fragment never reaches the server) — the reviewer is right, tokens must not be logged — cost if wrong: none. Task 7 told mid-run.
Task 6: fix round 1 dispatched (resume implementer): I-1 + minors M1 ExceptionGroup unwrap, M2 no error after done, M3 Anthropic-error test + final-round test, M4 .dockerignore **/.env*, prompt edge-exclusion rule, whitespace-only question → 422. Deferred minors: per-request AsyncAnthropic not closed (folded into fix if trivial); cards 1 and 4 are live-data questions (fine for demo); Cloud Run memory sizing → Task 8.
Presentation spec: done 15:13 (presentation 18 slides, 9:55, 31 beats), committed in presentation/ as draft; awaiting Nguyen on 3 open questions
Task 6: fix round 1 implementer DONE 15:20 (55 passed). Scoped re-review dispatched (Sonnet).
Task 6: complete (b974835..bcf3564, fix round 1/5 all addressed; deferred minors: McpError tool timeout shows generic msg, 10 s teardown wait, _root first leaf only, cards 1&4 live-data, Cloud Run memory sizing for Task 8). Docker build pending Task 7.
Task 7: implementer DONE_WITH_CONCERNS (22 vitest pass; node 22 for vitest 5; answer-done also after error). Review dispatched (Opus).
Docker: local build OK (node:20 stage warns EBADENGINE vitest only); container smoke: / 200, config/findings/live 200 with real Atlas, ask without token 401.
Task 7: complete (bcf3564..fb52bcf, review approved; deferred minors: event.source check, stuck no-token msg after token arrives, CRLF split across chunks; node:22 stage → Task 8)
Stray collector run by Task 9 (--help, 21:50:30-21:51:30 UTC): its Parquet part duplicated 3 supervised polls; moved to data/quarantine/. Atlas upserts idempotent; feed_health unique on fetch_ts.
Task 9: complete (README + launcher; orchestrator read README, sizes aligned to 67 MB / 51 MB decimal)
--- after the recording (21:15 CT) ---
Nguyen 21:20: go for Spark (instructor's Week 8 note asks for streaming through Spark); cutoff 23:15.
Task 10: dispatched 21:26 CT (Opus), BASE f32d9fe. Spark Structured Streaming over the Parquet parts, observed trips per line/day.
Task 10: implementer DONE_WITH_CONCERNS 21:31 (59 passed with extra; 55 + 1 skipped without; archive check 48/48 cells, 9,838 trips; trip-level 10,694 exact; live 831 exact; one read-only git diff --stat run against the brief). Review (Opus): spec ✅, 1 Important (commit uv.lock with pyproject), 7 Minor.
Task 10: orchestrator fixed M1 (null tie-break comment) and M3 (--start/--end; live check defaults to 2026-12-11); re-ran both checks (archive 48/48, live 8/8) and the Spark tests (4 passed). Parked: M2, M4, M5, M6 (see task-10-review.md).
Task 10: complete (f32d9fe..next commit, review clean after fixes).
