"""Offline CLI regression tests."""

from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from click.testing import CliRunner

from splunk_downloader import cli
from splunk_downloader.constants import URLS

PACKAGE = (
    "https://download.splunk.com/products/splunk/releases/10.6.3.3/"
    "linux/splunk-10.6.3.3-8bd1371c4fd1-linux-amd64.tgz"
)


def response(url: str, status: int) -> requests.Response:
    result = requests.Response()
    result.url = url
    result.status_code = status
    result._content = f'<a class="splunk-btn" data-link="{PACKAGE}"></a>'.encode()
    return result


@pytest.mark.parametrize("failed", ["enterprise", "enterprise_current"])
@pytest.mark.parametrize("cached", [False, True])
def test_one_listing_forbidden(
    failed: str, cached: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    get = Mock(
        side_effect=lambda url, **kw: response(url, 403 if url == URLS[failed] else 200)
    )
    monkeypatch.setattr(requests.Session, "get", get)
    args = ["-v", "10.6.3.3", "-t", "tgz", "enterprise"]
    if cached:
        args.insert(0, "--cached")
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    assert PACKAGE in result.stdout
    assert get.call_count == 2
    if cached:
        assert not (tmp_path / "cache" / Path(URLS[failed]).name).exists()


def test_all_listings_forbidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        requests.Session, "get", Mock(side_effect=lambda url, **kw: response(url, 403))
    )
    result = CliRunner().invoke(cli, ["enterprise"])
    assert result.exit_code != 0
    assert "403" in result.output
    assert "No release listings" in result.output


@pytest.mark.parametrize("source", ["option", "environment"])
def test_user_agent(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    seen = []

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        seen.append(session.headers["User-Agent"])
        return response(url, 200)

    monkeypatch.setattr(requests.Session, "get", get)
    args = ["enterprise"]
    if source == "option":
        args[:0] = ["--user-agent", "Example client/1.0"]
    else:
        monkeypatch.setenv("SPLUNK_DOWNLOADER_USER_AGENT", "Example client/1.0")
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    assert seen == ["Example client/1.0"] * 2
