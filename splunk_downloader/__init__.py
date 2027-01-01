"""Splunk downloader"""

import csv
import os
import re
import sys
import time
import urllib.parse
from collections.abc import Generator
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import click
import requests
from bs4 import BeautifulSoup, Tag
from bs4.element import ResultSet
from loguru import logger
from packaging.version import Version

from .constants import PACKAGES, TARGET_LINK_ATTR, TARGET_LINK_ATTR_FALLBACK, URLS
from .models import LinkData, SeenData

PACKAGE_MATCHER = re.compile(r"(" + "|".join(PACKAGES) + ")$")
VERSION_FINDER = re.compile(r"releases\/(?P<version>[^\/]+)\/(?P<os>[^\/]+)")

try:
    PACKAGE_VERSION = version("splunk-downloader")
except PackageNotFoundError:
    # Standalone builds may lack installed package metadata.
    PACKAGE_VERSION = "0.2.4"


class LiveHybridFormatError(ValueError):
    """The LiveHybrid feed no longer matches the supported schema."""


class SplunkDownloader:
    def __init__(self, cache: bool, user_agent: str | None = None) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": user_agent or f"splunk-downloader/{PACKAGE_VERSION}"}
        )
        self.cache = cache

    def download_page(self, url: str, cache_file: Path | None) -> bytes:
        """download the page and store it if cache_file is set"""
        logger.debug("Pulling URL {}", url)
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        if cache_file is not None:
            logger.info("Writing {}", cache_file)
            with open(cache_file, "wb") as file_handle:
                file_handle.write(response.content)
        return response.content

    @classmethod
    def _validate_url(cls, url: str) -> None:
        try:
            parsed_url = urllib.parse.urlparse(
                url
            )  # validate the url is right, we don't actually use the result
            if not parsed_url.scheme or not parsed_url.netloc:
                raise ValueError(f"URL '{url}' is missing a scheme or netloc")
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"Invalid URL '{url}': {e}")

    def get_and_parse(
        self, url: str, cache_path: Path | None = None, cached: bool | None = None
    ) -> list[str]:
        """grabs the url and soups it, returning a list of links"""

        self._validate_url(url)
        if cached or self.cache:
            if cache_path is None:
                cache_path = Path("./cache/")
            if not cache_path.exists():
                cache_path.mkdir(parents=True, exist_ok=True)
                logger.info("Created cache directory at {}", cache_path)
            if not cache_path.is_dir():
                raise ValueError(f"Cache path '{cache_path}' is not a directory!")
            cache_name = Path(urllib.parse.urlparse(url).path).name or "index.html"
            cache_file = cache_path / cache_name
            logger.info("Using cached file")

            if not os.path.exists(cache_file):
                logger.info(
                    "Cached file not found, downloading {} to {}", url, cache_file
                )
                self.download_page(url, cache_file=cache_file)
            else:
                update_time = os.stat(cache_file).st_mtime
                file_age = round(datetime.now(UTC).timestamp() - update_time, 0)
                logger.info("Cache file {} is {} seconds old.", cache_file, file_age)
            with open(cache_file, "r", encoding="utf8") as file_handle:
                soup = BeautifulSoup(file_handle.read(), "html.parser")
        else:
            soup = BeautifulSoup(
                self.download_page(url, cache_file=None), "html.parser"
            )
        links: ResultSet[Tag] = soup.find_all("a", class_="splunk-btn")
        retlinks = []
        for link in links:
            if not hasattr(link, "attrs"):
                logger.debug("No attrs on link, skipping: {}", link)
                continue
            datalink = link.attrs.get(TARGET_LINK_ATTR, None)
            if datalink is not None:
                datalink = str(datalink)
                if datalink.endswith(".ogg"):
                    logger.debug("Skipping .ogg link, weirdos: {}", link)
                    continue
                if datalink not in links:
                    retlinks.append(datalink)
                    logger.debug("Adding link to links: {}", datalink)
                continue
            datalink_fallback = link.attrs.get(TARGET_LINK_ATTR_FALLBACK, None)
            if datalink_fallback is not None:
                logger.debug("Falling back to wget link")
                datalink = str(datalink_fallback).split(" ")[-1].replace('"', "")
                if datalink.endswith(".ogg"):
                    logger.debug("Skipping .ogg wget link, weirdos: {}", link)
                    continue
                if datalink not in links:
                    retlinks.append(datalink)
                    logger.debug("Adding wget link to links: {}", datalink)
            else:
                logger.debug(
                    "Skipping link, doesn't have attr '{}': {}", TARGET_LINK_ATTR, link
                )
        return retlinks

    def parse_livehybrid(
        self, application: str | None = None
    ) -> Generator[LinkData, None, None]:
        cache_path = Path("./cache") / "livehybrid.tsv"
        url = "https://livehybrid.github.io/downloadSplunk/downloads.tsv"
        if cache_path.exists() and os.stat(cache_path).st_mtime > time.time() - 86400:
            logger.info("Using cached file at {}", cache_path)
            data_content = cache_path.read_text()
        else:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            data_content = self.download_page(url, cache_path).decode("utf-8")

        tsv_reader = csv.reader(data_content.splitlines(keepends=False), delimiter="\t")
        products = {
            "splunk": "splunk",
            "enterprise": "splunk",
            "universalforwarder": "universalforwarder",
            "forwarder": "universalforwarder",
        }
        known_os = {"linux", "windows", "osx", "solaris", "freebsd", "aix"}
        for line_number, row in enumerate(tsv_reader, start=1):
            if not row or all(not field.strip() for field in row):
                continue
            if row[0].strip().startswith("#"):
                continue
            if len(row) not in (4, 5):
                raise LiveHybridFormatError(
                    f"line {line_number}: expected four or five columns, got {len(row)}"
                )

            # The fifth column contains optional verification-file metadata.
            # It is deliberately ignored; package URLs remain the only output.
            source_product, release, build, paths = row[:4]
            product = products.get(source_product)
            if product is None:
                raise LiveHybridFormatError(
                    f"line {line_number}: unknown product {source_product!r}"
                )
            try:
                Version(release)
            except ValueError as exc:
                raise LiveHybridFormatError(
                    f"line {line_number}: invalid release {release!r}"
                ) from exc
            if not build.strip():
                raise LiveHybridFormatError(f"line {line_number}: missing build")

            for package_path in paths.split():
                parts = package_path.split("/")
                if (
                    len(parts) != 2
                    or parts[0] not in known_os
                    or not parts[1]
                    or not PACKAGE_MATCHER.search(parts[1])
                    or any(c in package_path for c in ("?", "#", "\\", "%"))
                ):
                    raise LiveHybridFormatError(
                        f"line {line_number}: invalid package path {package_path!r}"
                    )
                url = (
                    f"https://download.splunk.com/products/{product}/"
                    f"releases/{release}/{package_path}"
                )
                data = get_data_from_url(url)
                if data is None:
                    raise LiveHybridFormatError(
                        f"line {line_number}: invalid package path {package_path!r}"
                    )
                if application is None or product == products.get(application):
                    yield data

    def download_link(self, url: str) -> bool:
        """downloads a link"""
        response = input(f"Would you like to download {url}? ")
        if response.strip().lower() not in ("y", "yes"):
            logger.info("Cancelled at user request")
            return False
        logger.info("Downloading {}", url)
        # this is intentionally a long-running task
        try:
            download_response = self.session.get(url, timeout=300)
            download_response.raise_for_status()
        except requests.RequestException as exc:
            raise click.ClickException(f"Download failed for {url}: {exc}") from exc
        filename = url.split("/")[-1]
        with open(filename, "wb") as download_handle:
            logger.info(
                "Writing {} bytes to {}", len(download_response.content), filename
            )
            download_handle.write(download_response.content)
        return True


def filter_by_latest(endstate: list[LinkData]) -> list[LinkData]:
    """filters by the latest version"""
    seen_list = []
    results = []
    for result in endstate:
        seen = SeenData.model_validate(result.model_dump())
        logger.debug("Checking if we have seen {}", seen.model_dump())
        if seen.model_dump() not in seen_list:
            seen_list.append(seen.model_dump())
            results.append(result)
    return results


def get_data_from_url(url: str) -> LinkData | None:
    """returns the version from the url"""

    result = VERSION_FINDER.search(url)
    if not result:
        raise ValueError(f"Couldn't get version from url: {url}")
    versionmatch = result.groupdict()

    package_type = PACKAGE_MATCHER.search(url)
    if package_type is None:
        logger.warning(f"Failed to parse package version from link: {url}")
        return None

    arch = get_arch_from_package(url)

    version_object = Version(versionmatch["version"])

    parsed = LinkData(
        arch=arch,
        version=version_object,
        url=url,
        os=versionmatch["os"],
        package_type=package_type.group(),
    )
    return parsed


def get_arch_from_package(url: str) -> str:
    """gets the arch from the package"""
    # .tar.Z fix is for solaris

    if "windows" in url:
        url = url.replace("-release", "")
    if "solaris" in url:
        url = url.replace(".tar.Z", ".tar")
    link_arch = url.split(".")[-2].split("-")[-1]

    return link_arch


def setup_logging(
    logger_object: Any = logger,
    debug: bool = True,
    log_sink: Any | None = sys.stderr,
) -> None:
    """does logging configuration"""
    # use the one from the environment, where possible
    loguru_level = os.getenv("LOGURU_LEVEL", "INFO")

    if debug:
        loguru_level = "DEBUG"

    logger_object.remove()
    logger_object.add(
        sink=log_sink,
        level=loguru_level,
    )


@click.command(help="Application needs to be either forwarder or enterprise.")
@click.option(
    "--cached",
    is_flag=True,
    default=False,
    help="Use a locally cached version of the source data.",
)
@click.option(
    "--arch", "-a", help="CPU Architecture filter - based on filename which is messy"
)
@click.option("--debug", "-d", is_flag=True, default=False, help="Enable debug mode")
@click.option(
    "--download",
    "-D",
    is_flag=True,
    default=False,
    help="Prompt to download to the local directory",
)
@click.argument(
    "application", type=click.Choice(["enterprise", "forwarder"], case_sensitive=False)
)
@click.option(
    "--version",
    "-v",
    "version_filter",
    help="Version to match, is used as a <version>* wildcard, if not included will list them all.",
)
@click.option(
    "--os",
    "-o",
    "os_filter",
    type=click.Choice(
        ["windows", "linux", "solaris", "osx", "freebsd", "aix"], case_sensitive=False
    ),
    help="OS string to match, valid options for Enterprise: (linux|windows|osx), Forwarder: (windows|linux|solaris|osx|freebsd|aix)",
)
@click.option(
    "--type",
    "-t",
    "packagetype",
    type=click.Choice(
        [el.replace("\\", "") for el in PACKAGES],
        case_sensitive=False,
    ),
    help="Package type to match.",
)
@click.option(
    "--latest",
    "-l",
    is_flag=True,
    help="Show only the latest version for any given os/package/arch combination.",
)
@click.option(
    "--include-livehybrid",
    is_flag=True,
    default=False,
    help="Include links from https://livehybrid.github.io/downloadSplunk/ in the results.",
)
@click.option(
    "--user-agent",
    envvar="SPLUNK_DOWNLOADER_USER_AGENT",
    help="Override the HTTP User-Agent header.",
)
def cli(
    application: str | None = None,
    debug: bool = False,
    version_filter: str = "",
    os_filter: str | None = None,
    download: bool = False,
    cached: bool = False,
    packagetype: str | None = None,
    arch: str | None = None,
    latest: bool = False,
    include_livehybrid: bool = False,
    user_agent: str | None = None,
) -> None:
    """does the CLI thing"""
    setup_logging(logger, debug)
    downloader = SplunkDownloader(cache=cached, user_agent=user_agent)

    if application is None:
        return
    if application.lower() not in ("enterprise", "forwarder"):
        logger.error(
            "Sorry, you need to select enterprise or forwarder, you selected: {}",
            application,
        )

    if os_filter:
        if application == "enterprise":
            valid_types = ["linux", "windows", "osx"]
        else:
            valid_types = ["windows", "linux", "solaris", "osx", "freebsd", "aix"]
        if os_filter not in valid_types:
            logger.error(
                "Package type set to {}, which isn't in the valid types for {} {}",
                os_filter,
                application,
                valid_types,
            )
            sys.exit(1)

    if packagetype != "":
        logger.debug("looking for package type: {}", packagetype)

    results: set[LinkData] = set()
    raw_links: list[str] = []
    successful_sources = 0
    failed_sources: list[str] = []
    for key in (application, f"{application}_current"):
        url = URLS.get(key)
        if url is None:
            continue
        try:
            raw_links.extend(downloader.get_and_parse(url=url, cached=cached))
            successful_sources += 1
        except requests.RequestException as exc:
            message = f"{url}: {exc}"
            failed_sources.append(message)
            click.echo(f"Warning: release listing unavailable: {message}", err=True)

    links = [
        data for link in raw_links if (data := get_data_from_url(link)) is not None
    ]

    livehybrid_succeeded = False
    if include_livehybrid:
        try:
            links.extend(list(downloader.parse_livehybrid(application)))
            livehybrid_succeeded = True
            successful_sources += 1
        except LiveHybridFormatError as exc:
            failed_sources.append(f"livehybrid: {exc}")
            click.echo(f"Warning: LiveHybrid format error: {exc}", err=True)
        except requests.RequestException as exc:
            failed_sources.append(f"livehybrid: {exc}")
            click.echo(f"Warning: livehybrid listing unavailable: {exc}", err=True)

    if not successful_sources:
        raise click.ClickException("No release listings could be fetched.")

    for link in links:
        logger.debug("Checking link {}", link)

        if os_filter and link.os != os_filter:
            logger.debug("Skipping {} as os does not match {}", link, os_filter)
            continue

        if version_filter and not str(link.version).startswith(version_filter):
            logger.debug("Skipping {} as version does not match {}", link, link)
            continue
        if packagetype and packagetype != link.package_type:
            logger.debug(
                "Skipping {} as package type does not match", link, packagetype
            )
            continue
        if arch and link.arch.lower() != arch.lower():
            logger.debug("Skipping {} as architecture does not match {}", link, arch)
            continue
        if link.model_dump() not in [r.model_dump() for r in results]:
            results.add(link)
    # A missing official listing means potentially incomplete results. Keep the
    # available URLs, but return 1 unless the explicitly opted-in LiveHybrid
    # listing succeeded. A failed fallback must not mask the partial failure.
    incomplete = bool(failed_sources) and not livehybrid_succeeded
    if not results:
        if incomplete:
            raise click.ClickException(
                "No matching releases found; one or more release listings were unavailable."
            )
        logger.error("No results found")
        return

    endstate: list[LinkData] = sorted(results, key=lambda k: k.version, reverse=True)

    # filter by latest
    if latest:
        endstate = filter_by_latest(endstate)

    # output stage
    for result in endstate:
        print(result.url)
        if download:
            downloader.download_link(result.url)

    # Exit only after printing any available matches for callers to consume.
    if incomplete:
        raise click.exceptions.Exit(1)
