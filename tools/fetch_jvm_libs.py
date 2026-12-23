#!/usr/bin/env python3
"""Download the pinned Java runtime libraries into runtime/ and verify SHA-256."""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from common import RUNTIME

MAVEN_CENTRAL = "https://repo1.maven.org/maven2"
FABRIC_MAVEN = "https://maven.fabricmc.net"

ARTIFACTS = [
    (
        "fabric-loader-0.20.1.jar",
        f"{FABRIC_MAVEN}/net/fabricmc/fabric-loader/0.20.1/fabric-loader-0.20.1.jar",
        "d0c5a082e07410aaff9de7ab196aa6b4236002870f9ba3ad5c1260fcce5110ad",
    ),
    (
        "fabric-api-0.170.0+26.3.jar",
        f"{FABRIC_MAVEN}/net/fabricmc/fabric-api/fabric-api/0.170.0%2B26.3/fabric-api-0.170.0%2B26.3.jar",
        "b09d2387498d66f1abaf68a88ad7d26e9f59d2a3eb75e6f7c4cd25b4972ce63b",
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
            urllib.request.urlretrieve(url, partial)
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
