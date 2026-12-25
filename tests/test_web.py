def test_home_page(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "Detexiv" in response.text
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert not response.cookies  # visitors get no cookies
