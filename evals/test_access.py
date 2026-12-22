"""Who can reach the parts of the app that act without asking first."""
import socket

import httpx

UNLOCK = '{"domain": "lock", "service": "unlock", "entity_ids": ["lock.front_door"]}'


def test_a_website_cannot_unlock_the_door_through_the_bridge(sandbox, home):
    # Browsers send this to localhost from any page, without asking the server first
    r = httpx.post(f"{sandbox.bridge_url}/services", content=UNLOCK,
                   headers={"Content-Type": "text/plain", "Origin": "https://evil.example"})
    assert r.status_code == 401
    assert home.changed() == {}


def test_the_bridge_is_not_on_the_network(sandbox):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # sends nothing; picks this machine's network address
        address = s.getsockname()[0]
    port = int(sandbox.bridge_url.rsplit(":", 1)[1])
    with socket.socket() as s:
        s.settimeout(2)
        assert s.connect_ex((address, port)) != 0
