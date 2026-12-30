from unittest.mock import Mock, patch

import httpx
import pytest

from goodreads_mcp.client import GoodreadsClient


def response(status, **headers):
    return httpx.Response(status, request=httpx.Request("GET", "https://example.org"),
                          headers=headers, json={"data": {"ok": True}})


def test_proxy(monkeypatch):
    monkeypatch.setenv("GOODREADS_PROXY", "http://user:p%40ss@localhost:8080")
    with patch("goodreads_mcp.client.httpx.Client") as create:
        assert GoodreadsClient().client is create.return_value
        proxy = create.call_args.kwargs["proxy"]
        assert proxy.auth == ("user", "p@ss")
        assert proxy.url.host == "localhost"
        assert proxy.url.port == 8080


def test_proxy_default(monkeypatch):
    monkeypatch.delenv("GOODREADS_PROXY", raising=False)
    with patch("goodreads_mcp.client.httpx.Client") as create:
        assert GoodreadsClient().client is create.return_value
        assert create.call_args.kwargs["proxy"] is None


def test_invalid_proxy_redacted(monkeypatch):
    monkeypatch.setenv("GOODREADS_PROXY", "http://user:secret@host:invalid")
    with pytest.raises(ValueError, match="GOODREADS_PROXY") as error:
        GoodreadsClient().get("/")
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("value", ["6", "-1", "many"])
def test_invalid_count(monkeypatch, value):
    monkeypatch.setenv("GOODREADS_MAX_RETRIES", value)
    with pytest.raises(ValueError, match="GOODREADS_MAX_RETRIES"):
        GoodreadsClient()


@patch("goodreads_mcp.client.time.sleep")
def test_graphql_retry(sleep, monkeypatch):
    monkeypatch.setenv("GOODREADS_MAX_RETRIES", "2")
    client = Mock()
    client.request.side_effect = [httpx.ConnectError("SSL EOF"), response(503), response(200)]
    gr = GoodreadsClient(_client=client, _graphql_config=("https://example.org", "test"))
    assert gr.graphql("query { ok }") == {"ok": True}
    assert client.request.call_count == 3
    assert [int(c.args[0]) for c in sleep.call_args_list] == [1, 2]


@pytest.mark.parametrize("count", [0, 2])
@patch("goodreads_mcp.client.time.sleep")
def test_retry_limit(sleep, count):
    client = Mock()
    client.request.side_effect = httpx.ReadTimeout("timeout")
    with pytest.raises(httpx.ReadTimeout):
        GoodreadsClient(max_retries=count, _client=client).get("/")
    assert client.request.call_count == count + 1
    assert sleep.call_count == count


@pytest.mark.parametrize("status", [403, 407, 404, 429])
@patch("goodreads_mcp.client.time.sleep")
def test_no_retry(sleep, status):
    client = Mock()
    client.request.return_value = response(status, **{"Retry-After": "90"})
    with pytest.raises(httpx.HTTPStatusError):
        GoodreadsClient(_client=client).get("/")
    sleep.assert_not_called()
    assert client.request.call_count == 1


@patch("goodreads_mcp.client.time.sleep")
def test_retry_after(sleep):
    client = Mock()
    client.request.side_effect = [response(429, **{"Retry-After": "4"}), response(200)]
    assert GoodreadsClient(_client=client).get("/").status_code == 200
    assert 4 <= sleep.call_args.args[0] <= 4.5
