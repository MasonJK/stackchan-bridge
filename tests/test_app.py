from uuid import uuid4

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from stackchan_bridge import app as app_module
from stackchan_bridge.app import create_app


def test_health_and_initial_state():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        assert client.get('/api/health').json()['ok']
        state = client.get('/api/state').json()
        assert state['target'] is None
        assert state['state'] == 'IDLE'


def test_selected_conversation_only():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        target = {'provider': 'chatgpt_web', 'conversation_id': 'chat-123'}
        assert client.post('/api/target', json=target).status_code == 200
        ignored = client.post('/api/events', json={**target, 'conversation_id': 'chat-456', 'state': 'THINKING'})
        assert ignored.json()['accepted'] is False
        assert client.get('/api/state').json()['state'] == 'IDLE'
        accepted = client.post('/api/events', json={**target, 'state': 'THINKING'})
        assert accepted.json()['accepted'] is True
        assert client.get('/api/state').json()['state'] == 'THINKING'
        client.delete('/api/target')
        assert client.get('/api/state').json()['target'] is None


def test_invalid_states_and_ids_rejected():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        assert client.post('/api/target', json={'provider': 'chatgpt_web', 'conversation_id': '../../bad'}).status_code == 422
        assert client.post('/api/events', json={'provider': 'demo', 'conversation_id': 'demo', 'state': 'SECRET'}).status_code == 422


def test_websocket_receives_state():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        with client.websocket_connect('ws://127.0.0.1:8765/ws/state') as ws:
            assert ws.receive_json()['state'] == 'IDLE'
            client.post('/api/target', json={'provider': 'demo', 'conversation_id': 'demo'})
            assert ws.receive_json()['target']['conversation_id'] == 'demo'


def test_provider_mismatch_ignored_and_target_switch_resets_state():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        client.post('/api/target', json={'provider': 'chatgpt_web', 'conversation_id': 'abc'})
        ignored = client.post('/api/events', json={
            'provider': 'codex', 'conversation_id': 'abc', 'state': 'THINKING'
        })
        assert ignored.json()['reason'] == 'not_selected'
        assert client.get('/api/state').json()['state'] == 'IDLE'
        client.post('/api/events', json={
            'provider': 'chatgpt_web', 'conversation_id': 'abc', 'state': 'THINKING'
        })
        assert client.get('/api/state').json()['state'] == 'THINKING'
        client.post('/api/target', json={'provider': 'demo', 'conversation_id': 'demo'})
        assert client.get('/api/state').json()['state'] == 'IDLE'


def test_manual_demo_and_server_dashboard():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        assert client.get('/').status_code == 200
        assert 'Stack-chan Bridge' in client.get('/').text
        client.post('/api/target', json={'provider': 'demo', 'conversation_id': 'demo'})
        r = client.post('/api/events', json={
            'provider': 'demo', 'conversation_id': 'demo', 'state': 'WAITING_USER'
        })
        assert r.json()['accepted'] is True
        assert client.get('/api/state').json()['state'] == 'WAITING_USER'


def test_observation_is_required_and_reselection_invalidates_previous_events():
    target = {"provider": "chatgpt_web", "conversation_id": "chat-123"}
    first = str(uuid4())
    second = str(uuid4())
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        selected = client.post("/api/target", json={**target, "observation_id": first}).json()
        assert selected["target"] == target
        assert "observation_id" not in selected
        event = {**target, "state": "THINKING"}
        missing = client.post("/api/events", json=event).json()
        assert missing["reason"] == "wrong_observation"
        assert client.post("/api/events", json={**event, "observation_id": first}).json()["accepted"]
        assert client.post("/api/target", json=target).json()["state"] == "THINKING"
        assert client.post("/api/events", json={**event, "observation_id": first}).json()["accepted"]
        client.post("/api/target", json={**target, "observation_id": second})
        stale = client.post("/api/events", json={**event, "observation_id": first}).json()
        assert stale["reason"] == "wrong_observation"
        assert stale["state"] == "IDLE"
        assert client.post("/api/demo", json={"state": "THINKING"}).json()["reason"] == "target_in_use"
        assert client.get("/api/state").json()["target"] == target


def test_observation_times_out_and_can_resume(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(app_module, "monotonic", lambda: clock[0])
    monkeypatch.setattr(app_module, "WATCHDOG_INTERVAL", 0.01)
    selection = {
        "provider": "codex",
        "conversation_id": "thread-1",
        "observation_id": str(uuid4()),
    }
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        client.post("/api/target", json=selection)
        with client.websocket_connect("ws://127.0.0.1:8765/ws/state") as ws:
            assert ws.receive_json()["state"] == "IDLE"
            client.post("/api/events", json={**selection, "state": "THINKING"})
            thinking = ws.receive_json()
            assert thinking["state"] == "THINKING"
            assert thinking["behavior"]["expression"] == "thoughtful"
            assert thinking["behavior"]["motion"]["tilt_degrees"] > 0
            clock[0] += app_module.OBSERVATION_TIMEOUT + 1
            assert ws.receive_json()["state"] == "IDLE"
            client.post("/api/events", json={**selection, "state": "WAITING_USER"})
            assert ws.receive_json()["state"] == "WAITING_USER"


def test_local_boundary_and_activity_payload():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        assert client.get("/api/state", headers={"Host": "example.com"}).status_code == 400
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("ws://127.0.0.1:8765/ws/state", headers={"Origin": "https://example.com"}):
                pytest.fail("WebSocket accepted an unrelated browser origin")
        result = client.post("/api/events", json={
            "provider": "demo", "conversation_id": "demo", "state": "IDLE", "text": "fixture",
        })
        assert result.status_code == 422


def test_preview_demo_without_a_selected_conversation():
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        result = client.post("/api/demo", json={"state": "THINKING"}).json()
        assert result["accepted"]
        assert result["target"] == {"provider": "demo", "conversation_id": "demo"}
        assert result["behavior"]["motion"]["pan_degrees"] > 0


@pytest.mark.parametrize(("legacy_state", "state"), [
    ("RESPONDING", "THINKING"),
    ("UNKNOWN", "IDLE"),
    ("ERROR", "IDLE"),
])
def test_legacy_activity_states_use_the_current_behaviors(legacy_state, state):
    target = {"provider": "chatgpt_web", "conversation_id": "chat-123"}
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        client.post("/api/target", json=target)
        result = client.post("/api/events", json={**target, "state": legacy_state}).json()
        assert result["accepted"]
        assert result["state"] == state
        assert client.get("/api/state").json()["state"] == state
