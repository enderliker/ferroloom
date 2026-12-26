#!/usr/bin/env python3
"""Parse Fabric metadata with the same string leniency as Fabric Loader's JsonReader.

Fabric Loader 0.20.1 reads maybe-malformed JSON with its bundled Gson JsonReader in
non-lenient mode. That reader still accepts raw control characters (for example a
literal newline in a description string), but rejects comments, unquoted names,
single-quoted strings, trailing commas and NaN/Infinity. Python's json module is
strict about control characters by default, so we use strict=False and explicitly
reject the non-standard constants instead of relaxing the rest of the grammar.
"""

from __future__ import annotations

import json


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def loads_fabric_json(data: bytes | str) -> object:
    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
    if text.startswith("\ufeff"):
        text = text[1:]
    return json.loads(text, strict=False, parse_constant=_reject_constant)
