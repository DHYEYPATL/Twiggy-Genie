# Round 2 submission checklist

## Repository

- [ ] Create a new **public** GitHub repository after the brief unlocked (21 Dec 2026, 00:00 IST).
- [ ] Push the complete contents of this folder; do not push `.env`, database files, tokens, or API keys.
- [ ] Confirm `README.md`, `ARCHITECTURE.md`, `.env.example`, `AI_USAGE_LOG.md`, `eval-results.json`, tests, and dataset files are present.
- [ ] Confirm the GitHub repo opens in an incognito window.

## Deployment

- [ ] Create a Neon PostgreSQL database and set `DATABASE_URL` on Render.
- [ ] Deploy the Render Blueprint using `render.yaml`; keep `JWT_SECRET` generated and secret.
- [ ] Check `https://YOUR-HOST/healthz` reports status `ok`, 120 restaurants, and 3,000 dishes.
- [ ] Open the live UI in an incognito window and create a fresh account.
- [ ] Check the profile, allergen filter, menus, cart edit, preview, explicit confirmation, order placement, and live order tracking.
- [ ] Create a fresh eval token and test the live `/api/eval/token` contract.
- [ ] Connect MCP Inspector to `https://YOUR-HOST/mcp` with a bearer token; verify all 8 names and call `view_cart` / `search_restaurants`.
- [ ] Verify that a wrong-diet dish, allergen dish, closed restaurant, missing confirmation ID, expired/used ID, and changed cart are rejected.
- [ ] Keep the public service and database available through 31 Jan 2027, as requested in the brief.

## Submission form

- [ ] Paste the public repository URL.
- [ ] Paste the live deployed URL (not localhost or a preview URL).
- [ ] Fill the 3-line project description, ensure it is under 600 characters, and answer the ownership/understanding checkbox honestly.
- [ ] Reopen both links before clicking Submit; the brief says links lock after submission.

## Suggested 3-line description

Twiggy Genie lets users discover safe dishes and order from Genie chat or any MCP-capable assistant. It combines a FastAPI commerce backend, a bearer-authenticated Streamable HTTP MCP server, and a responsive chat/cart UI with code-enforced diet, allergen, budget and confirmation checks. The deterministic planner runs without a paid LLM key; the next step is live route ETA and broader multilingual intent coverage.
