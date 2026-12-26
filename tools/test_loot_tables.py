#!/usr/bin/env python3
"""Tests for legacy loot-table normalization and unsupported-construct rejection."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from loot_tables import (  # noqa: E402
    LootTableError,
    normalize_copied_loot_tables,
    normalize_loot_table,
)


def legacy_slab_table() -> dict:
    return {
        "type": "minecraft:block",
        "pools": [
            {
                "rolls": 1.0,
                "bonus_rolls": 0.0,
                "conditions": [{"condition": "minecraft:survives_explosion"}],
                "entries": [
                    {
                        "type": "minecraft:item",
                        "functions": [
                            {
                                "function": "minecraft:set_count",
                                "conditions": [
                                    {
                                        "condition": "minecraft:block_state_property",
                                        "block": "example:slab",
                                        "properties": {"type": "double"},
                                    }
                                ],
                                "count": 2.0,
                                "add": False,
                            },
                            {"function": "minecraft:explosion_decay"},
                        ],
                        "name": "example:slab",
                    }
                ],
            }
        ],
    }


def expect_error(document: dict, needle: str) -> None:
    try:
        normalize_loot_table(document, label="example/loot_table/blocks/bad.json")
    except LootTableError as exc:
        message = str(exc)
    else:
        raise AssertionError(f"loot table unexpectedly accepted: {document}")
    assert needle in message, message
    assert "not evaluated by Horizon" in message or "refusing" in message, message


def main() -> None:
    normalized, changes = normalize_loot_table(
        legacy_slab_table(), label="example/loot_table/blocks/slab.json"
    )
    pool = normalized["pools"][0]
    assert pool["conditions"] == [{"type": "minecraft:survives_explosion"}], pool
    entry = pool["entries"][0]
    assert "functions" not in entry, entry
    modifiers = entry["modifier"]
    assert modifiers[0] == {
        "type": "minecraft:set_count",
        "conditions": [
            {
                "type": "minecraft:block_state_property",
                "block": "example:slab",
                "properties": {"type": "double"},
            }
        ],
        "count": 2.0,
        "add": False,
    }, modifiers[0]
    assert modifiers[1] == {"type": "minecraft:explosion_decay"}, modifiers[1]
    assert changes, changes

    canonical = {
        "type": "minecraft:block",
        "pools": [
            {
                "conditions": [{"type": "minecraft:survives_explosion"}],
                "entries": [{"type": "minecraft:item", "name": "example:block"}],
            }
        ],
    }
    same, no_changes = normalize_loot_table(canonical)
    assert same == canonical and no_changes == [], (same, no_changes)

    silk = {
        "pools": [
            {
                "entries": [
                    {
                        "type": "minecraft:item",
                        "functions": [
                            {
                                "function": "minecraft:set_count",
                                "count": 1,
                                "conditions": [
                                    {
                                        "condition": "minecraft:match_tool",
                                        "predicate": {
                                            "items": ["minecraft:diamond_pickaxe"],
                                            "enchantments": [
                                                {
                                                    "enchantment": "minecraft:silk_touch",
                                                    "levels": {"min": 1},
                                                }
                                            ],
                                        },
                                    }
                                ],
                            }
                        ],
                        "name": "example:ore",
                    }
                ]
            }
        ]
    }
    silk_normalized, silk_changes = normalize_loot_table(silk)
    silk_condition = silk_normalized["pools"][0]["entries"][0]["modifier"][0][
        "conditions"
    ][0]
    assert silk_condition == {
        "type": "minecraft:match_tool",
        "predicate": {
            "items": "minecraft:diamond_pickaxe",
            "predicates": {
                "minecraft:enchantments": [
                    {
                        "enchantments": "minecraft:silk_touch",
                        "levels": {"min": 1},
                    }
                ]
            },
        },
    }, silk_condition
    assert silk_changes, silk_changes

    for condition, expected in [
        ("minecraft:tool/can_silk_touch", "minecraft:tool/can_silk_touch"),
        (
            {"condition": "minecraft:tool/can_silk_touch"},
            "minecraft:tool/can_silk_touch",
        ),
    ]:
        named = {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "condition": condition,
                            "name": "example:block",
                        }
                    ]
                }
            ]
        }
        named_normalized, _ = normalize_loot_table(named)
        assert named_normalized["pools"][0]["entries"][0]["condition"] == expected, (
            condition,
            named_normalized,
        )

    expect_error(
        {
            "pools": [
                {
                    "conditions": [{"condition": "mymod:unsupported_condition"}],
                    "entries": [{"type": "minecraft:item", "name": "example:block"}],
                }
            ]
        },
        "mymod:unsupported_condition",
    )
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "functions": [{"function": "minecraft:set_custom_data"}],
                            "name": "example:block",
                        }
                    ]
                }
            ]
        },
        "minecraft:set_custom_data",
    )
    expect_error(
        {"pools": [{"entries": [{"type": "minecraft:unknown_entry"}]}]},
        "minecraft:unknown_entry",
    )
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "condition": {
                                "condition": "minecraft:match_tool",
                                "predicate": {"nbt": "{}"},
                            },
                            "name": "example:block",
                        }
                    ]
                }
            ]
        },
        "nbt",
    )
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "condition": "minecraft:unknown_string_condition",
                            "name": "example:block",
                        }
                    ]
                }
            ]
        },
        "minecraft:unknown_string_condition",
    )

    files = {
        "data/example/loot_tables/blocks/slab.json": json.dumps(
            legacy_slab_table()
        ).encode("utf-8"),
        "data/example/loot_table/blocks/broken.json": b"{not json",
    }
    try:
        normalize_copied_loot_tables(files, mod_id="example")
    except LootTableError as exc:
        assert "invalid JSON" in str(exc), str(exc)
    else:
        raise AssertionError("invalid loot JSON unexpectedly accepted")
    del files["data/example/loot_table/blocks/broken.json"]
    translated = normalize_copied_loot_tables(files, mod_id="example")
    assert "data/example/loot_table/blocks/slab.json" in files, files
    assert "data/example/loot_tables/blocks/slab.json" not in files, files
    assert translated, translated
    normalized_file = json.loads(
        files["data/example/loot_table/blocks/slab.json"].decode("utf-8")
    )
    assert normalized_file["pools"][0]["conditions"] == [
        {"type": "minecraft:survives_explosion"}
    ], normalized_file

    print("Loot table compatibility test passed.")


if __name__ == "__main__":
    main()
