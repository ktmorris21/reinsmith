from fastapi.testclient import TestClient

from backend.main import VERSION, app

client = TestClient(app)


def test_health():
    response = client.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok', 'version': VERSION}


def test_frontend():
    response = client.get('/')
    assert response.status_code == 200
    assert '<title>Reinsmith</title>' in response.text


def test_static_assets():
    assert client.get('/css/style.css').status_code == 200
    response = client.get('/js/app.js')
    assert response.status_code == 200
    assert '/api/health' in response.text


def test_missing_route():
    assert client.get('/api/nonexistent').status_code == 404
