"""Talking to the bridge: careful writes, pairing, pinned TLS, and API keys kept out of snapshots and errors."""
import json

import httpx
import pytest

import hue
from home import KEY, PHONE, fake_bridge


# --- Writing ------------------------------------------------------------------

def bridge_answering(*replies):
    replies = list(replies)

    def answer(request):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    return httpx.Client(base_url="https://bridge", transport=httpx.MockTransport(answer)), replies


def test_put_retries_when_the_bridge_is_busy():
    client, replies = bridge_answering(httpx.Response(429), httpx.Response(200, json={"data": [], "errors": []}))
    hue.send(client, "PUT", "light", "x", {})
    assert replies == []


def test_put_gives_up_when_the_bridge_stays_busy():
    client, replies = bridge_answering(*(httpx.Response(503) for _ in range(4)))
    with pytest.raises(SystemExit, match="503"):
        hue.send(client, "PUT", "light", "x", {})
    assert replies == []  # four tries, then it stops


def test_put_stops_on_errors_in_a_successful_reply():
    client, _ = bridge_answering(httpx.Response(200, json={"data": [], "errors": [{"description": "invalid value"}]}))
    with pytest.raises(SystemExit, match="invalid value"):
        hue.send(client, "PUT", "light", "x", {})


def test_put_stops_when_the_bridge_is_unreachable():
    client, _ = bridge_answering(httpx.ConnectError("no route to host"))
    with pytest.raises(SystemExit, match="Stopped. Run apply again"):
        hue.send(client, "PUT", "light", "x", {})


def test_snapshots_keep_connected_apps_but_not_their_keys(monkeypatch, tmp_path):
    fake_bridge(monkeypatch, tmp_path)
    v1 = hue.fetch(hue.bridge())["v1"]
    assert v1["config"]["whitelist"] == [{"name": "hue-tidy#cli"}, {"name": "Hue#iPhone"}]
    assert v1["scenes"]["1"]["owner"] == "<key of whitelist[1]>"  # a key also marks what its app made
    assert v1["schedules"]["1"]["command"]["address"] == "/api/<key of whitelist[1]>/groups/0/action"
    assert KEY not in json.dumps(v1) and PHONE not in json.dumps(v1)


def test_errors_never_show_the_api_key(monkeypatch, tmp_path):
    fake_bridge(monkeypatch, tmp_path, v1_status=503)
    with pytest.raises(SystemExit) as stop:
        hue.main("snapshot")
    assert "503" in str(stop.value) and KEY not in str(stop.value)


def test_commands_need_pairing_first(monkeypatch, tmp_path):
    monkeypatch.setattr(hue, "ENV", tmp_path / ".env")
    with pytest.raises(SystemExit, match="Not paired yet"):
        hue.bridge()


def test_a_hand_edited_env_file(monkeypatch, tmp_path):
    monkeypatch.setattr(hue, "ENV", tmp_path / ".env")
    hue.ENV.write_text(f"# my bridge\nHUE_BRIDGE=10.0.0.2\nHUE_ID=001788fffe000000\n\nHUE_KEY={KEY}\n")
    with hue.bridge() as client:
        assert client.headers["hue-application-key"] == KEY
    hue.ENV.write_text(f"HUE_BRIDGE=10.0.0.2\nHUE_KEY={KEY}\n")
    with pytest.raises(SystemExit, match="has no HUE_ID"):
        hue.bridge()


def test_a_bridge_connection_is_checked_against_the_paired_bridge():
    hook = hue.client("10.0.0.2", "001788fffe000000").event_hooks["request"][0]
    request = httpx.Request("GET", "https://10.0.0.2/clip/v2/resource")
    hook(request)
    assert request.extensions["sni_hostname"] == "001788fffe000000"  # the name its certificate must carry


def test_pairing_that_gets_an_odd_answer(monkeypatch):
    monkeypatch.setattr(hue.httpx, "get", lambda *args, **kwargs: httpx.Response(200, json={"bridgeid": "ABC"}))
    monkeypatch.setattr(hue, "client", lambda *args: httpx.Client(
        base_url="https://bridge", transport=httpx.MockTransport(lambda request: httpx.Response(200, json={}))))
    with pytest.raises(SystemExit, match="didn't answer the pairing request like a Hue bridge. Nothing was saved."):
        hue.pair("10.0.0.3")


def test_pairing_with_something_that_is_not_a_bridge(monkeypatch):
    monkeypatch.setattr(hue.httpx, "get", lambda *args, **kwargs: httpx.Response(200, text="<html>Sign in</html>"))
    with pytest.raises(SystemExit, match="doesn't answer like a Hue bridge"):
        hue.pair("10.0.0.3")
