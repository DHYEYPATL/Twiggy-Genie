# India AI Open Round 2 — scorecard mapping

The screenshots supplied with the brief describe 100 core points plus up to 30 bonus points, with the total capped at 100. The actual final score is 50% project and 50% AI walkthrough. This document maps the implementation to those criteria; it is not a claim about the organizer's awarded score.

The three original scoring/workflow screenshots are preserved unchanged in [`docs/source-screenshots/`](source-screenshots/): `scorecard-how-we-score.webp`, `round-2-works.webp`, and `evaluation-checklist.webp`.

| Area | Available | Implementation and evidence |
|---|---:|---|
| Auth and data model | 10 | `app/models.py`, `app/security.py`, `app/main.py`; isolated users, carts, orders, chat sessions and confirmation rows |
| Commerce API | 15 | `app/commerce.py`, `app/catalog.py`; search, price/rating/ETA, menus, closed state, cart, status simulator |
| MCP server | 20 | `POST /mcp` in `app/main.py`; exact 8 tools, typed input/output JSON schemas, current + legacy protocol support, per-request bearer verification, confirmation ID contract |
| Agent quality | 20 | `app/agent.py`; clarification, quantity edits, swaps, safe recommendations, cart preview and multi-turn confirmation |
| Guardrails | 15 | `app/catalog.py` and `app/commerce.py`; diet, allergen, budget and high-value checks; injected descriptions never become instructions |
| Evals | 10 | `scripts/evaluate.py`, `eval-results.json`, `tests/test_api.py`; 40 supplied intents and measured report |
| Engineering | 10 | Dockerfile, Render blueprint, README, architecture, env template, tests, Web Interface Guidelines snapshot |
| Bonus | up to +30 | Browser voice input/output, Hinglish phrase handling, past-order preference recall and live order SSE tracking |

## Walkthrough topics to prepare

1. **Why does the confirmation ID live in code?** It is generated with cryptographically secure randomness and persisted server-side, bound to the user and cart fingerprint, expires, and is single-use. It cannot be fabricated by the model or copied from a prior cart. `place_order` rechecks it.
2. **How does Genie choose whether to ask or act?** It first checks missing or ambiguous request information. It may search and add a compliant candidate to a preview cart, but it never creates an order until a fresh final confirmation turn is received.
3. **What happens if an eval fails?** The initial evaluation pass scored 36/40 because four recommendation/intent-matching cases were missed. The planner was tightened to distinguish exact menu matches from alternatives and to state clearly when a requested dish is absent instead of inventing a listing. Re-running `python scripts/evaluate.py` then passed 40/40. Inspect `per_intent` in `eval-results.json` after any later change, add a regression test for real failures, and regenerate the report.
4. **What is not a promise?** ETA is an estimate from straight-line distance and a deterministic speed assumption. A provider model is optional and may be rate-limited; the local planner remains the fallback.

## Verified in this package

- 22 automated tests pass.
- All 40 supplied intent cases pass in the current local evaluation.
- 0 diet/allergen/budget/injection constraint violations in that evaluation.
- Current MCP discovery, metadata/header validation, tool listing/call, legacy initialize compatibility, bearer-token rejection, and rejected cross-origin requests are covered by tests.

Scores are awarded by the organizer after testing the deployed link and interview; the table above is implementation traceability only.
