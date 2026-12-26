#!/usr/bin/env python3
"""Validate and normalize mod loot tables to forms Horizon evaluates.

Minecraft 26.3 uses ``type`` on condition and function objects and ``modifier``
for entry/pool function chains. Some mods still ship the older datapack spelling:
condition objects keyed by ``condition`` and entry/pool chains keyed by
``functions``. Horizon ignores those spellings silently (conditions fail and
functions are skipped), so blocks would lose or change their drops. Here the
legacy spellings are translated to equivalent Horizon-supported forms and any
condition, function or entry Horizon does not implement is rejected explicitly.
"""

from __future__ import annotations

import copy
import json
from typing import Any

SUPPORTED_CONDITIONS = frozenset(
    {
        "minecraft:all_of",
        "minecraft:any_of",
        "minecraft:block_state_property",
        "minecraft:damage_source_properties",
        "minecraft:enchantment_active_check",
        "minecraft:entity_properties",
        "minecraft:inverted",
        "minecraft:killed_by_player",
        "minecraft:location_check",
        "minecraft:match_block",
        "minecraft:match_tool",
        "minecraft:random_chance",
        "minecraft:random_chance_with_enchanted_bonus",
        "minecraft:survives_explosion",
        "minecraft:table_bonus",
    }
)

SUPPORTED_MODIFIERS = frozenset(
    {
        "minecraft:apply_bonus",
        "minecraft:copy_components",
        "minecraft:copy_custom_data",
        "minecraft:copy_name",
        "minecraft:copy_state",
        "minecraft:enchant_randomly",
        "minecraft:enchant_with_levels",
        "minecraft:enchanted_count_increase",
        "minecraft:explosion_decay",
        "minecraft:fill_player_head",
        "minecraft:limit_count",
        "minecraft:modify_contents",
        "minecraft:set_attributes",
        "minecraft:set_components",
        "minecraft:set_contents",
        "minecraft:set_count",
        "minecraft:set_damage",
        "minecraft:set_firework_explosion",
        "minecraft:set_fireworks",
        "minecraft:set_loot_table",
        "minecraft:set_name",
        "minecraft:set_potion",
        "minecraft:set_random_dyes",
        "minecraft:set_random_potion",
    }
)

SUPPORTED_ENTRY_TYPES = frozenset(
    {
        "minecraft:alternatives",
        "minecraft:dynamic",
        "minecraft:empty",
        "minecraft:group",
        "minecraft:item",
        "minecraft:loot_table",
        "minecraft:sequence",
        "minecraft:tag",
    }
)

# Named predicates Horizon resolves directly (or whose file is shipped in the
# resources). A condition string is a predicate id in 26.3, not an inline type.
SUPPORTED_NAMED_PREDICATES = frozenset(
    {
        "minecraft:block/fast_cooking",
        "minecraft:tool/can_shear",
        "minecraft:tool/can_silk_touch",
    }
)


class LootTableError(ValueError):
    """A loot table construct Horizon cannot evaluate without changing behavior."""


def _unsupported(kind: str, ident: str, path: str) -> LootTableError:
    return LootTableError(
        f"{path}: {kind} {ident!r} is not evaluated by Horizon; "
        "refusing to keep drops that would be lost or changed"
    )


def _normalize_match_tool(obj: dict[str, Any], path: str, changes: list[str]) -> None:
    predicate = obj.get("predicate")
    if predicate is None:
        return
    if not isinstance(predicate, dict):
        raise LootTableError(f"{path}: match_tool predicate must be an object")
    predicate = dict(predicate)

    # 1.20 ItemPredicate used `enchantments: [{enchantment: ...}]`; the 26.3
    # predicate shape is `predicates: {"minecraft:enchantments": [{enchantments: ...}]}`.
    if "enchantments" in predicate:
        old = predicate.pop("enchantments")
        if not isinstance(old, list):
            raise LootTableError(f"{path}: match_tool enchantments must be a list")
        converted: list[Any] = []
        for index, entry in enumerate(old):
            if not isinstance(entry, dict):
                raise LootTableError(
                    f"{path}: match_tool enchantments[{index}] must be an object"
                )
            item = dict(entry)
            if "enchantment" in item and "enchantments" not in item:
                item["enchantments"] = item.pop("enchantment")
                changes.append(
                    f"{path}: match_tool predicate enchantment -> enchantments"
                )
            converted.append(item)
        predicates = predicate.get("predicates")
        if predicates is None:
            predicates = {}
        elif not isinstance(predicates, dict):
            raise LootTableError(f"{path}: match_tool predicates must be an object")
        else:
            predicates = dict(predicates)
        if "minecraft:enchantments" in predicates:
            raise LootTableError(
                f"{path}: match_tool has both legacy enchantments and "
                "predicates.minecraft:enchantments"
            )
        predicates["minecraft:enchantments"] = converted
        predicate["predicates"] = predicates
        changes.append(
            f"{path}: match_tool legacy enchantments -> predicates.minecraft:enchantments"
        )

    if "items" in predicate and isinstance(predicate["items"], list):
        items = predicate["items"]
        if len(items) == 1 and isinstance(items[0], str):
            predicate["items"] = items[0]
            changes.append(f"{path}: match_tool single-item list -> item id")
        else:
            raise LootTableError(
                f"{path}: match_tool items list with multiple/zero entries is not "
                "evaluated by Horizon"
            )

    allowed = {"items", "predicates"}
    unsupported_fields = sorted(set(predicate) - allowed)
    if unsupported_fields:
        raise LootTableError(
            f"{path}: match_tool predicate field(s) {unsupported_fields} are not "
            "evaluated by Horizon"
        )
    predicates = predicate.get("predicates")
    if predicates is not None:
        if not isinstance(predicates, dict):
            raise LootTableError(f"{path}: match_tool predicates must be an object")
        unsupported_predicates = sorted(
            set(predicates) - {"minecraft:enchantments", "minecraft:custom_data"}
        )
        if unsupported_predicates:
            raise LootTableError(
                f"{path}: match_tool predicate(s) {unsupported_predicates} are not "
                "evaluated by Horizon"
            )
        enchantments = predicates.get("minecraft:enchantments", [])
        if not isinstance(enchantments, list):
            raise LootTableError(
                f"{path}: match_tool predicates.minecraft:enchantments must be a list"
            )
        normalized_enchantments = []
        for index, entry in enumerate(enchantments):
            if not isinstance(entry, dict):
                raise LootTableError(
                    f"{path}: match_tool predicates.minecraft:enchantments[{index}] "
                    "must be an object"
                )
            item = dict(entry)
            if "enchantment" in item and "enchantments" not in item:
                item["enchantments"] = item.pop("enchantment")
                changes.append(
                    f"{path}: match_tool predicate enchantment -> enchantments"
                )
            if "enchantments" not in item:
                raise LootTableError(
                    f"{path}: match_tool enchantment entry without 'enchantments'"
                )
            normalized_enchantments.append(item)
        if "minecraft:enchantments" in predicates:
            predicates["minecraft:enchantments"] = normalized_enchantments
    obj["predicate"] = predicate


def _normalize_condition(condition: Any, path: str, changes: list[str]) -> Any:
    if condition is None:
        return None
    if isinstance(condition, str):
        if condition in SUPPORTED_CONDITIONS:
            changes.append(f"{path}: condition string {condition!r} -> inline condition")
            return {"type": condition}
        if condition in SUPPORTED_NAMED_PREDICATES or not condition.startswith("minecraft:"):
            return condition
        raise _unsupported("condition/predicate", condition, path)
    if isinstance(condition, list):
        return [
            _normalize_condition(item, f"{path}[{index}]", changes)
            for index, item in enumerate(condition)
        ]
    if not isinstance(condition, dict):
        raise LootTableError(f"{path}: condition must be an object, string or list")

    obj = dict(condition)
    if "type" not in obj and "condition" in obj and isinstance(obj["condition"], str):
        legacy_id = obj.pop("condition")
        if not obj and legacy_id in SUPPORTED_NAMED_PREDICATES:
            changes.append(
                f"{path}: condition object {legacy_id!r} -> named predicate string"
            )
            return legacy_id
        if legacy_id not in SUPPORTED_CONDITIONS:
            raise _unsupported("condition", legacy_id, path)
        obj["type"] = legacy_id
        changes.append(f"{path}: condition {legacy_id!r} -> type")

    if "type" not in obj:
        raise LootTableError(
            f"{path}: condition has no 'type' (legacy 'condition' id is missing)"
        )
    condition_id = obj["type"]
    if not isinstance(condition_id, str):
        raise LootTableError(f"{path}: condition type must be a string")
    if condition_id in SUPPORTED_NAMED_PREDICATES:
        if set(obj) == {"type"}:
            changes.append(
                f"{path}: condition object {condition_id!r} -> named predicate string"
            )
            return condition_id
        raise LootTableError(
            f"{path}: named predicate {condition_id!r} cannot have condition payload"
        )
    if condition_id not in SUPPORTED_CONDITIONS:
        raise _unsupported("condition", condition_id, path)

    if condition_id == "minecraft:inverted":
        if "term" not in obj:
            raise LootTableError(f"{path}: inverted condition has no term")
        obj["term"] = _normalize_condition(obj["term"], f"{path}.term", changes)
    elif condition_id in ("minecraft:any_of", "minecraft:all_of"):
        terms = obj.get("terms")
        if not isinstance(terms, list):
            raise LootTableError(f"{path}: {condition_id} requires a terms list")
        obj["terms"] = [
            _normalize_condition(term, f"{path}.terms[{index}]", changes)
            for index, term in enumerate(terms)
        ]
    elif condition_id == "minecraft:match_tool":
        _normalize_match_tool(obj, path, changes)
    return obj


def _normalize_condition_holder(
    obj: dict[str, Any], path: str, changes: list[str]
) -> dict[str, Any]:
    if "condition" in obj:
        obj["condition"] = _normalize_condition(
            obj["condition"], f"{path}.condition", changes
        )
    if "conditions" in obj:
        conditions = obj["conditions"]
        if not isinstance(conditions, list):
            raise LootTableError(f"{path}: conditions must be a list")
        obj["conditions"] = [
            _normalize_condition(condition, f"{path}.conditions[{index}]", changes)
            for index, condition in enumerate(conditions)
        ]
    return obj


def _normalize_modifier(
    modifier: Any, path: str, changes: list[str]
) -> dict[str, Any]:
    if not isinstance(modifier, dict):
        raise LootTableError(f"{path}: function entry must be an object")
    obj = dict(modifier)
    if "type" not in obj and "function" in obj:
        legacy = obj.pop("function")
        if not isinstance(legacy, str):
            raise LootTableError(f"{path}: function id must be a string")
        obj["type"] = legacy
        changes.append(f"{path}: function {legacy!r} -> type")
    elif "type" in obj and "function" in obj and obj["type"] != obj["function"]:
        raise LootTableError(
            f"{path}: function and type disagree ({obj['function']!r} != {obj['type']!r})"
        )
    if "type" not in obj:
        raise LootTableError(f"{path}: function has no 'type'/'function' id")
    kind = obj["type"]
    if not isinstance(kind, str):
        raise LootTableError(f"{path}: function type must be a string")
    if kind not in SUPPORTED_MODIFIERS:
        raise _unsupported("function", kind, path)
    _normalize_condition_holder(obj, path, changes)
    if "modifier" in obj:
        obj["modifier"] = _normalize_modifier_chain(
            obj["modifier"], f"{path}.modifier", changes
        )
    return obj


def _normalize_modifier_chain(
    chain: Any, path: str, changes: list[str]
) -> Any:
    if isinstance(chain, list):
        return [
            _normalize_modifier(item, f"{path}[{index}]", changes)
            for index, item in enumerate(chain)
        ]
    if isinstance(chain, dict):
        return _normalize_modifier(chain, path, changes)
    raise LootTableError(f"{path}: modifier must be an object or list")


def _normalize_modifier_field(
    obj: dict[str, Any], path: str, changes: list[str]
) -> dict[str, Any]:
    if "functions" in obj:
        if "modifier" in obj and obj["modifier"] != obj["functions"]:
            raise LootTableError(
                f"{path}: both functions and modifier are present with different values"
            )
        obj["modifier"] = obj.pop("functions")
        changes.append(f"{path}: functions -> modifier")
    if "modifier" in obj and obj["modifier"] is not None:
        obj["modifier"] = _normalize_modifier_chain(
            obj["modifier"], f"{path}.modifier", changes
        )
    return obj


def _normalize_entry(entry: Any, path: str, changes: list[str]) -> Any:
    if not isinstance(entry, dict):
        raise LootTableError(f"{path}: loot entry must be an object")
    obj = dict(entry)
    _normalize_condition_holder(obj, path, changes)
    _normalize_modifier_field(obj, path, changes)
    entry_type = obj.get("type")
    if not isinstance(entry_type, str) or entry_type not in SUPPORTED_ENTRY_TYPES:
        raise _unsupported("entry type", str(entry_type), path)
    if entry_type in ("minecraft:alternatives", "minecraft:group", "minecraft:sequence"):
        children = obj.get("children")
        if not isinstance(children, list):
            raise LootTableError(f"{path}: {entry_type} requires a children list")
        obj["children"] = [
            _normalize_entry(child, f"{path}.children[{index}]", changes)
            for index, child in enumerate(children)
        ]
    if entry_type == "minecraft:loot_table" and isinstance(obj.get("value"), dict):
        inline, inline_changes = normalize_loot_table(
            obj["value"], label=f"{path}.value"
        )
        obj["value"] = inline
        changes.extend(inline_changes)
    return obj


def normalize_loot_table(
    document: Any, *, label: str = "loot table"
) -> tuple[dict[str, Any], list[str]]:
    """Return a Horizon-compatible copy of a loot table plus translation notes.

    Raises LootTableError if the table uses a condition, function or entry type
    Horizon does not implement, instead of letting Horizon silently alter drops.
    """
    if not isinstance(document, dict):
        raise LootTableError(f"{label}: loot table must be a JSON object")
    table = copy.deepcopy(document)
    changes: list[str] = []
    pools = table.get("pools", [])
    if not isinstance(pools, list):
        raise LootTableError(f"{label}: pools must be a list")
    _normalize_modifier_field(table, f"{label}.table", changes)
    normalized_pools: list[Any] = []
    for index, pool in enumerate(pools):
        if not isinstance(pool, dict):
            raise LootTableError(f"{label}: pools[{index}] must be an object")
        item = dict(pool)
        _normalize_condition_holder(item, f"{label}.pools[{index}]", changes)
        _normalize_modifier_field(item, f"{label}.pools[{index}]", changes)
        entries = item.get("entries")
        if entries is not None:
            if not isinstance(entries, list):
                raise LootTableError(f"{label}: pools[{index}].entries must be a list")
            item["entries"] = [
                _normalize_entry(entry, f"{label}.pools[{index}].entries[{entry_index}]", changes)
                for entry_index, entry in enumerate(entries)
            ]
        normalized_pools.append(item)
    if "pools" in table:
        table["pools"] = normalized_pools
    return table, changes


def normalize_copied_loot_tables(
    files: dict[str, bytes], *, mod_id: str
) -> list[str]:
    """Normalize every copied ``data/<ns>/loot_table(s)/**`` file in place.

    Legacy ``loot_tables/`` paths are moved to the 26.3 ``loot_table/`` path.
    Returns human-readable translation notes; raises LootTableError with a clear
    message on any unsupported construct or invalid JSON.
    """
    changes: list[str] = []
    for name in sorted(list(files)):
        parts = name.split("/")
        if (
            len(parts) < 4
            or parts[0] != "data"
            or parts[2] not in ("loot_table", "loot_tables")
            or not name.endswith(".json")
        ):
            continue
        target = name
        if parts[2] == "loot_tables":
            target = name.replace("/loot_tables/", "/loot_table/", 1)
            if target in files:
                raise LootTableError(
                    f"{name}: cannot translate legacy loot_tables path to {target}: "
                    "both files exist"
                )
            files[target] = files.pop(name)
            changes.append(f"{name}: legacy loot_tables path -> {target}")
        raw = files[target]
        try:
            text = raw.decode("utf-8")
            parsed = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LootTableError(f"{target}: invalid JSON: {exc}") from exc
        normalized, notes = normalize_loot_table(parsed, label=target)
        changes.extend(notes)
        if normalized != parsed or notes:
            files[target] = (
                json.dumps(normalized, ensure_ascii=False, indent=2) + "\n"
            ).encode("utf-8")
    return changes
