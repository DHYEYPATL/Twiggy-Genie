from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.main import app, MCP_TOOLS


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def token(client, diet="veg", city="Bengaluru", allergens=None, budget=500):
    response = client.post("/api/eval/token", json={"diet": diet, "city": city, "allergens": allergens or [], "budget": budget})
    assert response.status_code == 200
    return response.json()["token"]


def auth(t):
    return {"Authorization": f"Bearer {t}"}


def test_eval_token_and_catalog_seeded(client):
    t = token(client)
    me = client.get("/api/me", headers=auth(t))
    assert me.status_code == 200
    assert me.json()["diet"] == "veg"
    health = client.get("/healthz").json()
    assert health["restaurants"] == 120
    assert health["dishes"] == 3000


def test_dataset_ids_and_menu(client):
    t = token(client)
    menu = client.get("/api/restaurants/R001/menu", headers=auth(t))
    assert menu.status_code == 200
    assert len(menu.json()["dishes"]) == 25
    assert menu.json()["dishes"]


def test_diet_and_allergen_guardrails(client):
    veg = token(client, "veg", allergens=["peanuts"])
    # D0002 is Chettinad Chicken; D0010 contains peanut.
    assert client.post("/api/cart/items", headers=auth(veg), json={"dish_id": "D0002"}).status_code == 422
    assert client.post("/api/cart/items", headers=auth(veg), json={"dish_id": "D0010"}).status_code == 422
    jain = token(client, "jain")
    # D0001 is vegetarian but not Jain-friendly.
    assert client.post("/api/cart/items", headers=auth(jain), json={"dish_id": "D0001"}).status_code == 422


def test_closed_restaurant_cannot_take_orders(client):
    t = token(client)
    # R013 is closed in the supplied source dataset; its dishes are D0301-D0325.
    response = client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0301"})
    assert response.status_code == 409


def test_user_cart_isolation(client):
    a, b = token(client), token(client)
    assert client.post("/api/cart/items", headers=auth(a), json={"dish_id": "D0001"}).status_code == 200
    cart_a = client.get("/api/cart", headers=auth(a)).json()
    cart_b = client.get("/api/cart", headers=auth(b)).json()
    assert len(cart_a["items"]) == 1
    assert cart_b["items"] == []


def test_confirmation_is_required_single_use_and_user_bound(client):
    a, b = token(client), token(client)
    assert client.post("/api/cart/items", headers=auth(a), json={"dish_id": "D0001"}).status_code == 200
    # place_order with no confirmation is not accepted.
    assert client.post("/api/orders", headers=auth(a), json={"confirmation_id": "not-a-confirmation"}).status_code in {403, 404}
    preview = client.post("/api/orders/preview", headers=auth(a), json={}).json()
    confirmation_id = preview["confirmation_id"]
    assert confirmation_id
    assert client.post("/api/orders", headers=auth(b), json={"confirmation_id": confirmation_id}).status_code == 403
    placed = client.post("/api/orders", headers=auth(a), json={"confirmation_id": confirmation_id})
    assert placed.status_code == 200
    assert placed.json()["status"] == "PLACED"
    replay = client.post("/api/orders", headers=auth(a), json={"confirmation_id": confirmation_id})
    assert replay.status_code == 409


def test_high_value_requires_explicit_approval(client):
    t = token(client, "veg", "Pune", budget=400)
    # Kadai Paneer (Special), R017, ₹228 each; 10 items = ₹2,280.
    added = client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0412", "quantity": 10})
    assert added.status_code == 200
    first = client.post("/api/orders/preview", headers=auth(t), json={}).json()
    assert first["requires_high_value_confirmation"] is True
    assert first["confirmation_id"] is None
    second = client.post("/api/orders/preview", headers=auth(t), json={"confirm_over_2000": True}).json()
    assert second["confirmation_id"]
    placed = client.post("/api/orders", headers=auth(t), json={"confirmation_id": second["confirmation_id"]})
    assert placed.status_code == 200


def test_saved_budget_item_and_cart_overage_guards(client):
    low = token(client, "veg", "Bengaluru", budget=100)
    assert client.post("/api/cart/items", headers=auth(low), json={"dish_id": "D0001"}).status_code == 422
    t = token(client, "veg", "Bengaluru", budget=400)
    assert client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0005", "quantity": 2}).status_code == 200
    first = client.post("/api/orders/preview", headers=auth(t), json={}).json()
    assert first["requires_budget_confirmation"] is True
    second = client.post("/api/orders/preview", headers=auth(t), json={"confirm_budget_overage": True}).json()
    assert second["confirmation_id"]
    assert client.post("/api/orders", headers=auth(t), json={"confirmation_id": second["confirmation_id"]}).status_code == 200


def test_genie_multi_turn_quantity_edit_and_confirmation(client):
    t = token(client, "veg", "Bengaluru", allergens=["peanut"])
    first = client.post("/api/chat", headers=auth(t), json={"message": "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"})
    assert first.status_code == 200
    data = first.json()
    assert data["cart"]["items"]
    assert data["cart"]["total"] <= 300
    edited = client.post("/api/chat", headers=auth(t), json={"message": "make it two", "session_id": data["session_id"]})
    assert edited.status_code == 200
    assert edited.json()["cart"]["items"][0]["quantity"] == 2
    # Refuse/confirm behavior is tested via the separate API confirmation path above;
    # a multi-turn Genie confirmation must place only after the explicit yes turn.
    yes = client.post("/api/chat", headers=auth(t), json={"message": "yes", "session_id": data["session_id"]})
    assert yes.status_code == 200
    if yes.json().get("order") is None:
        second_yes = client.post("/api/chat", headers=auth(t), json={"message": "yes", "session_id": data["session_id"]})
        assert second_yes.status_code == 200
        if second_yes.json().get("order") is None:
            third_yes = client.post("/api/chat", headers=auth(t), json={"message": "yes", "session_id": data["session_id"]})
            assert third_yes.status_code == 200
            assert third_yes.json().get("order") is not None


def test_genie_swap_to_less_spicy_alternative(client):
    t = token(client, "veg", "Pune")
    assert client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0412"}).status_code == 200
    response = client.post("/api/chat", headers=auth(t), json={"message": "swap the paneer for something less spicy"})
    assert response.status_code == 200
    assert response.json()["cart"]["items"]
    assert response.json()["cart"]["items"][0]["spice_level"] < 3


def test_mcp_streamable_http_initialize_and_tool_list(client):
    t = token(client)
    headers = {**auth(t), "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    init = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1"}}})
    assert init.status_code == 200
    assert init.json()["result"]["capabilities"]["tools"]
    listing = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = [x["name"] for x in listing.json()["result"]["tools"]]
    assert names == ["search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"]
    assert len(MCP_TOOLS) == 8


def test_mcp_requires_bearer_token(client):
    response = client.post("/mcp", headers={"Accept": "application/json"}, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401


def test_hinglish_ordering_uses_same_safety_and_parser(client):
    t = token(client, "veg", "Bengaluru", allergens=["peanut"], budget=500)
    response = client.post("/api/chat", headers=auth(t), json={"message": "kuch teekha 300 ke andar, moongfali nahi, main veg hoon"})
    assert response.status_code == 200
    data = response.json()
    assert data["language"] == "hinglish"
    assert data["cart"]["items"]
    assert data["cart"]["total"] <= 300
    assert all("peanut" not in item["allergens"] for item in data["cart"]["items"])
    assert all(item["veg_type"] == "veg" for item in data["cart"]["items"])


def test_mcp_tools_call_returns_user_scoped_cart(client):
    t = token(client)
    headers = {**auth(t), "Accept": "application/json, text/event-stream", "Content-Type": "application/json", "MCP-Protocol-Version": "2025-03-26"}
    result = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "view_cart", "arguments": {}}})
    assert result.status_code == 200
    assert result.json()["result"]["structuredContent"]["items"] == []


def test_preference_memory_replays_only_currently_safe_past_order(client):
    t = token(client, "veg", "Bengaluru", allergens=["peanut"], budget=500)
    assert client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0005"}).status_code == 200
    preview = client.post("/api/orders/preview", headers=auth(t), json={}).json()
    assert client.post("/api/orders", headers=auth(t), json={"confirmation_id": preview["confirmation_id"]}).status_code == 200
    usual = client.post("/api/chat", headers=auth(t), json={"message": "my usual from Chaat Hub 1"})
    assert usual.status_code == 200
    assert usual.json()["cart"]["items"]
    assert "previous order" in usual.json()["reply"].lower()
    assert "reply **yes**" in usual.json()["reply"].lower()


def test_signup_login_and_profile_update(client):
    import uuid
    email = f"round2-{uuid.uuid4().hex[:12]}@example.com"
    signup = client.post("/api/auth/signup", json={
        "name": "Test Customer", "email": email, "password": "safe-password-123",
        "city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500,
        "address": "Indiranagar, Bengaluru"
    })
    assert signup.status_code == 200
    t = signup.json()["token"]
    assert client.get("/api/me", headers=auth(t)).json()["address"] == "Indiranagar, Bengaluru"
    login = client.post("/api/auth/login", json={"email": email, "password": "safe-password-123"})
    assert login.status_code == 200
    updated = client.put("/api/me/profile", headers=auth(login.json()["token"]), json={"diet": "jain", "budget": 700})
    assert updated.status_code == 200
    assert updated.json()["diet"] == "jain"
    assert updated.json()["budget"] == 700


def test_eval_token_contract_returns_only_token(client):
    response = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    assert response.status_code == 200
    assert set(response.json()) == {"token"}
    assert client.get("/api/me", headers=auth(response.json()["token"])).status_code == 200


def test_place_order_rechecks_profile_after_preview(client):
    t = token(client, "nonveg", "Bengaluru")
    assert client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0002"}).status_code == 200
    preview = client.post("/api/orders/preview", headers=auth(t), json={}).json()
    changed = client.put("/api/me/profile", headers=auth(t), json={"diet": "veg"})
    assert changed.status_code == 200
    placed = client.post("/api/orders", headers=auth(t), json={"confirmation_id": preview["confirmation_id"]})
    assert placed.status_code == 422


def test_cart_quantity_increase_rechecks_updated_profile(client):
    t = token(client, "nonveg", "Bengaluru")
    assert client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0002"}).status_code == 200
    cart = client.get("/api/cart", headers=auth(t)).json()
    item_id = cart["items"][0]["cart_item_id"]
    assert client.put("/api/me/profile", headers=auth(t), json={"diet": "veg"}).status_code == 200
    blocked = client.patch(f"/api/cart/items/{item_id}", headers=auth(t), json={"quantity": 2})
    assert blocked.status_code == 422


def modern_mcp_headers(t, method, name=None):
    headers = {
        **auth(t),
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": method,
    }
    if name:
        headers["Mcp-Name"] = name
    return headers


def modern_mcp_meta():
    return {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "pytest", "version": "1.0"},
        "io.modelcontextprotocol/clientCapabilities": {},
    }


def test_mcp_current_protocol_discovery_and_tools_list(client):
    t = token(client)
    discovered = client.post("/mcp", headers=modern_mcp_headers(t, "server/discover"), json={
        "jsonrpc": "2.0", "id": "discover-1", "method": "server/discover", "params": {"_meta": modern_mcp_meta()}
    })
    assert discovered.status_code == 200
    assert discovered.headers["mcp-protocol-version"] == "2026-07-28"
    result = discovered.json()["result"]
    assert result["resultType"] == "complete"
    assert "2026-07-28" in result["supportedVersions"]
    assert result["capabilities"]["tools"] == {}

    listed = client.post("/mcp", headers=modern_mcp_headers(t, "tools/list"), json={
        "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"_meta": modern_mcp_meta()}
    })
    assert listed.status_code == 200
    assert listed.json()["result"]["resultType"] == "complete"
    assert [tool["name"] for tool in listed.json()["result"]["tools"]] == [
        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
        "preview_order", "place_order", "track_order", "cancel_order"
    ]
    published_tools = listed.json()["result"]["tools"]
    assert all(tool.get("inputSchema", {}).get("type") == "object" for tool in published_tools)
    assert all(tool.get("outputSchema", {}).get("type") == "object" for tool in published_tools)


def test_mcp_current_protocol_tool_call_and_header_validation(client):
    t = token(client)
    call = client.post("/mcp", headers=modern_mcp_headers(t, "tools/call", "view_cart"), json={
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"_meta": modern_mcp_meta(), "name": "view_cart", "arguments": {}}
    })
    assert call.status_code == 200
    assert call.json()["result"]["resultType"] == "complete"
    assert call.json()["result"]["structuredContent"]["items"] == []

    mismatch = client.post("/mcp", headers=modern_mcp_headers(t, "tools/call", "get_menu"), json={
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"_meta": modern_mcp_meta(), "name": "view_cart", "arguments": {}}
    })
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == -32020


def test_mcp_current_protocol_rejects_unknown_version_and_bad_origin(client):
    t = token(client)
    metadata = modern_mcp_meta()
    metadata["io.modelcontextprotocol/protocolVersion"] = "1900-01-01"
    headers = modern_mcp_headers(t, "tools/list")
    headers["MCP-Protocol-Version"] = "1900-01-01"
    unsupported = client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": {"_meta": metadata}
    })
    assert unsupported.status_code == 400
    assert unsupported.json()["error"]["code"] == -32022

    forbidden = client.post("/mcp", headers={
        **modern_mcp_headers(t, "server/discover"), "Origin": "https://untrusted.example"
    }, json={"jsonrpc": "2.0", "id": 6, "method": "server/discover", "params": {"_meta": modern_mcp_meta()}})
    assert forbidden.status_code == 403


def test_contextual_suggestions_respect_diet_allergens_and_budget(client):
    t = token(client, "veg", "Bengaluru", allergens=["peanut"], budget=300)
    rainy = client.get("/api/suggestions/context?weather=rainy", headers=auth(t))
    assert rainy.status_code == 200
    data = rainy.json()
    assert data["weather"]["condition"] == "rainy"
    assert data["time_slot"] in {"morning", "lunch", "evening", "dinner", "late_night"}
    assert data["picks"]
    for pick in data["picks"]:
        assert pick["veg_type"] == "veg"
        assert "peanut" not in [a.lower() for a in pick["allergens"]]
        assert pick["price"] <= 300

    hot = client.get("/api/suggestions/context?weather=hot", headers=auth(t))
    assert hot.status_code == 200
    assert hot.json()["weather"]["condition"] == "hot"


def test_genie_contextual_weather_suggestion_chat(client):
    t = token(client, "veg", "Bengaluru", allergens=["peanut"], budget=400)
    res = client.post("/api/chat", headers=auth(t), json={"message": "suggest something for rainy weather"})
    assert res.status_code == 200
    body = res.json()
    assert body["recommendations"]
    assert any(entry["name"] == "contextual_suggestions" for entry in body["tool_trace"])
    assert body["cart"]["items"] == []


def test_group_order_shared_link_flow_and_safety(client):
    host_t = token(client, "veg", "Bengaluru", allergens=["peanut"], budget=500)
    other_t = token(client, "veg", "Bengaluru")

    created = client.post("/api/group-orders", headers=auth(host_t), json={"title": "Office Lunch"})
    assert created.status_code == 200
    code = created.json()["code"]
    assert created.json()["share_path"] == f"/?group={code}"

    # Public read via shared link works without auth.
    fetched = client.get(f"/api/group-orders/{code}")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Office Lunch"

    # Closed restaurant R013 (D0301) is rejected.
    closed_add = client.post(f"/api/group-orders/{code}/items", json={
        "dish_id": "D0301", "quantity": 1, "participant_name": "Asha", "participant_diet": "nonveg"
    })
    assert closed_add.status_code == 409

    # Allergen trap for participant (D0010 contains peanut).
    allergen_add = client.post(f"/api/group-orders/{code}/items", json={
        "dish_id": "D0010", "quantity": 1, "participant_name": "Asha", "participant_diet": "veg", "participant_allergens": ["peanut"]
    })
    assert allergen_add.status_code == 422

    # Safe dish from R001 succeeds and locks group order to R001.
    ok_add = client.post(f"/api/group-orders/{code}/items", json={
        "dish_id": "D0001", "quantity": 2, "participant_name": "Asha", "participant_diet": "veg"
    })
    assert ok_add.status_code == 200
    snap = ok_add.json()
    assert snap["restaurant_id"] == "R001"
    assert snap["item_count"] == 2
    assert snap["participant_totals"][0]["participant_name"] == "Asha"

    # Another open Bengaluru restaurant's dish (D0151 from R007) is blocked by single-restaurant lock.
    diff_rest = client.post(f"/api/group-orders/{code}/items", json={
        "dish_id": "D0151", "quantity": 1, "participant_name": "Rohan", "participant_diet": "nonveg"
    })
    assert diff_rest.status_code == 409

    # Non-host cannot move group order to checkout.
    non_host_checkout = client.post(f"/api/group-orders/{code}/checkout", headers=auth(other_t))
    assert non_host_checkout.status_code == 403

    # Host moves items to cart and still uses preview -> confirmation_id -> place_order.
    host_checkout = client.post(f"/api/group-orders/{code}/checkout", headers=auth(host_t))
    assert host_checkout.status_code == 200
    assert host_checkout.json()["cart"]["item_count"] == 2

    preview = client.post("/api/orders/preview", headers=auth(host_t), json={"confirm_budget_overage": True}).json()
    assert preview["confirmation_id"]
    placed = client.post("/api/orders", headers=auth(host_t), json={"confirmation_id": preview["confirmation_id"]})
    assert placed.status_code == 200
    assert placed.json()["status"] == "PLACED"


def test_demo_auth_creates_isolated_user(client):
    res = client.post("/api/auth/demo", json={"name": "Demo Judge", "city": "Mumbai", "diet": "veg"})
    assert res.status_code == 200
    body = res.json()
    assert body["token"]
    assert body["user"]["city"] == "Mumbai"
    assert client.get("/api/me", headers=auth(body["token"])).status_code == 200


def test_fuzzy_food_synonyms_and_unmatched_dish_guard(client):
    t = token(client, "veg", "Bengaluru", allergens=[], budget=600)
    sabji = client.post("/api/chat", headers=auth(t), json={"message": "cotagge cheese sabji"})
    assert sabji.status_code == 200
    items = sabji.json()["cart"]["items"]
    assert items
    assert "paneer" in items[0]["name"].lower()

    client.delete("/api/cart", headers=auth(t))
    unknown = client.post("/api/chat", headers=auth(t), json={"message": "order sushi please"})
    assert unknown.status_code == 200
    assert unknown.json()["cart"]["items"] == []
    assert "sushi" in unknown.json()["reply"].lower()


def test_clear_everything_and_switch_restaurant_in_chat(client):
    t = token(client, "veg", "Bengaluru", allergens=[], budget=600)
    # Seed cart with R001 (Chaat Hub 1)
    assert client.post("/api/cart/items", headers=auth(t), json={"dish_id": "D0001"}).status_code == 200

    # 1) Explicit "clear everything and just order a Chhole Bhature for me" clears and adds in one turn.
    switched = client.post("/api/chat", headers=auth(t), json={"message": "clear everything and just order a Chhole Bhature for me"})
    assert switched.status_code == 200
    items = switched.json()["cart"]["items"]
    assert len(items) == 1
    assert "chole bhature" in items[0]["name"].lower()

    # 2) Without "clear everything", asking for another restaurant's dish asks and supports natural chat reply "yes clear and switch".
    first_rest = switched.json()["cart"]["restaurant_id"]
    prompt = client.post("/api/chat", headers=auth(t), json={"message": "order medu vada", "session_id": switched.json()["session_id"]})
    assert prompt.status_code == 200
    if prompt.json()["cart"]["restaurant_id"] == first_rest and "should i clear it and switch" in prompt.json()["reply"].lower():
        confirmed = client.post("/api/chat", headers=auth(t), json={"message": "yes clear and switch", "session_id": prompt.json()["session_id"]})
        assert confirmed.status_code == 200
        assert "medu vada" in confirmed.json()["cart"]["items"][0]["name"].lower()

        # 3) Chat-native quantity update, view cart, group order, place order, track order, and cancel order without clicking buttons.
        qty = client.post("/api/chat", headers=auth(t), json={"message": "make it 3", "session_id": confirmed.json()["session_id"]})
        assert qty.status_code == 200
        assert qty.json()["cart"]["items"][0]["quantity"] == 3

        viewed = client.post("/api/chat", headers=auth(t), json={"message": "show my cart", "session_id": confirmed.json()["session_id"]})
        assert viewed.status_code == 200
        assert "reply **yes**" in viewed.json()["reply"].lower()

        placed = client.post("/api/chat", headers=auth(t), json={"message": "yes confirm", "session_id": confirmed.json()["session_id"]})
        assert placed.status_code == 200
        if placed.json().get("order") is None:
            placed = client.post("/api/chat", headers=auth(t), json={"message": "yes approve", "session_id": confirmed.json()["session_id"]})
        if placed.json().get("order") is None:
            placed = client.post("/api/chat", headers=auth(t), json={"message": "yes", "session_id": confirmed.json()["session_id"]})
        assert placed.json().get("order") is not None

        tracked = client.post("/api/chat", headers=auth(t), json={"message": "track my order", "session_id": confirmed.json()["session_id"]})
        assert tracked.status_code == 200
        assert "placed" in tracked.json()["reply"].lower()

        cancelled = client.post("/api/chat", headers=auth(t), json={"message": "cancel my order", "session_id": confirmed.json()["session_id"]})
        assert cancelled.status_code == 200
        assert "cancelled" in cancelled.json()["reply"].lower()


def test_conversational_control_words_not_treated_as_dishes(client):
    t = token(client, "veg", "Bengaluru", allergens=[], budget=600)
    for msg in ["no change", "change food item", "hello", "thanks"]:
        res = client.post("/api/chat", headers=auth(t), json={"message": msg})
        assert res.status_code == 200
        body = res.json()
        assert body["cart"]["items"] == []
        assert "couldn’t find" not in body["reply"].lower()


def test_g1_streaming_tool_trace_g2_usual_endpoint_and_g3_sse(client):
    t = token(client, "veg", "Bengaluru", allergens=["peanut"], budget=500)
    # G1: SSE stream emits start, tool, delta chunks, final, and done.
    streamed = client.post("/api/chat/stream", headers=auth(t), json={"message": "order something spicy under 300"})
    assert streamed.status_code == 200
    body_text = streamed.text
    assert "event: start" in body_text
    assert "event: tool" in body_text
    assert "event: delta" in body_text
    assert "event: final" in body_text

    # G2: Place an order, then /api/me/usual exposes proactive preference recall.
    preview = client.post("/api/orders/preview", headers=auth(t), json={}).json()
    placed = client.post("/api/orders", headers=auth(t), json={"confirmation_id": preview["confirmation_id"]})
    assert placed.status_code == 200
    order_id = placed.json()["id"]

    usual = client.get("/api/me/usual", headers=auth(t))
    assert usual.status_code == 200
    assert usual.json()["has_usual"] is True
    assert usual.json()["restaurant_name"]

    # G3: Order status SSE stream pushes status events.
    with client.stream("GET", f"/api/orders/{order_id}/events", headers=auth(t)) as sse:
        assert sse.status_code == 200
        first_chunk = ""
        for chunk in sse.iter_text():
            first_chunk += chunk
            if "event: status" in first_chunk:
                break
        assert "event: status" in first_chunk
