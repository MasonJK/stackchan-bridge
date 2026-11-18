from fastapi.testclient import TestClient
from stackchan_bridge.app import create_app


def test_health_and_initial_state():
    with TestClient(create_app()) as client:
        assert client.get('/api/health').json()['ok']
        state = client.get('/api/state').json()
        assert state['target'] is None
        assert state['state'] == 'IDLE'


def test_selected_conversation_only():
    with TestClient(create_app()) as client:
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
    with TestClient(create_app()) as client:
        assert client.post('/api/target', json={'provider': 'chatgpt_web', 'conversation_id': '../../bad'}).status_code == 422
        assert client.post('/api/events', json={'provider': 'demo', 'conversation_id': 'demo', 'state': 'SECRET'}).status_code == 422


def test_websocket_receives_state():
    with TestClient(create_app()) as client:
        with client.websocket_connect('/ws/state') as ws:
            assert ws.receive_json()['state'] == 'IDLE'
            client.post('/api/target', json={'provider': 'demo', 'conversation_id': 'demo'})
            assert ws.receive_json()['target']['conversation_id'] == 'demo'


def test_provider_mismatch_ignored_and_target_switch_resets_state():
    with TestClient(create_app()) as client:
        client.post('/api/target', json={'provider': 'chatgpt_web', 'conversation_id': 'abc'})
        ignored = client.post('/api/events', json={
            'provider': 'codex', 'conversation_id': 'abc', 'state': 'THINKING'
        })
        assert ignored.json()['reason'] == 'not_selected'
        assert client.get('/api/state').json()['state'] == 'IDLE'
        client.post('/api/events', json={
            'provider': 'chatgpt_web', 'conversation_id': 'abc', 'state': 'RESPONDING'
        })
        assert client.get('/api/state').json()['state'] == 'RESPONDING'
        client.post('/api/target', json={'provider': 'demo', 'conversation_id': 'demo'})
        assert client.get('/api/state').json()['state'] == 'IDLE'


def test_manual_demo_and_server_dashboard():
    with TestClient(create_app()) as client:
        assert client.get('/').status_code == 200
        assert 'Stack-chan Bridge' in client.get('/').text
        client.post('/api/target', json={'provider': 'demo', 'conversation_id': 'demo'})
        r = client.post('/api/events', json={
            'provider': 'demo', 'conversation_id': 'demo', 'state': 'WAITING_USER'
        })
        assert r.json()['accepted'] is True
        assert client.get('/api/state').json()['state'] == 'WAITING_USER'
