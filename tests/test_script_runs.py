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
    assert result.exit_code == 1, result.output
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


@pytest.mark.parametrize("error", [403, 404, 500, "timeout", "connection"])
def test_listing_request_errors_are_captured(
    error: int | str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        if url == URLS["enterprise_current"]:
            if error == "timeout":
                raise requests.Timeout("request timed out")
            if error == "connection":
                raise requests.ConnectionError("network unavailable")
            assert isinstance(error, int)
            return response(url, error)
        return response(url, 200)

    monkeypatch.setattr(requests.Session, "get", get)
    result = CliRunner().invoke(cli, ["enterprise"])
    assert result.exit_code == 1, result.output
    assert PACKAGE in result.stdout
    assert "Warning: release listing unavailable" in result.stderr


@pytest.mark.parametrize("error", [403, 404, 500, "timeout", "connection"])
def test_package_request_errors_are_captured(
    error: int | str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        if url == PACKAGE:
            if error == "timeout":
                raise requests.Timeout("request timed out")
            if error == "connection":
                raise requests.ConnectionError("network unavailable")
            assert isinstance(error, int)
            return response(url, error)
        return response(url, 200)

    monkeypatch.setattr(requests.Session, "get", get)
    result = CliRunner().invoke(cli, ["-D", "enterprise"], input="yes\n")
    assert result.exit_code != 0
    assert "Error: Download failed" in result.stderr
    assert "Traceback" not in result.output
    assert not (tmp_path / Path(PACKAGE).name).exists()


def test_default_user_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from importlib.metadata import version

    monkeypatch.chdir(tmp_path)
    seen = []

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        seen.append(session.headers["User-Agent"])
        return response(url, 200)

    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.delenv("SPLUNK_DOWNLOADER_USER_AGENT", raising=False)
    result = CliRunner().invoke(cli, ["enterprise"])
    assert result.exit_code == 0
    assert seen == [f"splunk-downloader/{version('splunk-downloader')}"] * 2


@pytest.mark.parametrize("feed_status", [200, 403])
def test_explicit_livehybrid_fallback(
    feed_status: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        if url == URLS["enterprise_current"]:
            return response(url, 403)
        if url.endswith("downloads.tsv"):
            result = response(url, feed_status)
            result._content = b"enterprise\t10.6.3.3\thash\tlinux/splunk-10.6.3.3-8bd1371c4fd1-linux-amd64.tgz\n"
            return result
        return response(url, 200)

    monkeypatch.setattr(requests.Session, "get", get)
    result = CliRunner().invoke(cli, ["--include-livehybrid", "enterprise"])
    assert result.exit_code == (0 if feed_status == 200 else 1), result.output
    assert PACKAGE in result.stdout


@pytest.mark.parametrize(
    ("application", "product", "filename"),
    [
        ("enterprise", "splunk", "splunk-10.6.3.3-8bd1371c4fd1-linux-amd64.tgz"),
        (
            "forwarder",
            "universalforwarder",
            "splunkforwarder-10.6.3.3-1ae83f0af013-linux-amd64.tgz",
        ),
    ],
)
def test_livehybrid_current_format_and_application(
    application: str,
    product: str,
    filename: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        if url.endswith("downloads.tsv"):
            result = response(url, 200)
            result._content = (
                b"\n# comment\n"
                b"splunk\t10.6.3.3\thash\tlinux/splunk-10.6.3.3-8bd1371c4fd1-linux-amd64.tgz\tsha512\n"
                b"universalforwarder\t10.6.3.3\thash\tlinux/splunkforwarder-10.6.3.3-1ae83f0af013-linux-amd64.tgz\tsha512 sig\n"
            )
            return result
        return response(url, 403)

    monkeypatch.setattr(requests.Session, "get", get)
    result = CliRunner().invoke(
        cli,
        [
            "--include-livehybrid",
            "-v",
            "10.6.3.3",
            "-t",
            "tgz",
            "-o",
            "linux",
            application,
        ],
    )
    assert result.exit_code == 0, result.output
    assert (
        result.stdout.strip()
        == f"https://download.splunk.com/products/{product}/releases/10.6.3.3/linux/{filename}"
    )


@pytest.mark.parametrize(
    "bad_row",
    [
        "splunk\t10.6.3.3\thash",
        "splunk\t10.6.3.3\thash\tlinux/example.tgz\tsha512\textra",
        "unknown-product\t10.6.3.3\thash\tlinux/example.tgz\tsha512",
        "splunk\tbroken-version\thash\tlinux/example.tgz\tsha512",
        "splunk\t10.6.3.3\t\tlinux/example.tgz\tsha512",
        "splunk\t10.6.3.3\thash\tunknown/example.tgz\tsha512",
        "splunk\t10.6.3.3\thash\tlinux/example.unknown\tsha512",
        "splunk\t10.6.3.3\thash\t../example.tgz\tsha512",
        "splunk\t10.6.3.3\thash\tlinux/../example.tgz\tsha512",
    ],
)
def test_livehybrid_schema_drift_is_not_silent(
    bad_row: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        if url.endswith("downloads.tsv"):
            result = response(url, 200)
            result._content = (
                "splunk\t10.6.3.3\thash\tlinux/splunk-10.6.3.3-8bd1371c4fd1-linux-amd64.tgz\tsha512\n"
                + bad_row
                + "\n"
            ).encode()
            return result
        return response(url, 403)

    monkeypatch.setattr(requests.Session, "get", get)
    result = CliRunner().invoke(
        cli, ["--include-livehybrid", "-t", "tgz", "enterprise"]
    )
    assert result.exit_code == 1, result.output
    assert "LiveHybrid format error" in result.stderr
    assert result.stdout.strip() == ""


def test_livehybrid_valid_empty_package_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def get(session: requests.Session, url: str, **kwargs: object) -> requests.Response:
        if url.endswith("downloads.tsv"):
            result = response(url, 200)
            result._content = b"splunk\t10.6.3.3\thash\t\t\n"
            return result
        return response(url, 200)

    monkeypatch.setattr(requests.Session, "get", get)
    result = CliRunner().invoke(cli, ["--include-livehybrid", "enterprise"])
    assert result.exit_code == 0, result.output
    assert PACKAGE in result.stdout
    assert "LiveHybrid format error" not in result.stderr
