#!/usr/bin/env python3
"""Download the pinned Java runtime libraries into runtime/ and verify SHA-256."""

from __future__ import annotations

import hashlib
import http.client
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from common import RUNTIME

MAVEN_CENTRAL = "https://repo1.maven.org/maven2"
FABRIC_MAVEN = "https://maven.fabricmc.net"
REQUEST_TIMEOUT_SECONDS = 60.0
MAX_ATTEMPTS = 5
INITIAL_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 60.0  # also caps server-provided Retry-After delays
RETRYABLE_HTTP_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})

ARTIFACTS = [
    (
        "fabric-loader-0.20.1.jar",
        f"{FABRIC_MAVEN}/net/fabricmc/fabric-loader/0.20.1/fabric-loader-0.20.1.jar",
        "d0c5a082e07410aaff9de7ab196aa6b4236002870f9ba3ad5c1260fcce5110ad",
    ),
    (
        "fabric-api-0.170.1+26.4.1.jar",
        f"{FABRIC_MAVEN}/net/fabricmc/fabric-api/fabric-api/0.170.1%2B26.4.1/fabric-api-0.170.1%2B26.4.1.jar",
        "f12968c58ba86ada3840f3cab59db7e695974498b7aa85f7b8c759201a1f977b",
    ),
    (
        "asm-9.10.1.jar",
        f"{FABRIC_MAVEN}/org/ow2/asm/asm/9.10.1/asm-9.10.1.jar",
        "ed825d10ab1399c8c0cb669e688cf0c8c82629b4c8399b58352b68e92ca10fcb",
    ),
    (
        "asm-analysis-9.10.1.jar",
        f"{FABRIC_MAVEN}/org/ow2/asm/asm-analysis/9.10.1/asm-analysis-9.10.1.jar",
        "dede75a21306b65974ecd8f87114ff6970f09fb794157a4ca09ab25c888c2bfc",
    ),
    (
        "asm-commons-9.10.1.jar",
        f"{FABRIC_MAVEN}/org/ow2/asm/asm-commons/9.10.1/asm-commons-9.10.1.jar",
        "6d0abefb7cbf972ea16edb37ec14835372505063a45f976ab7ea889ed9497895",
    ),
    (
        "asm-tree-9.10.1.jar",
        f"{FABRIC_MAVEN}/org/ow2/asm/asm-tree/9.10.1/asm-tree-9.10.1.jar",
        "3dfb0d5b6a106cd40b5b250e39935fbf2f927f4477546a5369a3ac609cf0506b",
    ),
    (
        "asm-util-9.10.1.jar",
        f"{FABRIC_MAVEN}/org/ow2/asm/asm-util/9.10.1/asm-util-9.10.1.jar",
        "1bb99d091fba2597dc6d51193e9bbcf0d8447e7ed96bd8f0198b18152f09655c",
    ),
    (
        "slf4j-api-2.0.16.jar",
        f"{MAVEN_CENTRAL}/org/slf4j/slf4j-api/2.0.16/slf4j-api-2.0.16.jar",
        "a12578dde1ba00bd9b816d388a0b879928d00bab3c83c240f7013bf4196c579a",
    ),
    (
        "gson-2.14.0.jar",
        f"{MAVEN_CENTRAL}/com/google/code/gson/gson/2.14.0/gson-2.14.0.jar",
        "2cbd119bf1961c28788310963dc80ba65f58cdeec1dd139c8bdb1240faa2c36f",
    ),
    (
        "log4j-api-2.24.3.jar",
        f"{MAVEN_CENTRAL}/org/apache/logging/log4j/log4j-api/2.24.3/log4j-api-2.24.3.jar",
        "5b4a0a0cd0e751ded431c162442bdbdd53328d1f8bb2bae5fc1bbeee0f66d80f",
    ),
    (
        "log4j-core-2.24.3.jar",
        f"{MAVEN_CENTRAL}/org/apache/logging/log4j/log4j-core/2.24.3/log4j-core-2.24.3.jar",
        "7eb4084596ae25bd3c61698e48e8d0ab65a9260758884ed5cbb9c6e55c44a56a",
    ),
    (
        "log4j-slf4j2-impl-2.24.3.jar",
        f"{MAVEN_CENTRAL}/org/apache/logging/log4j/log4j-slf4j2-impl/2.24.3/log4j-slf4j2-impl-2.24.3.jar",
        "cdaac22e40ec30c4096e1ebe8c454c8826c0d1c378d7db5d7b3ad166354b0bd3",
    ),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _retry_delay(attempt: int, error: BaseException | None = None) -> float:
    if isinstance(error, urllib.error.HTTPError) and error.headers is not None:
        retry_after = error.headers.get("Retry-After")
        if retry_after:
            try:
                delay = float(retry_after)
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                except (TypeError, ValueError):
                    retry_at = None
                if retry_at is not None:
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    delay = (retry_at - datetime.now(timezone.utc)).total_seconds()
                else:
                    delay = None
            if delay is not None:
                return max(0.0, min(delay, MAX_BACKOFF_SECONDS))
    return min(INITIAL_BACKOFF_SECONDS * (2 ** (attempt - 1)), MAX_BACKOFF_SECONDS)


def download(url: str, destination: Path) -> None:
    request = urllib.request.Request(
        url, headers={"User-Agent": "ferroloom-fetch-jvm-libs/1"}
    )
    for attempt in range(1, MAX_ATTEMPTS + 1):
        destination.unlink(missing_ok=True)
        try:
            with (
                urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response,
                destination.open("wb") as handle,
            ):
                while chunk := response.read(1024 * 1024):
                    handle.write(chunk)
            return
        except urllib.error.HTTPError as error:
            status = error.code
            error.close()
            if status not in RETRYABLE_HTTP_STATUS or attempt == MAX_ATTEMPTS:
                raise
            delay = _retry_delay(attempt, error)
            print(
                f"retrying {url} after HTTP {status} "
                f"(attempt {attempt}/{MAX_ATTEMPTS}, waiting {delay:.1f}s)",
                file=sys.stderr,
                flush=True,
            )
        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            http.client.HTTPException,
        ) as error:
            if attempt == MAX_ATTEMPTS:
                raise
            delay = _retry_delay(attempt)
            print(
                f"retrying {url} after {error} "
                f"(attempt {attempt}/{MAX_ATTEMPTS}, waiting {delay:.1f}s)",
                file=sys.stderr,
                flush=True,
            )
        time.sleep(delay)


def ensure_runtime() -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    for filename, url, expected in ARTIFACTS:
        destination = RUNTIME / filename
        if destination.is_file() and sha256(destination) == expected:
            print(f"ok       {filename}")
            continue

        print(f"fetching {filename}")
        partial = destination.with_name(destination.name + ".part")
        try:
            download(url, partial)
            actual = sha256(partial)
            if actual != expected:
                raise SystemExit(
                    f"sha256 mismatch for {filename}: expected {expected}, got {actual}"
                )
            partial.replace(destination)
        finally:
            partial.unlink(missing_ok=True)
        print(f"verified {filename}")


if __name__ == "__main__":
    ensure_runtime()
