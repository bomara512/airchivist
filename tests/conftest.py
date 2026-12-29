import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail any test that looks up a host. Checked at the end as well as refused at the time,
    because yt-dlp and the crawler catch connection errors and carry on."""
    asked = []

    def refuse(host, *_args, **_kwargs):
        asked.append(host)
        raise OSError(f"tests must not use the network ({host})")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    yield
    assert not asked, f"this test tried to reach {sorted(set(map(str, asked)))}: fake the fetch instead"
