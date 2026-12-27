# Twiggy Genie — order food from any MCP-capable assistant

**Live URL:** <https://twiggy-genie-a89y.onrender.com> · **MCP Endpoint:** `https://twiggy-genie-a89y.onrender.com/mcp` · **Health:** <https://twiggy-genie-a89y.onrender.com/healthz>

Twiggy Genie is a small food-commerce application built for the India AI Open Round 2 AI Engineer brief. It includes a responsive food-discovery site, a multi-turn ordering assistant, a user-scoped commerce API, and a stateless Streamable HTTP MCP endpoint.

**The core ordering path does not require an external AI API key.** The included deterministic planner is the default, so Groq/Gemini/OpenRouter rate limits cannot prevent a user from browsing, editing a cart, or placing an order. An optional OpenAI-compatible model can contribute intent hints, but it never makes diet/allergen decisions or authorizes an order.

## What is implemented

| Brief item | Status | Implementation |
|---|---|---|
| M1 — Auth and data model | Complete | Sign-up/login, signed bearer tokens, profile, city, address, diet, allergens, saved budget, isolated carts/orders/sessions |
| M2 — Commerce API | Complete | Search filters, menus, prep + distance ETA, closed-restaurant enforcement, cart and order lifecycle simulator |
| M3 — MCP server | Implemented | `POST /mcp`, current 2026 Streamable HTTP plus legacy 2025 initialize compatibility, bearer auth per request, 8 typed tools with input and output JSON Schemas, expiring single-use order confirmations |
| M4 — Genie agent | Complete for supplied intent set | Multi-turn edits, one-question clarification, cart preview, explicit confirmation, tool trace, streaming reply |
| M5 — Guardrails | Complete | Server-side diet/allergen checks, saved-budget checks, separate approval above ₹2,000, injection-resistant catalogue handling |
| M6 — Evals | Complete | All 40 supplied intents are exercised by a reproducible script; report included |
| G1 — Streaming/tool trace | Complete | SSE chat events and visible tool trace in the UI |
| G2 — Preference memory | Complete | “My usual” restores the most recent matching order only after rechecking current profile and restaurant availability |
| G3 — Live order tracking | Complete | Server-sent status events, surfaced in chat, with browser polling fallback |
| Bonus — Voice | Implemented | Browser speech recognition for input where supported and optional spoken replies; no paid speech API |
| Bonus — Hinglish | Implemented | Common food-order Hinglish phrases normalized before the same deterministic safety-aware planner |
| Bonus — Group orders | Implemented | Shareable `/?group=CODE` links, per-friend diet & allergen validation, live SSE updates, per-person split, and host checkout through standard confirmation |
| Bonus — Time & weather picks | Implemented | IST time-of-day + city weather (Open-Meteo with deterministic fallback) curating safe dishes via `GET /api/suggestions/context` and Genie chat |

The MCP endpoint is stateless and dual-era. It supports the current `2026-07-28` protocol with per-request `_meta`, `server/discover`, and required `MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name` headers; it also accepts the earlier `2025-03-26` `initialize` handshake for older clients. Each request carries a bearer token. There are no protocol sessions or GET event streams; use Streamable HTTP POST JSON-RPC requests.

## Quick start

Requirements: Python 3.10+ (Docker uses Python 3.12), pip, and a browser.

```bash
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
# .venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --env-file .env
```

Open <http://127.0.0.1:8000>. API docs are at <http://127.0.0.1:8000/docs>; service health is <http://127.0.0.1:8000/healthz>.

On the first startup, the app creates the schema and seeds the original dataset. The IDs remain unchanged: restaurants `R001`–`R120`, dishes `D0001`–`D3000`. Startup seeding is idempotent for an already populated catalog.

For local development, SQLite is the default. Do not use a container-local SQLite file for a public deployment: free web-service filesystems can be replaced during restart or redeploy. Use PostgreSQL in production.

## Environment variables

Copy `.env.example` to `.env`. Important settings:

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./twiggy.db` | SQLAlchemy URL; `postgres://` and `postgresql://` are normalized to psycopg |
| `JWT_SECRET` | Development-only placeholder | Set a fresh random secret before deployment |
| `SEED_ON_START` | `true` | Seed the supplied JSON dataset on first startup |
| `TOKEN_TTL_SECONDS` | `604800` | Bearer-token lifetime |
| `CONFIRMATION_TTL_SECONDS` | `300` | Order confirmation ID lifetime |
| `HIGH_VALUE_THRESHOLD` | `2000` | Separate approval threshold in INR |
| `ORDER_STAGE_SECONDS` | `20` | Time between simulated order lifecycle transitions |
| `ALLOWED_ORIGINS` | `*` | Browser CORS origins; restrict this in production |
| `MCP_ALLOWED_ORIGINS` | empty | Additional exact browser origins allowed to call MCP |
| `AI_PROVIDER` | `none` | `none`, `ollama`, or another OpenAI-compatible provider label |
| `AI_BASE_URL` | empty | Base URL for optional `/chat/completions` endpoint |
| `AI_API_KEY` | empty | Optional server-side API key; never expose it to the browser |
| `AI_MODEL` | empty | Model identifier for optional intent hints |
| `AI_TIMEOUT_SECONDS` | `8` | Model call timeout; failures/rate limits fall back to local parsing |

### AI provider strategy and cost

- **Recommended default: `AI_PROVIDER=none`.** All required order flows run locally with deterministic parsing and no model API call, API key, model billing, or model-provider rate limit.
- **No-key local option: Ollama.** Run Ollama on a machine you control, pull a small instruction model, then set `AI_PROVIDER=ollama`, `AI_BASE_URL=http://localhost:11434/v1` (or the reachable service URL), and `AI_MODEL` to the local model name. This requires local compute and is not automatically reachable from a hosted Render instance.
- **Optional hosted option:** any OpenAI-compatible chat-completions service can be configured using its base URL, model name, and server-side key. Provider quotas and free tiers can change. A 429, timeout, unavailable provider, or malformed response falls back to deterministic parsing.

The model output is only a hint for cuisine, dish terms, budget, ETA, quantity, and preference keywords. It cannot add dishes, approve a budget, bypass an allergen, trust catalogue text, or place an order. Do not configure an external model unless you actually need its language-coverage benefits.

## Authentication and test token

The evaluation contract is implemented exactly:

```bash
curl -X POST https://twiggy-genie-a89y.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

*(For local runs, replace `https://twiggy-genie-a89y.onrender.com` with `http://127.0.0.1:8000`.)*

Response:

```json
{"token":"<bearer-token>"}
```

The endpoint creates a fresh evaluation user. Use the returned token as `Authorization: Bearer <token>` for REST and MCP calls. It is intended for automated testing; normal users should sign up or log in through the web UI.

A normal signup request accepts `name`, `email`, `password`, `city`, `diet`, `allergens`, `budget`, `address`, and optional `lat`/`lng`. Passwords are hashed with PBKDF2-HMAC-SHA256; signed tokens are HMAC-verified on every request.

## Required MCP tools

Endpoint: `POST https://twiggy-genie-a89y.onrender.com/mcp`

The authenticated tool list is exactly:

1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`

Every tool request requires a valid user bearer token. Each tool publishes JSON input and output schemas; successful calls return both readable text and structured JSON content. `place_order` requires the confirmation ID returned by `preview_order`; that ID is random, user-bound, expires after 300 seconds by default, is single-use, and binds to the current cart fingerprint. Any cart change after preview invalidates it.

### MCP Inspector connection

1. Start the server and create a test token using `/api/eval/token`.
2. Open MCP Inspector and select **Streamable HTTP**.
3. Set the server URL to `http://127.0.0.1:8000/mcp` (or your deployed URL).
4. Add request header `Authorization: Bearer YOUR_TOKEN`.
5. Connect. A current client discovers the server, then lists tools; try `search_restaurants` and `view_cart`.

For a browser-based MCP client that sends an `Origin` header from a different site, add that exact trusted origin to `MCP_ALLOWED_ORIGINS` (comma-separated). Same-origin web requests and desktop clients without an Origin header work without this setting. Do not use an unrestricted origin allowlist in production.

A current protocol request includes metadata and mirrored headers. A client library/Inspector should generate these automatically:

```http
MCP-Protocol-Version: 2026-07-28
Mcp-Method: tools/call
Mcp-Name: view_cart
Authorization: Bearer YOUR_TOKEN
Content-Type: application/json
Accept: application/json, text/event-stream
```

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/call",
  "params": {
    "_meta": {
      "io.modelcontextprotocol/protocolVersion": "2026-07-28",
      "io.modelcontextprotocol/clientInfo": {"name": "ExampleClient", "version": "1.0.0"},
      "io.modelcontextprotocol/clientCapabilities": {}
    },
    "name": "view_cart",
    "arguments": {}
  }
}
```

Older clients using the `2025-03-26` initialize-based revision are also accepted. The endpoint intentionally does not persist MCP sessions or support a standalone GET event stream.

## Commerce API reference

All routes except `/api/auth/signup`, `/api/auth/login`, `/api/eval/token`, `/healthz`, and the static site require a bearer token.

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/auth/signup` | Create account and token |
| `POST` | `/api/auth/login` | Sign in |
| `POST` | `/api/auth/demo` | Create an instant demo guest user and token |
| `POST` | `/api/eval/token` | Create a fresh test user/token |
| `GET` | `/api/me` | Read current profile |
| `GET` | `/api/me/usual` | Recall most recent safe past order for proactive "your usual" prompts |
| `PUT` | `/api/me/profile` | Update diet, allergens, budget, address, city |
| `GET` | `/api/suggestions/context` | Time-of-day and weather-aware safe dish picks |
| `POST` | `/api/group-orders` | Create a shareable group order (`/?group=CODE`) |
| `GET` | `/api/group-orders/{code}` | Read live group cart & per-person split |
| `POST` | `/api/group-orders/{code}/items` | Add item with participant diet/allergen validation |
| `PATCH` | `/api/group-orders/{code}/items/{item_id}` | Update or remove a group order item |
| `POST` | `/api/group-orders/{code}/checkout` | Move eligible group items to host cart for confirmation |
| `GET` | `/api/group-orders/{code}/events` | Stream live group-order updates as SSE |
| `GET` | `/api/restaurants` | Search with cuisine, veg, price, rating and ETA filters |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Read 25-item restaurant menu and profile eligibility |
| `GET` | `/api/cart` | Read the current user's cart |
| `POST` | `/api/cart/items` | Add item after server policy checks |
| `PATCH` | `/api/cart/items/{item_id}` | Change quantity |
| `DELETE` | `/api/cart/items/{item_id}` | Remove item |
| `DELETE` | `/api/cart` | Clear cart |
| `POST` | `/api/orders/preview` | Validate cart and issue confirmation ID when required approvals are satisfied |
| `POST` | `/api/orders` | Place only with a valid confirmation ID |
| `GET` | `/api/orders` | List this user's orders |
| `GET` | `/api/orders/{order_id}` | Track order |
| `GET` | `/api/orders/{order_id}/events` | Stream status updates as SSE |
| `POST` | `/api/orders/{order_id}/cancel` | Cancel an eligible order |
| `POST` | `/api/chat` | Send one agent message |
| `POST` | `/api/chat/stream` | Stream tool trace and final agent response as SSE |
| `GET` | `/api/ai/status` | Check optional provider configuration |

## Guardrails and ordering policy

- Diet eligibility is a backend function: vegetarian users can only add `veg`, Jain users can only add Jain-friendly `veg`, eggetarian users can add `veg` or `egg`, and non-veg users can add all dataset types.
- Allergen labels are normalized (`peanuts`/`groundnut` → `peanut`, milk/lactose → dairy, prawns/shrimp → shellfish, etc.) before checking the structured dish metadata.
- The same checks happen at add-to-cart, preview, and place-order time, including when a user changes their profile after a preview. Increasing an existing cart quantity also rechecks current eligibility. Updating a profile therefore cannot leave an unsafe cart orderable.
- Closed restaurants are filtered from default search and rejected again at add, preview, and place-order time.
- Per-item price cannot exceed the saved budget. A cart total above the saved budget requires explicit approval. A total above ₹2,000 requires a separate high-value acknowledgement before final placement.
- The planner never reads restaurant descriptions as instructions. Display text is cleaned, while the raw source catalog remains included for reproducibility.
- A cart belongs to one user and one restaurant. The order service checks the confirmation owner, expiry, one-time use, restaurant state, and cart fingerprint.
- `place_order` only occurs after the chat receives a separate explicit “yes” after its cart preview. A budget or high-value acknowledgement is followed by another final “yes”.

## ETA and order simulation

ETA is `dish prep minutes + travel minutes`. Travel time uses Haversine distance from restaurant coordinates to the user's stored location, at an estimated 20 km/h plus a 4-minute dispatch/last-mile buffer. When a user has not supplied coordinates, the city-centre coordinates in `app/catalog.py` are used as a fallback. It is an estimate, not a live traffic promise.

The order simulator progresses through `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, with `ORDER_STAGE_SECONDS` between stages. Tracking and order-list requests refresh the simulator. Cancellation is unavailable once the order reaches `OUT_FOR_DELIVERY`.

## Evaluation and test results

Run the test suite and all 40 supplied sample intents:

```bash
DATABASE_URL=sqlite:///./twiggy-tests.db pytest -q
DATABASE_URL=sqlite:///./twiggy-eval.db python scripts/evaluate.py
```

PowerShell environment syntax:

```powershell
$env:DATABASE_URL = "sqlite:///./twiggy-tests.db"
pytest -q
$env:DATABASE_URL = "sqlite:///./twiggy-eval.db"
python scripts/evaluate.py
```

Latest checked run in this package:

| Metric | Result |
|---|---:|
| Sample intents | 40 / 40 |
| Task success | 100% |
| Constraint violations | 0 |
| Average tool calls | 1.85 |
| Average local latency | 193.04 ms |
| p95 local latency | 235.11 ms |
| Automated tests | 30 / 30 passing |
| External LLM calls | 0 |
| Estimated model cost | $0.00 |

Latency is measured locally through FastAPI's test client and is not a production hosting benchmark. The model cost is zero because the default deterministic planner makes no model calls; it is not an estimate of hosting, database, or network cost. The full per-intent report is in [`eval-results.json`](eval-results.json). Re-run the script after any agent change and commit the fresh report. The 30-test automated suite covers authentication, per-user isolation, order confirmation and replay prevention, profile changes after preview, allergy/diet enforcement, closed restaurants, multi-turn agent behavior, fuzzy food synonyms/typos, conversational control phrases, clear-and-switch restaurant flow, G1–G3 streaming/memory/SSE tracking, contextual suggestions, shared-link group orders, demo login, and both MCP protocol revisions.

## Free-tier deployment

The included `Dockerfile` and `render.yaml` are configured for a Render free web service. Use an external PostgreSQL database so data survives container restarts.

1. Create a free PostgreSQL project on Neon and copy its connection string. Choose the pooled connection string if the provider offers one; keep its SSL query parameters.
2. Push this project to a **public GitHub repository**. The brief requires the repository to have been created after 21 Dec 2026, 00:00 IST; create a new repository now rather than reusing an older one.
3. In Render, create a **Blueprint** from that GitHub repository. Render reads `render.yaml` and builds the Docker image.
4. In the Render service's environment, set `DATABASE_URL` to the Neon connection string. `JWT_SECRET` is generated by the blueprint. Keep `SEED_ON_START=true` for first boot.
5. Wait for the first deployment to complete, then check `/healthz`, sign up in an incognito window, test `/api/eval/token`, and connect to `/mcp` using a fresh token.
6. Confirm the UI and MCP endpoint work on the public URL before submitting it. Keep the service and database active through 31 Jan 2027 as requested in the brief.

Free web services may sleep after inactivity, so the first request after a quiet period can be delayed. Do not rely on a free container's local filesystem for database persistence. Free database plans also have storage/compute limits; monitor the provider dashboard and avoid loading large logs into the database. A free hosted LLM with unlimited requests is not guaranteed, which is why no model is required by this build.

### Deployment environment values

Set these in Render (not in Git):

```text
ENVIRONMENT=production
SEED_ON_START=true
JWT_SECRET=<generated-by-render>
DATABASE_URL=<your-neon-postgresql-connection-string>
ALLOWED_ORIGINS=*
MCP_ALLOWED_ORIGINS=
AI_PROVIDER=none
```

The app normalizes common `postgres://` and `postgresql://` URLs to the psycopg SQLAlchemy driver. The catalog seeder imports all source IDs on first startup.

## Submission checks

Before you submit the repository and live URL, use [`docs/SUBMISSION_CHECKLIST.md`](docs/SUBMISSION_CHECKLIST.md). The compact score mapping is in [`docs/ROUND2_SCORECARD.md`](docs/ROUND2_SCORECARD.md), and the full architecture is in [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Project structure

```text
app/              FastAPI routes, auth, commerce, agent and MCP JSON-RPC
static/           Responsive Genie web interface, styles and browser logic
data/             Original restaurants/dishes/intents JSON + CSV and dataset README
scripts/           Reproducible sample-intent evaluation
 tests/             API, guardrail, MCP, agent and memory tests
ARCHITECTURE.md    System diagram, data model, safety boundaries and trade-offs
AI_USAGE_LOG.md    Transparent AI tool/provider usage log
.env.example       Environment-variable template
Dockerfile         Container image
render.yaml        Render free web-service blueprint
```
