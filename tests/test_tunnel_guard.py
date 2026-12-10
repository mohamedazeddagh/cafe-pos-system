"""Public tunnel guard: internet requests (Cloudflare headers) may
only use the client QR menu surface; LAN requests are unaffected."""
import pytest

TUNNEL = {"cf-connecting-ip": "203.0.113.7",
          "x-forwarded-host": "abc-def.trycloudflare.com"}
PUBLIC_HOST = {"x-forwarded-host": "menu.example.com"}
LAN_HOST = {"x-forwarded-host": "192.168.1.12:8000"}


@pytest.mark.parametrize("path", [
    "/menu?table=1", "/client/menu?table=1",
    "/static/style.css", "/static/menu.js",
])
def test_tunnel_allows_client_menu(client, path):
    assert client.get(path, headers=TUNNEL).status_code == 200


def test_tunnel_allows_client_order(client, cashier_headers):
    # Own table: the session DB is shared, ordering on table 1 would
    # append to another test's open addition.
    resp = client.post("/tables", headers=cashier_headers,
                       json={"number": 93, "zone": "salle", "capacity": 2})
    assert resp.status_code == 201, resp.text
    menu = client.get("/client/menu?table=93", headers=TUNNEL).json()
    item_id = menu["menu"][0]["id"]
    resp = client.post("/client/orders", headers=TUNNEL,
                       json={"table": 93,
                             "items": [{"menu_item_id": item_id,
                                        "quantity": 1}]})
    assert resp.status_code == 201, resp.text


@pytest.mark.parametrize("method,path", [
    ("GET", "/"), ("GET", "/caisse"), ("GET", "/serveur"),
    ("GET", "/health"), ("GET", "/menu"),  # plain /menu = auth API
    ("POST", "/menu"), ("POST", "/auth/cashier/login"),
    ("POST", "/auth/waiter/login"), ("GET", "/orders/open"),
    ("GET", "/reports/daily"), ("GET", "/system/backup"),
    ("GET", "/system/tunnel-url"), ("GET", "/waiters"),
    ("GET", "/stock"), ("GET", "/docs"), ("GET", "/sw.js"),
])
def test_tunnel_blocks_admin_surface(client, method, path):
    resp = client.request(method, path, headers=TUNNEL, json={})
    assert resp.status_code == 403, (method, path, resp.status_code)


def test_public_forwarded_host_alone_is_tunnel(client):
    assert client.get("/", headers=PUBLIC_HOST).status_code == 403
    assert client.get("/menu?table=1",
                      headers=PUBLIC_HOST).status_code == 200


def test_lan_requests_unaffected(client):
    assert client.get("/health").status_code == 200
    assert client.get("/health", headers=LAN_HOST).status_code == 200
    # Wrong code reaches auth (401), not the guard (403).
    resp = client.post("/auth/cashier/login", json={"code": "wrong"})
    assert resp.status_code == 401


def test_tunnel_url_endpoint(client, cashier_headers, tmp_path,
                             monkeypatch):
    url_file = tmp_path / "tunnel-url.txt"
    monkeypatch.setenv("CAFE_TUNNEL_URL_FILE", str(url_file))
    # Cashier only.
    assert client.get("/system/tunnel-url").status_code in (401, 403)
    resp = client.get("/system/tunnel-url", headers=cashier_headers)
    assert resp.status_code == 200 and resp.json() == {"url": None}
    url_file.write_text("https://abc-def.trycloudflare.com\n")
    resp = client.get("/system/tunnel-url", headers=cashier_headers)
    assert resp.json() == {"url": "https://abc-def.trycloudflare.com"}
