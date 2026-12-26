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


def main() -> None:
    normalized, changes = normalize_loot_table(
        legacy_slab_table(), label="example/loot_table/blocks/slab.json"
    )
    pool = normalized["pools"][0]
    assert pool["condition"] == {"type": "minecraft:survives_explosion"}, pool
    assert "conditions" not in pool, pool
    entry = pool["entries"][0]
    assert "functions" not in entry, entry
    modifiers = entry["modifier"]
    assert modifiers[0] == {
        "type": "minecraft:set_count",
        "condition": {
            "type": "minecraft:match_block",
            "blocks": "example:slab",
            "state": {"type": "double"},
        },
        "count": 2.0,
        "add": False,
    }, modifiers[0]
    assert "block_state_property" not in json.dumps(normalized)
    assert modifiers[1] == {"type": "minecraft:explosion_decay"}, modifiers[1]
    assert changes, changes

    # The canonical 26.3 match_block spelling is left unchanged, and conflicting
    # legacy/current field names are rejected instead of picking one silently.
    canonical_match_block = {
        "pools": [
            {
                "entries": [
                    {
                        "type": "minecraft:item",
                        "condition": {
                            "type": "minecraft:match_block",
                            "blocks": "example:slab",
                            "state": {"type": "double"},
                        },
                        "name": "example:slab",
                    }
                ]
            }
        ]
    }
    same_match_block, match_changes = normalize_loot_table(canonical_match_block)
    assert same_match_block == canonical_match_block and match_changes == [], (
        same_match_block,
        match_changes,
    )
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "condition": {
                                "type": "minecraft:match_block",
                                "block": "example:one",
                                "blocks": "example:two",
                            },
                            "name": "example:block",
                        }
                    ]
                }
            ]
        },
        "conflicting block and blocks",
    )
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "condition": {
                                "condition": "minecraft:block_state_property",
                                "block": "example:slab",
                                "properties": {"type": "bottom"},
                                "state": {"type": "double"},
                            },
                            "name": "example:block",
                        }
                    ]
                }
            ]
        },
        "conflicting properties and state",
    )
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "condition": {
                                "condition": "minecraft:block_state_property",
                                "properties": {"type": "double"},
                            },
                            "name": "example:block",
                        }
                    ]
                }
            ]
        },
        "block_state_property has no block",
    )
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "condition": "minecraft:block_state_property",
                            "name": "example:block",
                        }
                    ]
                }
            ]
        },
        "needs its inline payload object",
    )

    canonical = {
        "type": "minecraft:block",
        "pools": [
            {
                "condition": {"type": "minecraft:survives_explosion"},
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
        "condition"
    ]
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
    assert normalized_file["pools"][0]["condition"] == {
        "type": "minecraft:survives_explosion"
    }, normalized_file

    # Multiple plural conditions become one all_of in the singular condition
    # field that both Horizon loot evaluators read.
    multi = normalize_loot_table(
        {
            "pools": [
                {
                    "conditions": [
                        {"condition": "minecraft:survives_explosion"},
                        {"condition": "minecraft:random_chance", "chance": 1.0},
                    ],
                    "entries": [{"type": "minecraft:item", "name": "example:block"}],
                }
            ]
        }
    )[0]
    assert multi["pools"][0]["condition"] == {
        "type": "minecraft:all_of",
        "terms": [
            {"type": "minecraft:survives_explosion"},
            {"type": "minecraft:random_chance", "chance": 1.0},
        ],
    }, multi

    # Legacy nested loot_table entry uses `name`; Horizon reads `value`.
    nested = normalize_loot_table(
        {
            "pools": [
                {
                    "entries": [
                        {"type": "minecraft:loot_table", "name": "example:other"}
                    ]
                }
            ]
        }
    )[0]
    nested_entry = nested["pools"][0]["entries"][0]
    assert nested_entry == {
        "type": "minecraft:loot_table",
        "value": "example:other",
    }, nested_entry
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:loot_table",
                            "name": "example:one",
                            "value": "example:two",
                        }
                    ]
                }
            ]
        },
        "conflicting name and value",
    )
    expect_error(
        {"pools": [{"entries": [{"type": "minecraft:loot_table"}]}]},
        "neither value nor legacy name",
    )

    # Entries nested inside set_contents must receive the same normalization.
    set_contents = normalize_loot_table(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "name": "example:chest",
                            "functions": [
                                {
                                    "function": "minecraft:set_contents",
                                    "component": "minecraft:container",
                                    "entries": [
                                        {
                                            "type": "minecraft:item",
                                            "name": "example:item",
                                            "functions": [
                                                {
                                                    "function": "minecraft:set_count",
                                                    "count": 2,
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                }
            ]
        }
    )[0]
    nested_modifier = set_contents["pools"][0]["entries"][0]["modifier"][0][
        "entries"
    ][0]["modifier"][0]
    assert nested_modifier == {
        "type": "minecraft:set_count",
        "count": 2,
    }, nested_modifier

    # Named modifier references to copied item_modifier files are inlined so
    # Horizon's block-drop evaluator applies them; unresolved refs are refused.
    modifier_files = {
        "data/example/item_modifiers/double_count.json": json.dumps(
            {"function": "minecraft:set_count", "count": 2}
        ).encode("utf-8"),
        "data/example/loot_table/blocks/reference.json": json.dumps(
            {
                "pools": [
                    {
                        "entries": [
                            {
                                "type": "minecraft:item",
                                "name": "example:block",
                                "modifier": "example:double_count",
                            }
                        ]
                    }
                ]
            }
        ).encode("utf-8"),
    }
    modifier_changes = normalize_copied_loot_tables(
        modifier_files, mod_id="example"
    )
    assert modifier_changes, modifier_changes
    assert "data/example/item_modifier/double_count.json" in modifier_files, (
        modifier_files
    )
    referenced = json.loads(
        modifier_files["data/example/loot_table/blocks/reference.json"].decode("utf-8")
    )
    assert referenced["pools"][0]["entries"][0]["modifier"] == {
        "type": "minecraft:set_count",
        "count": 2,
    }, referenced
    missing_modifier = {
        "data/example/loot_table/blocks/reference.json": json.dumps(
            {
                "pools": [
                    {
                        "entries": [
                            {
                                "type": "minecraft:item",
                                "name": "example:block",
                                "modifier": "example:missing",
                            }
                        ]
                    }
                ]
            }
        ).encode("utf-8")
    }
    try:
        normalize_copied_loot_tables(missing_modifier, mod_id="example")
    except LootTableError as exc:
        assert "example:missing" in str(exc), str(exc)
    else:
        raise AssertionError("unresolved named modifier unexpectedly accepted")
    expect_error(
        {
            "pools": [
                {
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "name": "example:block",
                            "modifier": 5,
                        }
                    ]
                }
            ]
        },
        "modifier must be",
    )

    # Plural and singular loot-table directory names collide rather than one
    # silently overwriting the other (analysis and generation share this rule).
    colliding = {
        "data/example/loot_table/blocks/same.json": b'{"pools":[]}',
        "data/example/loot_tables/blocks/same.json": b'{"pools":[]}',
    }
    try:
        normalize_copied_loot_tables(colliding, mod_id="example")
    except LootTableError as exc:
        assert "collides" in str(exc), str(exc)
    else:
        raise AssertionError("colliding loot table paths unexpectedly accepted")

    # A namespace itself named loot_tables must survive the directory rename.
    namespaced = {
        "data/loot_tables/loot_tables/blocks/only.json": b'{"pools":[]}'
    }
    normalize_copied_loot_tables(namespaced, mod_id="loot_tables")
    assert "data/loot_tables/loot_table/blocks/only.json" in namespaced, namespaced
    assert "data/loot_tables/loot_tables/blocks/only.json" not in namespaced
    assert "data/loot_table/loot_tables/blocks/only.json" not in namespaced

    print("Loot table compatibility test passed.")


if __name__ == "__main__":
    main()
