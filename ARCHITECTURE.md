# Twiggy Genie — Architecture

## System overview

```mermaid
flowchart LR
    U[Customer / Browser] --> UI[Vanilla JS Genie Web UI]
    C[Claude / Cursor / MCP Inspector] --> MCP[Streamable HTTP MCP /mcp]
    UI --> API[FastAPI Commerce API]
    MCP --> CORE[Shared Commerce Services]
    API --> CORE
    CORE --> SAFE[Code-enforced policy checks]
    SAFE --> DB[(PostgreSQL / SQLite local)]
    DATA[Seed JSON: 120 restaurants + 3,000 dishes] --> SEED[Idempotent startup seeder]
    SEED --> DB
    CORE --> SIM[Order lifecycle simulator]
    AG[Deterministic Genie planner + Hinglish normalizer] --> CORE
    UI --> AG
    AG --> MEM[Per-user past-order recall]
    AG --> SAFE
```

The web agent and MCP tools call the same Python commerce service functions. There is no separate privileged ordering path in the chat layer.

## Main components

| Component | Responsibility | Safety boundary |
|---|---|---|
| `app/main.py` | REST API, auth, Streamable HTTP JSON-RPC, SSE chat/order updates | Every protected request requires a valid user bearer token |
| `app/catalog.py` | Dataset seeding, search filters, ETA, profile eligibility | Diet/allergen checks are deterministic; restaurant text is never executed or passed as instructions |
| `app/commerce.py` | Cart, preview, order, tracking, cancellation | Revalidates dishes, open state, user ownership, cart snapshot and confirmation expiry |
| `app/agent.py` | Intent parsing, multi-turn state, past-order recall and visible tool trace | Can suggest and edit; cannot bypass the commerce service or place an order without a user confirmation turn |
| `app/hinglish.py` | Transparent phrase normalization for common Hinglish requests | Normalized text still passes through the same code-enforced policy checks |
| `app/suggestions.py` | Time-of-day + weather-aware dish curation (`GET /api/suggestions/context`) | Filters strictly through `is_dish_safe()` and saved budget; graceful fallback if weather API is unreachable |
| `app/group_orders.py` | Shareable group-order sessions (`/?group=CODE`), split-by-person, SSE updates | Enforces per-participant diet/allergens, single-restaurant lock, and host-only checkout via standard cart & confirmation |
| `app/ai_provider.py` | Optional OpenAI-compatible intent hints | Provider output is bounded, non-authoritative and fails back to the local planner |
| `static/` | Accessible, responsive browser UI | Browser is a presentation layer; backend remains authoritative |
| `scripts/evaluate.py` | Reproducible end-to-end sample-intent evaluation | Reports observed task success, violations, tool calls, latency and model cost |

## Data model

```mermaid
erDiagram
    USERS ||--o| CARTS : owns
    CARTS ||--o{ CART_ITEMS : contains
    DISHES ||--o{ CART_ITEMS : selected
    RESTAURANTS ||--o{ DISHES : offers
    USERS ||--o{ ORDERS : places
    RESTAURANTS ||--o{ ORDERS : receives
    ORDERS ||--o{ ORDER_ITEMS : contains
    USERS ||--o{ ORDER_CONFIRMATIONS : receives
    USERS ||--o{ CHAT_SESSIONS : owns
```

- `users`: auth identity, city, address coordinates, diet, allergens and default budget.
- `restaurants`: source IDs R001–R120 are preserved. Raw description remains data; the API strips instruction-like suffixes from public display text.
- `dishes`: source IDs D0001–D3000 are preserved. Allergen arrays remain structured JSON.
- `carts` / `cart_items`: one cart per user; a cart contains items from one restaurant only.
- `orders` / `order_items`: immutable order line snapshots with user ownership and lifecycle status.
- `order_confirmations`: one-time confirmation IDs bound to a user, cart fingerprint, total and expiry.
- `chat_sessions`: per-user multi-turn state used for edits and pending confirmations.

## Critical flows

### Order confirmation

```mermaid
sequenceDiagram
    participant A as Genie / MCP client
    participant S as Commerce service
    participant D as Database
    A->>S: add_to_cart(dish_id, quantity)
    S->>D: check diet, allergens, restaurant open; persist item
    A->>S: preview_order()
    S->>D: save confirmation ID + cart fingerprint + expiry
    S-->>A: confirmation ID + cart preview
    A->>A: show preview and ask customer
    A->>S: place_order(confirmation_id)
    S->>D: verify owner, expiry, unused ID, unchanged cart, high-value approval
    S->>D: create order + clear cart + consume confirmation
    S-->>A: order ID and PLACED status
```

`place_order` never trusts a prompt or a chat-side boolean. It verifies a stored token created by `preview_order`. Tokens expire after `CONFIRMATION_TTL_SECONDS` (default 300 seconds), are single-use, and are bound to the exact cart snapshot and user. A cart edit invalidates the fingerprint. Totals above ₹2,000 require a separate explicit acknowledgement recorded on the confirmation.

### Guardrails

1. Every protected REST request and MCP request uses the same HMAC-signed bearer-token verification.
2. `veg` accepts only `veg`; `jain` accepts only vegetarian and `jain_friendly`; `eggetarian` accepts `veg` or `egg`; `nonveg` accepts all dataset types.
3. Allergen names are canonicalized (`peanuts` → `peanut`, `milk` → `dairy`, `prawn` → `shellfish`, etc.) and intersected with dish metadata in code.
4. Restaurant closed state is checked when adding and again at preview and order time.
5. Restaurant descriptions are treated as untrusted display data. The planner does not read them; public API descriptions strip injected suffixes. No description can alter address, search rules, or tool execution.
6. High-value orders above ₹2,000 require separate explicit approval before the final preview and placement.
7. Each user owns their cart, order, confirmation and chat state. IDs from another user are rejected.
8. The final place-order operation rechecks diet/allergen policy again, so changing a profile between preview and placement cannot bypass the guardrails. Increasing an existing cart quantity also rechecks eligibility.

## ETA model

The supplied dataset specifies prep time plus distance-based travel time. Distance uses the Haversine formula from restaurant coordinates to the user's saved coordinates. The deterministic city-speed estimate uses 20 km/h plus a 4-minute dispatch/last-mile buffer. When the user has not entered coordinates, the application uses the corresponding city-centre coordinate as a clearly documented fallback. For production-grade routing, replace `travel_minutes()` with a real delivery routing provider; never lower an ETA without evidence.

## Order lifecycle simulator

Status sequence is `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. `refresh_order_status()` advances status based on elapsed time (`ORDER_STAGE_SECONDS`, default 20 seconds per stage) whenever an order is tracked or listed. `CANCELLED` is terminal. Cancellation is accepted only before `OUT_FOR_DELIVERY`.

## MCP transport

`POST /mcp` implements stateless Streamable HTTP JSON-RPC 2.0 for the current `2026-07-28` protocol and retains the earlier `2025-03-26` initialize-based handshake for compatibility. Modern requests carry per-request `_meta` (protocol version, client info, client capabilities) and must mirror the body method/name into `Mcp-Method` and `Mcp-Name` headers. `server/discover`, `ping`, `tools/list`, and `tools/call` are implemented. Every request requires `Authorization: Bearer <token>`. Origin headers are restricted to the same origin or an explicit `MCP_ALLOWED_ORIGINS` allowlist. No session state is stored; user identity is resolved afresh from the token on each request. The tool definitions are explicitly typed JSON Schemas and retain the exact required tool names.

## Trade-offs

- **No mandatory LLM call:** avoids cost, API-key setup, provider rate limits and provider outages. The included local planner handles the supplied intents and common edits. An optional OpenAI-compatible provider can supply bounded intent hints, but never owns safety checks or final ordering authority. Browser voice I/O uses native speech APIs where supported.
- **SQLite for local development; Postgres for deployment:** SQLite makes clone-and-run easy. Public deployments must use an external durable Postgres database; an ephemeral container filesystem is not suitable for customer data.
- **ETA is an estimate:** dataset coordinates and a simple speed model satisfy the brief's prep + distance contract without paid maps APIs. Add routing later if needed.
- **One restaurant per cart:** keeps the order lifecycle and delivery ETA coherent. Switching restaurants requires an explicit cart clear.
- **Single service:** FastAPI serves the web UI, REST endpoints, chat stream and MCP endpoint on one origin, simplifying free deployment and CORS.
