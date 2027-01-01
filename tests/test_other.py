from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from splunk_downloader import SplunkDownloader, get_data_from_url
from splunk_downloader.constants import URLS


@pytest.fixture
def downloader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SplunkDownloader:
    monkeypatch.chdir(tmp_path)
    instance = SplunkDownloader(cache=False)
    response = Mock(content=b'<a class="splunk-btn" data-link="example"></a>')
    instance.session.get = Mock(return_value=response)
    return instance


def test_download_page(downloader: SplunkDownloader, tmp_path: Path) -> None:
    data = downloader.download_page("https://example.com", None)
    path = tmp_path / "page.html"
    assert downloader.download_page("https://example.com", path) == data
    assert path.read_bytes() == data


def test_failed_download_not_cached(
    downloader: SplunkDownloader, tmp_path: Path
) -> None:
    response = requests.Response()
    response.status_code = 403
    response.url = "https://example.com"
    downloader.session.get = Mock(return_value=response)
    path = tmp_path / "page.html"
    with pytest.raises(requests.HTTPError):
        downloader.download_page(response.url, path)
    assert not path.exists()


def test_invalid_url(downloader: SplunkDownloader) -> None:
    with pytest.raises(ValueError):
        downloader.get_and_parse("invalid_url", cached=True)


@pytest.mark.parametrize("url", list(URLS.values()))
@pytest.mark.parametrize("cached", [True, False])
def test_get_and_parse(
    downloader: SplunkDownloader, tmp_path: Path, url: str, cached: bool
) -> None:
    cache_path = tmp_path / "cache"
    assert downloader.get_and_parse(url, cached=cached, cache_path=cache_path) == [
        "example"
    ]
    assert cache_path.exists() == cached


def test_cache_path_is_file(downloader: SplunkDownloader, tmp_path: Path) -> None:
    path = tmp_path / "file"
    path.touch()
    with pytest.raises(ValueError, match="is not a directory"):
        downloader.get_and_parse("https://example.com", cache_path=path, cached=True)


def test_get_data_from_url() -> None:
    with pytest.raises(ValueError, match="Couldn't get version from url"):
        get_data_from_url("invalid_url")
    assert get_data_from_url("/releases/version/os/") is None


def test_livehybrid(downloader: SplunkDownloader) -> None:
    data = b"enterprise\t10.0.0\thash\tlinux/splunk-10.0.0-hash-linux-x86_64.tgz\n"
    downloader.session.get = Mock(return_value=Mock(content=data))
    results = list(downloader.parse_livehybrid())
    assert len(results) == 1
    assert str(results[0].version) == "10.0.0"
    assert results[0].os == "linux"
    assert results[0].package_type == "enterprise"
    assert results[0].url.endswith("linux/splunk-10.0.0-hash-linux-x86_64.tgz")
