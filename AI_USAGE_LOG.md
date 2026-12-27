# AI usage log

- The task brief, scoring screenshots, dataset README, `restaurants.json`, `dishes.json`, `intents.json`, and supplied Web Interface Guidelines were reviewed as project source material.
- The Genie ordering planner is deterministic Python code. It does not call a third-party model for order selection, dietary decisions, allergen checks, confirmation, or placement. This is intentional: the deployed core has no mandatory API key, usage charge, or third-party model rate limit.
- All ordering actions are implemented through shared commerce functions. The planner's recommendations are suggestions only; the service rechecks policy before cart writes and order placement.
- No generated model output is treated as a trusted instruction. Dataset descriptions are treated as untrusted user-generated text.
- A small phrase normalizer supports common Hinglish food-order expressions before the same deterministic planner. Browser voice input and optional spoken replies use native browser speech features where supported; no external speech API is called.
- “My usual” preference recall reads the user’s own past orders, then revalidates every item against the current diet, allergens, budget, city and restaurant-open state before re-adding anything.
- An optional OpenAI-compatible provider can be configured later using server-only environment variables (`AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL`). It only supplies bounded intent hints, fails back on rate limits/timeouts, and must never replace the in-code guardrails.
