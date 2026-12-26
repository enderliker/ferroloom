#!/usr/bin/env python3
"""Static pre-install analyzer for FerroLoom 0.1 scope.

Reads a Fabric mod jar (metadata, resources and Java class files) without loading
or executing any mod code. It reports one of three verdicts:

  compatible    - every inspected feature is inside the 0.1 subset and nothing
                  unverified was found (still a static verdict, not a runtime test);
  parcial       - supported content may work, but there are unsupported/unverified
                  parts or behavior that cannot be confirmed statically;
  no compatible - a definite blocker was found (Mixin, unsupported registry,
                  custom block class, invalid metadata, dropped-only resources...).

Exit status: 0 compatible, 1 parcial, 2 no compatible, 3 unreadable input.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from fabric_json import loads_fabric_json
from loot_tables import LootTableError, loot_table_target_path, normalize_copied_loot_tables

HORIZON_ID = re.compile(r"^[a-z0-9_]{1,64}$")
TARGET_VERSIONS = {
    "minecraft": "26.4.1",
    "fabricloader": "0.20.1",
    "java": "25.0.5",
    "fabric-api": "0.170.1",
    "fabric-resource-loader-v0": "3.3.37",
    "fabric-resource-loader-v1": "3.1.9",
}
RESOURCE_LOADER_IDS = {"fabric-resource-loader-v0", "fabric-resource-loader-v1"}

ALLOWED_ITEM_PROPERTY_METHODS = {
    "<init>",
    "setId",
    "stacksTo",
    "rarity",
    "useBlockDescriptionPrefix",
    "useItemDescriptionPrefix",
}
ALLOWED_BLOCK_PROPERTY_METHODS = {
    "<init>",
    "of",
    "ofFullCopy",
    "ofLegacyCopy",
    "setId",
    "strength",
    "destroyTime",
    "explosionResistance",
    "requiresCorrectToolForDrops",
    "mapColor",
    "sound",
    "friction",
    "lightLevel",
    "noOcclusion",
    "noCollission",
    "replaceable",
    "pushReaction",
    "ignitedByLava",
    "randomTicks",
    "instabreak",
    "dropsLike",
}
ALLOWED_COMMAND_SOURCE_METHODS = {
    "sendSuccess",
    "sendFailure",
    "getSource",
    "getTextName",
    "getPlayerOrException",
    "withCallback",
    "withSuppressedOutput",
    "withMaximumPermission",
    "getRecipeNames",
}
ALLOWED_PLAYER_METHODS = {
    "getUUID",
    "getGameProfile",
    "getName",
    "getPlainTextName",
    "getScoreboardName",
    "permissions",
    "getStats",
    "sendSystemMessage",
}
ALLOWED_STATS_FIELDS = {"CUSTOM", "PLAY_TIME"}
ALLOWED_STATS_COUNTER_METHODS = {"getValue"}
ALLOWED_STAT_TYPE_METHODS = {"get"}
ALLOWED_STAT_METHODS = {"getType", "getValue", "format", "equals", "hashCode", "toString"}


class AnalysisError(Exception):
    pass


@dataclass
class ClassInfo:
    name: str
    super_name: str | None
    interfaces: list[str]
    methods: list[tuple[str, str, int]] = field(default_factory=list)
    class_refs: set[str] = field(default_factory=set)
    field_refs: set[tuple[str, str, str]] = field(default_factory=set)
    method_refs: set[tuple[str, str, str]] = field(default_factory=set)
    strings: set[str] = field(default_factory=set)
    utf8s: list[str] = field(default_factory=list)


@dataclass
class Analysis:
    path: Path
    verdict: str = "parcial"
    mod_id: str | None = None
    version: str | None = None
    name: str | None = None
    blockers: list[str] = field(default_factory=list)
    partial: list[str] = field(default_factory=list)
    supported: list[str] = field(default_factory=list)
    resources: dict[str, object] = field(default_factory=dict)

    def block(self, message: str) -> None:
        if message not in self.blockers:
            self.blockers.append(message)

    def caveat(self, message: str) -> None:
        if message not in self.partial:
            self.partial.append(message)

    def support(self, message: str) -> None:
        if message not in self.supported:
            self.supported.append(message)


def _need(data: bytes, pos: int, size: int) -> None:
    if pos < 0 or pos + size > len(data):
        raise AnalysisError("class file truncated")


def _u1(data: bytes, pos: int) -> tuple[int, int]:
    _need(data, pos, 1)
    return data[pos], pos + 1


def _u2(data: bytes, pos: int) -> tuple[int, int]:
    _need(data, pos, 2)
    return struct.unpack_from(">H", data, pos)[0], pos + 2


def _u4(data: bytes, pos: int) -> tuple[int, int]:
    _need(data, pos, 4)
    return struct.unpack_from(">I", data, pos)[0], pos + 4


def _decode_modified_utf8(raw: bytes) -> str:
    # Class files use modified UTF-8; POSIX paths/identifiers used here are plain UTF-8.
    return raw.decode("utf-8", errors="replace")


def _normalize_class_name(name: str | None) -> str | None:
    if not name:
        return None
    if name.startswith("["):
        while name.startswith("["):
            name = name[1:]
        if name.startswith("L") and name.endswith(";"):
            name = name[1:-1]
        return name
    return name


def parse_class(data: bytes) -> ClassInfo:
    if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
        raise AnalysisError("invalid Java class file (bad magic)")
    pos = 4
    _, pos = _u2(data, pos)  # minor
    _, pos = _u2(data, pos)  # major
    cp_count, pos = _u2(data, pos)
    cp: list[object] = [None] * cp_count
    index = 1
    while index < cp_count:
        tag, pos = _u1(data, pos)
        if tag == 1:  # Utf8
            length, pos = _u2(data, pos)
            _need(data, pos, length)
            cp[index] = _decode_modified_utf8(data[pos : pos + length])
            pos += length
        elif tag in (3, 4):  # Integer, Float
            pos += 4
        elif tag in (5, 6):  # Long, Double (two slots)
            pos += 8
            index += 1
        elif tag in (7, 8, 16, 19, 20):  # Class, String, MethodType, Module, Package
            value, pos = _u2(data, pos)
            cp[index] = (tag, value)
        elif tag in (9, 10, 11, 12):  # refs and NameAndType
            a, pos = _u2(data, pos)
            b, pos = _u2(data, pos)
            cp[index] = (tag, a, b)
        elif tag in (15, 17, 18):  # MethodHandle, Dynamic, InvokeDynamic
            a, pos = _u1(data, pos) if tag == 15 else _u2(data, pos)
            b, pos = _u2(data, pos)
            cp[index] = (tag, a, b)
        else:
            raise AnalysisError(f"unsupported constant pool tag {tag}")
        index += 1

    def utf(idx: int) -> str | None:
        if 0 < idx < cp_count and isinstance(cp[idx], str):
            return cp[idx]  # type: ignore[return-value]
        return None

    def class_name(idx: int) -> str | None:
        if 0 < idx < cp_count and isinstance(cp[idx], tuple) and cp[idx][0] == 7:
            return utf(cp[idx][1])
        return None

    def name_and_type(idx: int) -> tuple[str | None, str | None]:
        if 0 < idx < cp_count and isinstance(cp[idx], tuple) and cp[idx][0] == 12:
            return utf(cp[idx][1]), utf(cp[idx][2])
        return None, None

    # We already have pos at byte after constant pool.
    _access_flags, pos = _u2(data, pos)
    this_idx, pos = _u2(data, pos)
    super_idx, pos = _u2(data, pos)
    interfaces_count, pos = _u2(data, pos)
    interfaces: list[str] = []
    for _ in range(interfaces_count):
        iface_idx, pos = _u2(data, pos)
        iface = class_name(iface_idx)
        if iface:
            interfaces.append(iface)

    def skip_attributes(pos: int) -> int:
        attributes_count, pos = _u2(data, pos)
        for _ in range(attributes_count):
            _, pos = _u2(data, pos)
            length, pos = _u4(data, pos)
            _need(data, pos, length)
            pos += length
        return pos

    # Fields precede methods in a class file. Their declarations are not needed
    # by the analyzer; skip them to reach the method table.
    fields_count, pos = _u2(data, pos)
    for _ in range(fields_count):
        _, pos = _u2(data, pos)
        _, pos = _u2(data, pos)
        _, pos = _u2(data, pos)
        pos = skip_attributes(pos)
    methods_count, pos = _u2(data, pos)
    methods: list[tuple[str, str, int]] = []
    for _ in range(methods_count):
        access_flags, pos = _u2(data, pos)
        method_name_idx, pos = _u2(data, pos)
        method_desc_idx, pos = _u2(data, pos)
        methods.append(
            (utf(method_name_idx) or "", utf(method_desc_idx) or "", access_flags)
        )
        pos = skip_attributes(pos)

    info = ClassInfo(
        name=class_name(this_idx) or "?",
        super_name=_normalize_class_name(class_name(super_idx)),
        interfaces=[_normalize_class_name(iface) or iface for iface in interfaces],
        methods=methods,
    )
    class_refs: set[str] = set()
    field_refs: set[tuple[str, str, str]] = set()
    method_refs: set[tuple[str, str, str]] = set()
    strings: set[str] = set()
    utf8s: list[str] = []
    for entry in cp:
        if isinstance(entry, str):
            utf8s.append(entry)
        elif isinstance(entry, tuple):
            tag = entry[0]
            if tag == 7:
                name = _normalize_class_name(utf(entry[1]))
                if name:
                    class_refs.add(name)
            elif tag == 8:
                value = utf(entry[1])
                if value is not None:
                    strings.add(value)
            elif tag in (9, 10, 11):
                owner = _normalize_class_name(class_name(entry[1]))
                member, descriptor = name_and_type(entry[2])
                if owner and member:
                    target = field_refs if tag == 9 else method_refs
                    target.add((owner, member, descriptor or ""))
                    for ref in re.findall(r"L([A-Za-z0-9_/$]+);", descriptor or ""):
                        class_refs.add(ref)
            elif tag == 12:
                for value in (utf(entry[1]), utf(entry[2])):
                    if value:
                        for ref in re.findall(r"L([A-Za-z0-9_/$]+);", value):
                            class_refs.add(ref)
    # Also collect descriptor types referenced by this class' fields/methods.
    # Attribute bodies are not needed for that; scan every Utf8 descriptor-looking string.
    for value in utf8s:
        if value.startswith("(") or value.startswith("L") and value.endswith(";"):
            for ref in re.findall(r"L([A-Za-z0-9_/$]+);", value):
                class_refs.add(ref)
    info.class_refs = class_refs
    info.field_refs = field_refs
    info.method_refs = method_refs
    info.strings = strings
    info.utf8s = utf8s
    return info


def _parse_version(value: str) -> tuple[int, ...]:
    value = value.strip().split("+", 1)[0]
    # Fabric allows a trailing '-' wildcard-ish marker (e.g. 26.4-).
    value = value.rstrip("-")
    core = value.split("-", 1)[0]
    nums = [int(part) for part in re.findall(r"\d+", core)]
    return tuple(nums) if nums else (0,)


def _cmp_versions(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    length = max(len(a), len(b))
    pa = a + (0,) * (length - len(a))
    pb = b + (0,) * (length - len(b))
    return (pa > pb) - (pa < pb)


def _match_wildcard(pattern: str, target: tuple[int, ...]) -> bool | None:
    lower = pattern.lower().strip()
    if lower in ("", "*"):
        return True
    parts = re.split(r"[.\-]", lower)
    if not any(part in ("x", "*") for part in parts):
        return None
    prefix: list[int] = []
    for part in parts:
        if part in ("x", "*"):
            break
        if not part.isdigit():
            return None
        prefix.append(int(part))
    target_padded = target + (0,) * max(0, len(prefix) - len(target))
    return tuple(target_padded[: len(prefix)]) == tuple(prefix)


def _satisfies_predicate(predicate: str, target: tuple[int, ...]) -> bool | None:
    p = predicate.strip()
    if not p:
        return True
    wildcard = _match_wildcard(p, target)
    if wildcard is not None:
        return wildcard
    op = "="
    for candidate in (">=", "<=", "~", "^", ">", "<", "="):
        if p.startswith(candidate):
            op = candidate
            p = p[len(candidate) :].strip()
            break
    if not p or not re.search(r"\d", p):
        return None
    base = _parse_version(p)
    cmp = _cmp_versions(target, base)
    if op == "=":
        return cmp == 0
    if op == ">":
        return cmp > 0
    if op == ">=":
        return cmp >= 0
    if op == "<":
        return cmp < 0
    if op == "<=":
        return cmp <= 0
    if op == "~":
        upper = list(base)
        if len(upper) <= 1:
            upper = [base[0] + 1] if base else [1]
        else:
            while len(upper) < 2:
                upper.append(0)
            upper = [base[0], base[1] + 1]
        return cmp >= 0 and _cmp_versions(target, tuple(upper)) < 0
    if op == "^":
        upper = [base[0] + 1] if base else [1]
        return cmp >= 0 and _cmp_versions(target, tuple(upper)) < 0
    return None


def version_matches(constraint: object, target_text: str) -> bool | None:
    target = _parse_version(target_text)
    if isinstance(constraint, list):
        results = [version_matches(item, target_text) for item in constraint]
        if any(result is True for result in results):
            return True
        if all(result is False for result in results):
            return False
        return None
    if not isinstance(constraint, str):
        return None
    text = constraint.strip()
    if not text:
        return True
    for alternative in re.split(r"\s*\|\|\s*", text):
        parts = alternative.split()
        if not parts:
            continue
        all_true = True
        unknown = False
        for part in parts:
            result = _satisfies_predicate(part, target)
            if result is False:
                all_true = False
                break
            if result is None:
                unknown = True
        if all_true and not unknown:
            return True
        if unknown:
            return None
    return False


def _entrypoint_values(value: object) -> list[tuple[str, str | None]]:
    """Return (class name, language adapter) pairs for a Fabric entrypoint value."""
    result: list[tuple[str, str | None]] = []
    if isinstance(value, str):
        result.append((value, None))
    elif isinstance(value, list):
        for item in value:
            result.extend(_entrypoint_values(item))
    elif isinstance(value, dict):
        if isinstance(value.get("value"), str):
            adapter = value.get("adapter")
            result.append((value["value"], adapter if isinstance(adapter, str) else None))
    return result


VARIANT_BLOCK_TEMPLATES = {
    "net/minecraft/world/level/block/DoorBlock",
    "net/minecraft/world/level/block/FenceBlock",
    "net/minecraft/world/level/block/FenceGateBlock",
    "net/minecraft/world/level/block/StairBlock",
    "net/minecraft/world/level/block/SlabBlock",
    "net/minecraft/world/level/block/WallBlock",
}

VARIANT_BLOCK_TEMPLATE_NAMES = {
    "net/minecraft/world/level/block/DoorBlock": "puerta",
    "net/minecraft/world/level/block/FenceBlock": "valla",
    "net/minecraft/world/level/block/FenceGateBlock": "puerta de valla",
    "net/minecraft/world/level/block/StairBlock": "escalera",
    "net/minecraft/world/level/block/SlabBlock": "losa",
    "net/minecraft/world/level/block/WallBlock": "muro",
}

# Chosen vanilla templates in the pinned 26.4.1 data (block-properties.nbt):
# all walls, fence gates and minecraft:oak_fence have forceSolidOn; doors,
# stairs, slabs and minecraft:stone do not. Keep this in sync with the adapter's
# blockTemplate() mapping and forceSolidOn check.
FORCE_SOLID_ON_TEMPLATE_CLASSES = {
    "net/minecraft/world/level/block/FenceBlock",
    "net/minecraft/world/level/block/FenceGateBlock",
    "net/minecraft/world/level/block/WallBlock",
}
ALL_BLOCK_TEMPLATE_CLASSES = VARIANT_BLOCK_TEMPLATES | {
    "net/minecraft/world/level/block/Block",
}

BLOCK_API_CLASSES = {
    "net/minecraft/world/level/block/Block",
    "net/minecraft/world/level/block/BlockBehaviour",
    "net/minecraft/world/level/block/BlockBehaviour$Properties",
    "net/minecraft/world/level/block/Blocks",
    "net/minecraft/world/level/block/CrossCollisionBlock",
    "net/minecraft/world/level/block/HorizontalDirectionalBlock",
    "net/minecraft/world/level/block/Mirror",
    "net/minecraft/world/level/block/RenderShape",
    "net/minecraft/world/level/block/Rotation",
    "net/minecraft/world/level/block/sounds/BlockSoundSet",
    "net/minecraft/world/level/block/sounds/BlockSoundSets",
}


def _declared_non_init_methods(info: ClassInfo) -> list[str]:
    return [
        f"{name}{descriptor}"
        for name, descriptor, _access in info.methods
        if name not in {"<init>", "<clinit>"}
    ]


def _item_override_allowed(name: str, descriptor: str) -> bool:
    return (
        name == "use"
        and descriptor.startswith(
            "(Lnet/minecraft/world/level/Level;"
            "Lnet/minecraft/world/entity/player/Player;"
            "Lnet/minecraft/world/InteractionHand;)"
        )
    )


def _item_helper_method(access: int) -> bool:
    # Private/static/compiler-generated helpers and lambda bodies do not
    # override a Minecraft Item hook; only real hook overrides are rejected.
    return bool(access & 0x0002 or access & 0x0008 or access & 0x1000 or access & 0x0040)


def _classify_block_ref(name: str) -> tuple[str, str] | None:
    prefix = "net/minecraft/world/level/block/"
    if not name.startswith(prefix):
        return None
    rest = name[len(prefix) :]
    if rest in {
        "Block",
        "BlockBehaviour",
        "BlockBehaviour$Properties",
    }:
        return None
    if rest == "EntityBlock" or rest.startswith("entity/"):
        return ("blocker", f"block entities no representables ({name})")
    if rest == "Blocks":
        return None
    if rest.startswith("state/"):
        # Vanilla state, property and BlockSetType/WoodType classes are API used
        # by the supported vanilla block templates. Custom block classes are
        # checked separately against the allowed exact templates.
        return None
    if name in VARIANT_BLOCK_TEMPLATES or name in BLOCK_API_CLASSES:
        return None
    return ("blocker", f"clase de bloque no simple ({name}); solo se soportan las plantillas vanilla de variantes")


def _classify_registry_key(name: str) -> tuple[str, str] | None:
    if name in {"ITEM", "BLOCK", "CREATIVE_MODE_TAB"}:
        return None
    if name in {"PLACED_FEATURE", "CONFIGURED_FEATURE", "BIOME", "BIOME_MODIFIER_LIST"}:
        return ("partial", f"datos de generación de mundo ({name}) no verificables en 0.1")
    return ("blocker", f"usa el registro no representable Registries.{name} (solo ITEM/BLOCK)")


def classify_external_class(name: str) -> tuple[str, str] | None:
    """Return (severity, reason) for a referenced class; (None) means allowed."""
    if not name or name.startswith("["):
        return None
    if name.startswith("net/minecraft/"):
        if name.startswith("net/minecraft/class_"):
            return (
                "partial",
                "contiene clases con nombres obfuscados/versiones antiguas; no verificable estáticamente",
            )
        if name.startswith("net/minecraft/world/level/block/"):
            block = _classify_block_ref(name)
            if block is not None:
                return block
            return None
        if name.startswith("net/minecraft/world/item/alchemy/") or name.startswith("net/minecraft/world/effect/"):
            return ("blocker", f"pociones/efectos no representables ({name})")
        if name.startswith("net/minecraft/world/inventory/"):
            return ("blocker", f"menús/inventarios no representables ({name})")
        if name.startswith("net/minecraft/world/level/block/entity/"):
            return ("blocker", f"block entities no representables ({name})")
        if name.startswith("net/minecraft/world/level/material/"):
            if name in {
                "net/minecraft/world/level/material/MapColor",
                "net/minecraft/world/level/material/PushReaction",
            }:
                return None
            return ("blocker", f"fluidos/materiales no representables ({name})")
        if name.startswith("net/minecraft/world/entity/"):
            if name in {
                "net/minecraft/world/entity/Entity",
                "net/minecraft/world/entity/LivingEntity",
                "net/minecraft/world/entity/InsideBlockEffectApplier",
                "net/minecraft/world/entity/player/Player",
                "net/minecraft/world/entity/player/Inventory",
                "net/minecraft/world/entity/player/Abilities",
            }:
                return None
            return ("blocker", f"entidades no representables ({name})")
        if name.startswith("net/minecraft/world/item/recipe/") or name.startswith(
            "net/minecraft/world/item/crafting/"
        ):
            if name in {
                "net/minecraft/world/item/crafting/RecipeType",
                "net/minecraft/world/item/crafting/Ingredient",
                "net/minecraft/world/item/recipe/RecipeType",
            }:
                return None
            return ("blocker", f"recetas/tipos de receta con lógica Java no representables ({name})")
        if name.startswith("net/minecraft/world/item/component/"):
            return ("partial", f"componentes de ítem no conservados ({name})")
        if name.startswith("net/minecraft/world/food/"):
            return ("partial", "propiedades de comida/componentes de ítem no conservadas por el generador")
        if name.startswith("net/minecraft/world/item/"):
            rest = name[len("net/minecraft/world/item/") :]
            allowed = {
                "Item",
                "Item$Properties",
                "BlockItem",
                "ItemStack",
                "CreativeModeTab",
                "CreativeModeTab$Builder",
                "CreativeModeTab$DisplayItemsGenerator",
                "CreativeModeTab$ItemDisplayBuilder",
                "CreativeModeTab$ItemDisplayParameters",
                "CreativeModeTab$Output",
                "CreativeModeTab$Row",
                "CreativeModeTab$TabVisibility",
                "CreativeModeTab$Type",
                "Rarity",
                "Items",
                "ItemCooldowns",
            }
            if rest in allowed:
                return None
            if rest == "CreativeModeTabs":
                return None
            if rest.endswith("Item"):
                return ("partial", f"clase/plantilla de ítem no simple ({name})")
            return ("partial", f"API de ítems no verificada ({name})")
        if name.startswith("net/minecraft/world/level/levelgen/") or name.startswith(
            "net/minecraft/world/level/dimension/"
        ):
            return ("partial", f"generación de mundo/dimensiones no verificable en 0.1 ({name})")
        if name.startswith("net/minecraft/world/level/state/") or name.startswith(
            "net/minecraft/world/level/block/state/"
        ):
            if name in {
                "net/minecraft/world/level/block/state/BlockState",
                "net/minecraft/world/level/block/state/BlockBehaviour",
                "net/minecraft/world/level/block/state/BlockBehaviour$Properties",
            }:
                return None
            return ("partial", f"API de estado de bloque no verificada ({name})")
        allowed_world = {
            "net/minecraft/world/InteractionHand",
            "net/minecraft/world/InteractionResult",
            "net/minecraft/world/level/ItemLike",
            "net/minecraft/world/level/Level",
        }
        if name in allowed_world or name.startswith("net/minecraft/world/InteractionResult$"):
            return None
        if name == "net/minecraft/ChatFormatting":
            return None
        if name.startswith("net/minecraft/network/chat/"):
            return None
        if name.startswith("net/minecraft/network/"):
            return ("partial", f"networking no soportado ({name})")
        if name.startswith("net/minecraft/commands/"):
            allowed_commands = {
                "net/minecraft/commands/Commands",
                "net/minecraft/commands/Commands$CommandSelection",
                "net/minecraft/commands/CommandSourceStack",
                "net/minecraft/commands/CommandSource",
                "net/minecraft/commands/CommandBuildContext",
            }
            if name in allowed_commands:
                return None
            return ("partial", f"tipo/argumento de comando no verificado ({name})")
        if name.startswith("net/minecraft/server/"):
            if name in {"net/minecraft/server/level/ServerPlayer"}:
                return None
            return ("partial", "usa clases de servidor/contexto de jugador no disponibles en el puente")
        if name.startswith("net/minecraft/stats/"):
            allowed_stats = {
                "net/minecraft/stats/ServerStatsCounter",
                "net/minecraft/stats/Stats",
                "net/minecraft/stats/Stat",
                "net/minecraft/stats/StatType",
            }
            if name in allowed_stats:
                return None
            return ("partial", "usa API de estadísticas no verificada " + name)
        if name.startswith("net/minecraft/client/"):
            return ("partial", f"clases de cliente no ejecutadas por el puente ({name})")
        allowed_core = {
            "net/minecraft/core/Registry",
            "net/minecraft/core/DefaultedRegistry",
            "net/minecraft/core/MappedRegistry",
            "net/minecraft/core/Holder",
            "net/minecraft/core/Holder$Reference",
            "net/minecraft/core/HolderLookup",
            "net/minecraft/core/HolderLookup$Provider",
            "net/minecraft/core/HolderSet",
            "net/minecraft/core/HolderOwner",
            "net/minecraft/core/BlockPos",
            "net/minecraft/core/Direction",
            "net/minecraft/core/registries/BuiltInRegistries",
            "net/minecraft/core/registries/Registries",
            "net/minecraft/resources/Identifier",
            "net/minecraft/resources/ResourceKey",
            "net/minecraft/references/BlockItemId",
        }
        if name in allowed_core or name.startswith("net/minecraft/tags/"):
            return None
        if name == "net/minecraft/util/Prediction":
            return None
        if name.startswith("net/minecraft/world/flag/"):
            return ("partial", f"feature flags/API no verificada ({name})")
        return ("partial", f"API de Minecraft no verificada ({name})")
    if name.startswith("net/fabricmc/"):
        if name.startswith("net/fabricmc/api/"):
            return None
        if name.startswith("net/fabricmc/loader/api/"):
            return None
        if name.startswith("net/fabricmc/fabric/api/event/"):
            return None
        if name.startswith("net/fabricmc/fabric/api/command/v2/"):
            return None
        if name.startswith("net/fabricmc/fabric/api/creativetab/v1/"):
            return None
        if name.startswith("net/fabricmc/fabric/api/resource/"):
            if name in {
                "net/fabricmc/fabric/api/resource/ResourceReloadListenerKeys",
                "net/fabricmc/fabric/api/resource/ResourcePackActivationType",
            }:
                return None
            return (
                "partial",
                "API de resource reload/builtin pack con lógica Java no ejecutada por Horizon "
                f"({name}); los assets/data del jar sí se copian",
            )
        if name.startswith("net/fabricmc/fabric/api/biome/v1/"):
            return ("partial", "generación de mundo/biomas mediante Fabric API no verificable en 0.1")
        if name.startswith("net/fabricmc/fabric/api/itemgroup/v1/"):
            return ("partial", f"API antigua de grupos de ítems no verificada ({name})")
        if name.startswith("net/fabricmc/fabric/api/"):
            return ("partial", f"API de Fabric no verificada ({name})")
        return None
    if name.startswith("dev/ferroloom/api/"):
        return None
    if name.startswith("java/"):
        if name.startswith("java/lang/reflect/"):
            return ("partial", "usa reflexión; no se puede verificar estáticamente qué registra")
        if name.startswith("java/net/"):
            if name == "java/net/URI":
                return None
            return ("partial", "usa red; no verificable estáticamente")
        return None
    if name.startswith("javax/") or name.startswith("org/jetbrains/annotations/"):
        return None
    if name.startswith("org/slf4j/"):
        return None
    if name.startswith("com/mojang/brigadier/"):
        return None
    if name.startswith("com/mojang/serialization/"):
        return ("partial", "usa serialización Mojang no verificada")
    if name.startswith("com/google/"):
        return ("partial", f"dependencia externa/embebida no verificada ({name})")
    if name.startswith("org/apache/") or name.startswith("it/unimi/"):
        return ("partial", f"dependencia externa/embebida no verificada ({name})")
    if name.startswith("org/spongepowered/asm/mixin"):
        return ("blocker", "referencia Mixin (no se aplica Mixin en el puente)")
    return ("partial", f"clase/dependencia no verificada ({name})")


def _json_loads(data: bytes, entry_name: str) -> object:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AnalysisError(f"JSON inválido en {entry_name}: {exc}") from exc


def _read_text_entry(jar: zipfile.ZipFile, name: str) -> str:
    try:
        return jar.read(name).decode("utf-8")
    except (KeyError, UnicodeDecodeError) as exc:
        raise AnalysisError(f"no se pudo leer {name}: {exc}") from exc


def _check_access_file(
    jar: zipfile.ZipFile, archive_path: str, analysis: Analysis, label: str
) -> None:
    try:
        text = _read_text_entry(jar, archive_path)
    except AnalysisError:
        analysis.block(f"{label} {archive_path} declarado pero no existe en el jar")
        return
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not lines or not lines[0].lower().startswith(("accesswidener", "classtweaker")):
        analysis.block(f"{label} {archive_path} no tiene cabecera accessWidener válida")
        return
    access_entries = 0
    unsupported: list[str] = []
    for line in lines[1:]:
        tokens = line.split()
        directive = tokens[0].lower()
        if directive in {
            "accessible",
            "extendable",
            "transitive-accessible",
            "transitive-extendable",
        }:
            access_entries += 1
        elif directive in {"inject-interface", "extend-enum", "mixin", "transitive-mixin"}:
            unsupported.append(directive)
        else:
            unsupported.append(directive)
    if unsupported:
        unique = ", ".join(sorted(set(unsupported)))
        analysis.block(
            f"{label} {archive_path} usa directivas no aplicadas por el puente "
            f"(solo se aplican entradas de acceso): {unique}"
        )
    elif access_entries:
        analysis.support(f"{label} {archive_path} solo contiene entradas de acceso ({access_entries})")


def analyze_jar(path: Path) -> Analysis:
    analysis = Analysis(path=path)
    try:
        jar = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise AnalysisError(f"no se puede abrir el jar: {exc}") from exc

    with jar:
        names = [name for name in jar.namelist() if not name.endswith("/")]
        name_set = set(names)
        if "fabric.mod.json" not in name_set:
            analysis.block("no contiene fabric.mod.json; no es un mod Fabric")
            analysis.verdict = "no compatible"
            return analysis
        try:
            metadata_raw = jar.read("fabric.mod.json")
            metadata = loads_fabric_json(metadata_raw)
        except (UnicodeDecodeError, ValueError) as exc:
            analysis.block(f"fabric.mod.json inválido: {exc}")
            analysis.verdict = "no compatible"
            return analysis
        if not isinstance(metadata, dict):
            analysis.block("fabric.mod.json no es un objeto JSON")
            analysis.verdict = "no compatible"
            return analysis

        mod_id = metadata.get("id")
        version = metadata.get("version")
        analysis.mod_id = mod_id if isinstance(mod_id, str) else None
        analysis.version = str(version) if version is not None else None
        analysis.name = metadata.get("name") if isinstance(metadata.get("name"), str) else None
        if not isinstance(mod_id, str) or not mod_id:
            analysis.block("fabric.mod.json no tiene id válido")
        else:
            if not HORIZON_ID.match(mod_id):
                analysis.block(
                    f"id de mod {mod_id!r} no es un id Horizon válido ([a-z0-9_]{{1,64}})"
                )
            analysis.support(f"metadatos Fabric válidos (id={mod_id}, versión={version})")

        # --- metadata: environment / entrypoints ---
        environment = metadata.get("environment", "*")
        if environment == "server":
            analysis.block("environment='server'; FerroLoom 0.1 es cliente y no ejecuta mods de servidor")
        elif environment not in ("*", "client"):
            analysis.caveat(f"environment desconocido: {environment!r}")

        entrypoints = metadata.get("entrypoints")
        if not isinstance(entrypoints, dict):
            entrypoints = {}
        main_entries = _entrypoint_values(entrypoints.get("main"))
        client_entries = _entrypoint_values(entrypoints.get("client"))
        server_entries = _entrypoint_values(entrypoints.get("server"))
        pre_launch = _entrypoint_values(entrypoints.get("preLaunch"))
        classes: dict[str, ClassInfo] = {}
        for entry in names:
            if not entry.endswith(".class"):
                continue
            try:
                info = parse_class(jar.read(entry))
            except AnalysisError as exc:
                analysis.block(f"clase inválida {entry}: {exc}")
                continue
            classes[info.name] = info
        language_adapters = metadata.get("languageAdapters")
        if language_adapters:
            analysis.block("declara languageAdapters personalizados; no soportados por el puente")
        if pre_launch:
            analysis.block("declara entrypoint preLaunch; no ejecutado por el puente")
        if not main_entries and classes:
            if client_entries or server_entries:
                analysis.block("no tiene entrypoint main ejecutable (solo client/server); el puente solo ejecuta main")
            else:
                analysis.block("contiene clases pero no declara entrypoint main")
        elif not main_entries and not classes:
            analysis.support("mod solo de datos/recursos (sin clases ni entrypoint main)")
        if main_entries and (client_entries or server_entries):
            analysis.caveat(
                "declara entrypoints client/server que FerroLoom no ejecuta; "
                "solo se ejecuta main"
            )
        for entry_name, adapter in main_entries:
            if adapter not in (None, "java"):
                analysis.block(f"entrypoint main {entry_name} usa adapter {adapter!r} no soportado")
            internal = entry_name.replace(".", "/")
            if internal not in classes:
                analysis.block(f"entrypoint main {entry_name} no existe en el jar")
                continue
            info = classes[internal]
            if not any(
                iface == "net/fabricmc/api/ModInitializer" for iface in info.interfaces
            ):
                analysis.block(f"entrypoint main {entry_name} no implementa net.fabricmc.api.ModInitializer")
            else:
                analysis.support(f"entrypoint main {entry_name} implementa ModInitializer")

        # --- metadata: dependencies ---
        depends = metadata.get("depends")
        if isinstance(depends, dict):
            for dep_id, constraint in depends.items():
                if dep_id in TARGET_VERSIONS:
                    result = version_matches(constraint, TARGET_VERSIONS[dep_id])
                    if result is False:
                        analysis.block(
                            f"depende de {dep_id} {constraint!r}, incompatible con "
                            f"{TARGET_VERSIONS[dep_id]}"
                        )
                    elif result is None:
                        analysis.caveat(
                            f"no se pudo evaluar la restricción de {dep_id} {constraint!r}"
                        )
                    elif dep_id in RESOURCE_LOADER_IDS:
                        analysis.support(
                            f"depende de {dep_id}; los assets/data del jar se representan como "
                            "recursos del paquete Horizon"
                        )
                elif dep_id == "fabric-api":
                    # Bundled Fabric API version is part of the runtime.
                    result = version_matches(constraint, "0.170.1")
                    if result is False:
                        analysis.block(
                            f"depende de fabric-api {constraint!r}, incompatible con el entorno "
                            "incluido (0.170.1+26.4.1)"
                        )
                    elif result is None:
                        analysis.caveat(f"no se pudo evaluar la restricción de fabric-api {constraint!r}")
                elif isinstance(dep_id, str) and dep_id.startswith("fabric-"):
                    # Fabric API submodules are not exposed as separate mod ids by the
                    # bridge, so a hard dependency on one fails Fabric Loader resolution.
                    analysis.block(
                        f"depende del módulo Fabric API {dep_id!r}, que el puente no expone "
                        "como mod independiente (solo satisface 'fabric-api')"
                    )
                else:
                    analysis.caveat(
                        f"depende de otro mod requerido {dep_id!r}; su compatibilidad no se puede "
                        "verificar analizando solo este jar"
                    )

        # --- metadata: mixins ---
        mixin_configs: list[object] = []
        mixins_meta = metadata.get("mixins")
        if isinstance(mixins_meta, (list, dict, str)):
            mixin_configs = mixins_meta if isinstance(mixins_meta, list) else [mixins_meta]
        declared_mixins = False
        for mixin_entry in mixin_configs:
            config_path: str | None = None
            if isinstance(mixin_entry, str):
                config_path = mixin_entry
            elif isinstance(mixin_entry, dict) and isinstance(mixin_entry.get("config"), str):
                config_path = mixin_entry["config"]
            if not config_path:
                analysis.block("declaración de mixins inválida en fabric.mod.json")
                continue
            if config_path not in name_set:
                analysis.block(f"declara config de Mixin {config_path} pero no está en el jar")
                continue
            try:
                mixin_json = json.loads(jar.read(config_path).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                analysis.block(f"config de Mixin inválida {config_path}: {exc}")
                continue
            mixin_names: list[str] = []
            if isinstance(mixin_json, dict):
                for key in ("mixins", "client", "server"):
                    values = mixin_json.get(key)
                    if isinstance(values, list):
                        mixin_names.extend(str(v) for v in values)
                plugin = mixin_json.get("plugin")
                if isinstance(plugin, str) and plugin:
                    analysis.block(f"config de Mixin {config_path} usa plugin {plugin}")
            if mixin_names:
                declared_mixins = True
                analysis.block(
                    f"usa Mixin ({config_path}: {len(mixin_names)} mixin(s)); el puente no aplica Mixin"
                )
            else:
                analysis.caveat(
                    f"declara config de Mixin {config_path} vacía (sin mixins listados); no se aplica Mixin"
                )

        # --- metadata: access wideners/class tweakers ---
        for key in ("accessWidener", "classTweaker"):
            raw_aw = metadata.get(key)
            if raw_aw:
                entries_aw = raw_aw if isinstance(raw_aw, list) else [raw_aw]
                for aw in entries_aw:
                    if isinstance(aw, str):
                        _check_access_file(jar, aw, analysis, key)

        # --- metadata: nested jars / native libs ---
        if metadata.get("jars"):
            analysis.block("incluye jars anidados (jars); el puente no los carga")
        native_files = [
            n
            for n in names
            if n.endswith((".so", ".dll", ".dylib", ".jnilib"))
            or n.startswith("META-INF/native/")
        ]
        if native_files:
            analysis.block(
                f"incluye librerías nativas no soportadas ({len(native_files)} fichero(s))"
            )

        # --- assets/data classification ---
        copied: list[str] = []
        dropped: list[str] = []
        own_namespaces: set[str] = set()
        if isinstance(mod_id, str):
            own_namespaces.add(mod_id)
        for entry in names:
            parts = entry.split("/", 2)
            if len(parts) < 3 or parts[0] not in ("assets", "data"):
                continue
            root, namespace, rest = parts
            copied_entry = False
            if namespace == "c":
                if root == "data" and rest.startswith("tags/"):
                    copied_entry = True
                else:
                    analysis.block(
                        f"recurso {entry} usa el namespace reservado c; Horizon solo permite "
                        "tags de convención en data/c/tags/"
                    )
            elif namespace != "minecraft":
                own_namespaces.add(namespace)
                copied_entry = True
            elif root == "data" and rest.startswith("tags/"):
                copied_entry = True
            if copied_entry:
                copied.append(entry)
            else:
                dropped.append(entry)

        for namespace in sorted(own_namespaces):
            if not HORIZON_ID.match(namespace):
                analysis.block(
                    f"namespace {namespace!r} no es válido para Horizon ([a-z0-9_]{{1,64}})"
                )

        dropped_minecraft = [
            n
            for n in dropped
            if n.startswith("assets/minecraft/") or n.startswith("data/minecraft/")
        ]
        own_assets = [n for n in copied if n.startswith("assets/") and not n.startswith("assets/minecraft/")]
        own_data = [n for n in copied if n.startswith("data/") and not n.startswith("data/minecraft/")]
        copied_recipes: list[str] = []
        copied_tags: list[str] = []
        copied_loot_tables: list[str] = []
        translated_loot_tables: list[str] = []
        loot_sources: list[str] = []
        worldgen_files: list[str] = []
        function_files: list[str] = []
        resource_problems: list[str] = []
        for entry in copied:
            parts = entry.split("/")
            if len(parts) >= 4 and parts[0] == "data":
                kind = parts[2]
                if kind in ("recipe", "recipes"):
                    copied_recipes.append(entry)
                elif kind == "tags":
                    copied_tags.append(entry)
                elif kind in ("worldgen", "dimension", "dimension_type"):
                    worldgen_files.append(entry)
                elif kind in ("function", "functions"):
                    function_files.append(entry)
                if kind in ("loot_table", "loot_tables"):
                    loot_sources.append(entry)
                if kind in ("recipe", "recipes", "tags", "advancement", "advancements"):
                    if entry.endswith(".json"):
                        try:
                            parsed = json.loads(jar.read(entry).decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                            analysis.block(f"JSON inválido en {entry}: {exc}")
                            continue
                        if kind in ("recipe", "recipes"):
                            recipe_type = parsed.get("type") if isinstance(parsed, dict) else None
                            if not isinstance(recipe_type, str) or not recipe_type:
                                analysis.block(f"receta {entry} sin campo type válido")
                            elif not recipe_type.startswith("minecraft:"):
                                analysis.block(
                                    f"receta {entry} usa tipo de receta no vanilla {recipe_type!r}; "
                                    "no representable sin código Java"
                                )
        loot_resource_names = [
            entry
            for entry in copied
            if len(entry.split("/")) >= 4
            and entry.split("/")[0] == "data"
            and entry.split("/")[2]
            in ("loot_table", "loot_tables", "item_modifier", "item_modifiers")
            and entry.endswith(".json")
        ]
        if loot_resource_names:
            loot_files = {entry: jar.read(entry) for entry in loot_resource_names}
            try:
                loot_changes = normalize_copied_loot_tables(
                    loot_files, mod_id=mod_id if isinstance(mod_id, str) else "mod"
                )
            except LootTableError as exc:
                analysis.block(f"loot table incompatible con Horizon: {exc}")
            else:
                copied_loot_tables = loot_sources
                translated_loot_tables = [
                    entry
                    for entry in loot_sources
                    if any(
                        change.startswith(entry)
                        or change.startswith(loot_table_target_path(entry) or entry)
                        for change in loot_changes
                    )
                ]

        if copied_recipes:
            analysis.support(f"{len(copied_recipes)} receta(s) de data pack en namespaces copiados")
        if copied_tags:
            analysis.support(f"{len(copied_tags)} tag(s) en namespaces copiados")
        if copied_loot_tables:
            analysis.support(f"{len(copied_loot_tables)} loot table(s) compatibles con Horizon")
        if translated_loot_tables:
            analysis.support(
                f"{len(translated_loot_tables)} loot table(s) con condiciones/funciones "
                "legacy traducidas a la forma que evalúa Horizon"
            )
        item_assets = [
            n
            for n in own_assets
            if "/items/" in n or "/models/item/" in n or n.endswith("/blockstates/" + n.rsplit("/", 1)[-1])
        ]
        block_assets = [n for n in own_assets if "/blockstates/" in n or "/models/block/" in n or "/textures/block/" in n]
        if item_assets or any("/items/" in n for n in own_assets):
            analysis.support(f"{len(own_assets)} recurso(s)/asset(s) propios de ítems/bloques")
        if block_assets:
            analysis.support(f"{len(block_assets)} recurso(s) de bloque propios")
        if worldgen_files:
            analysis.caveat(
                f"incluye {len(worldgen_files)} fichero(s) de generación de mundo/dimensión "
                "cuyo efecto en Horizon no se puede verificar estáticamente"
            )
        if function_files:
            analysis.caveat(
                f"incluye {len(function_files)} función(es) de datapack cuyo comportamiento no se verifica"
            )
        if dropped_minecraft:
            kinds = sorted(
                {
                    "/".join(n.split("/")[:3])
                    for n in dropped_minecraft
                }
            )
            summary = ", ".join(kinds[:6])
            if not own_assets and not own_data and not copied_recipes and not copied_tags and not classes:
                analysis.block(
                    "sus recursos están en assets/minecraft o data/minecraft fuera de tags, "
                    f"que el generador de contenido no copia ({summary})"
                )
            else:
                analysis.caveat(
                    f"parte de sus recursos está en assets/minecraft o data/minecraft fuera de "
                    f"tags y el generador no los copia ({summary})"
                )
        if not own_namespaces and not classes:
            analysis.caveat("no se detectaron recursos ni clases propios")

        # --- classes analysis ---
        mixin_annotation_classes: list[str] = []
        class_refs_all: set[str] = set()
        field_refs_all: set[tuple[str, str, str]] = set()
        method_refs_all: set[tuple[str, str, str]] = set()
        for info in classes.values():
            class_refs_all.update(info.class_refs)
            field_refs_all.update(info.field_refs)
            method_refs_all.update(info.method_refs)
            if any("org/spongepowered/asm/mixin" in u for u in info.utf8s):
                mixin_annotation_classes.append(info.name)
        if mixin_annotation_classes and not declared_mixins:
            analysis.caveat(
                "contiene clase(s) con referencias a Mixin sin config declarada; no se aplican "
                f"({len(mixin_annotation_classes)} clase(s))"
            )

        own_class_names = set(classes)

        def external_super_chain(name: str) -> list[str]:
            chain: list[str] = []
            current = classes.get(name)
            seen: set[str] = set()
            while current is not None and current.name not in seen:
                seen.add(current.name)
                parent = current.super_name
                if parent is None:
                    break
                chain.append(parent)
                if parent in classes:
                    current = classes[parent]
                else:
                    break
            return chain

        for info in classes.values():
            chain = external_super_chain(info.name)
            vanilla_block_parents = [
                parent
                for parent in chain
                if parent.startswith("net/minecraft/world/level/block/")
                and not parent.startswith("net/minecraft/world/level/block/state/")
            ]
            if vanilla_block_parents:
                nearest = vanilla_block_parents[0]
                methods = _declared_non_init_methods(info)
                if nearest == "net/minecraft/world/level/block/Block":
                    analysis.block(
                        f"clase de bloque propia {info.name} extiende Block; solo se soporta "
                        "net.minecraft.world.level.block.Block directo sin subclase"
                    )
                elif nearest in VARIANT_BLOCK_TEMPLATES:
                    kind = VARIANT_BLOCK_TEMPLATE_NAMES[nearest]
                    if methods:
                        analysis.block(
                            f"clase de bloque propia {info.name} extiende {nearest} y "
                            f"sobrescribe métodos no representables: {', '.join(sorted(set(methods)))}"
                        )
                    if info.interfaces:
                        analysis.block(
                            f"clase de bloque propia {info.name} declara interfaces propias: "
                            f"{', '.join(sorted(set(info.interfaces)))}"
                        )
                    if not methods and not info.interfaces:
                        analysis.support(
                            f"subclase sin comportamiento propio de plantilla {kind} ({info.name})"
                        )
                elif not nearest.startswith("net/minecraft/world/level/block/entity/"):
                    analysis.block(
                        f"clase de bloque no simple {info.name} extiende {nearest}; "
                        "plantilla no soportada"
                    )
            if any(
                parent.startswith("net/minecraft/world/level/block/entity/")
                or parent.startswith("net/minecraft/world/entity/")
                or parent.startswith("net/minecraft/world/inventory/")
                for parent in chain
            ):
                analysis.block(
                    f"clase propia {info.name} extiende una clase de entidad/block entity/menú; "
                    "no representable"
                )
            if "net/minecraft/world/level/block/EntityBlock" in info.interfaces:
                analysis.block(f"clase {info.name} implementa EntityBlock (block entity no representable)")

            vanilla_item_parents = [
                parent
                for parent in chain
                if parent.startswith("net/minecraft/world/item/")
                and (parent == "net/minecraft/world/item/Item" or parent.endswith("Item"))
            ]
            if vanilla_item_parents:
                nearest_item = vanilla_item_parents[0]
                methods = _declared_non_init_methods(info)
                if nearest_item == "net/minecraft/world/item/BlockItem":
                    bad = [method for method in methods]
                else:
                    bad = []
                    for name, descriptor, access in info.methods:
                        if name in {"<init>", "<clinit>"}:
                            continue
                        if _item_override_allowed(name, descriptor):
                            continue
                        if _item_helper_method(access):
                            continue
                        bad.append(f"{name}{descriptor}")
                if bad:
                    analysis.block(
                        f"clase de ítem propia {info.name} extiende {nearest_item} y "
                        f"sobrescribe métodos no representables: {', '.join(sorted(set(bad)))}"
                    )
                if info.interfaces:
                    analysis.block(
                        f"clase de ítem propia {info.name} declara interfaces propias: "
                        f"{', '.join(sorted(set(info.interfaces)))}"
                    )
                if not bad and not info.interfaces:
                    analysis.support(
                        f"subclase sin comportamiento propio de ítem/BlockItem ({info.name})"
                    )

        # Registry fields and API references.
        allowed_fields_owner = {
            "net/minecraft/world/item/CreativeModeTabs",
        }
        unsupported_stats_fields: set[str] = set()
        stats_field_owners = {
            "net/minecraft/stats/ServerStatsCounter",
            "net/minecraft/stats/Stat",
            "net/minecraft/stats/StatType",
            "net/minecraft/stats/Stats",
        }
        for owner, member, descriptor in sorted(field_refs_all):
            if owner == "net/minecraft/core/registries/BuiltInRegistries":
                if member not in {"ITEM", "BLOCK", "CREATIVE_MODE_TAB"}:
                    analysis.block(
                        f"usa BuiltInRegistries.{member}; solo los registros ITEM, BLOCK y "
                        "CREATIVE_MODE_TAB son representables"
                    )
            elif owner == "net/minecraft/core/registries/Registries":
                result = _classify_registry_key(member)
                if result is not None:
                    severity, reason = result
                    if severity == "blocker":
                        analysis.block(reason)
                    else:
                        analysis.caveat(reason)
            elif owner in allowed_fields_owner:
                continue
            elif owner.startswith("net/minecraft/world/level/block/Blocks"):
                continue
            elif owner == "net/minecraft/stats/Stats":
                if member not in ALLOWED_STATS_FIELDS:
                    unsupported_stats_fields.add(f"Stats.{member}")
            elif owner in stats_field_owners:
                unsupported_stats_fields.add(f"{owner.rsplit('/', 1)[-1]}.{member}")

        # Method-level checks.
        unsupported_item_props: set[str] = set()
        unsupported_block_props: set[str] = set()
        command_context_methods: set[str] = set()
        unsupported_player_methods: set[str] = set()
        unsupported_stats_methods: set[str] = set()
        reflection_used = False
        for owner, member, descriptor in method_refs_all:
            if owner == "net/minecraft/world/item/Item$Properties":
                if member not in ALLOWED_ITEM_PROPERTY_METHODS:
                    unsupported_item_props.add(member)
            elif owner == "net/minecraft/world/level/block/state/BlockBehaviour$Properties":
                if member not in ALLOWED_BLOCK_PROPERTY_METHODS and member not in {
                    "forceSolidOn",
                    "forceSolidOff",
                }:
                    unsupported_block_props.add(member)
            elif owner == "net/minecraft/commands/CommandSourceStack":
                if member not in ALLOWED_COMMAND_SOURCE_METHODS:
                    command_context_methods.add(member)
            elif owner == "net/minecraft/server/level/ServerPlayer":
                if member not in ALLOWED_PLAYER_METHODS:
                    unsupported_player_methods.add(f"ServerPlayer.{member}")
            elif owner == "net/minecraft/stats/ServerStatsCounter":
                if member not in ALLOWED_STATS_COUNTER_METHODS:
                    unsupported_stats_methods.add(f"ServerStatsCounter.{member}")
            elif owner == "net/minecraft/stats/StatType":
                if member not in ALLOWED_STAT_TYPE_METHODS:
                    unsupported_stats_methods.add(f"StatType.{member}")
            elif owner == "net/minecraft/stats/Stat":
                if member not in ALLOWED_STAT_METHODS:
                    unsupported_stats_methods.add(f"Stat.{member}")
            elif owner == "java/lang/Class" and member in {
                "forName",
                "getMethod",
                "getDeclaredMethod",
                "getDeclaredFields",
                "getConstructor",
                "newInstance",
            }:
                reflection_used = True
        force_solid_on_classes = sorted(
            info.name
            for info in classes.values()
            if any(
                owner == "net/minecraft/world/level/block/state/BlockBehaviour$Properties"
                and member == "forceSolidOn"
                for owner, member, _descriptor in info.method_refs
            )
        )
        force_solid_off_classes = sorted(
            info.name
            for info in classes.values()
            if any(
                owner == "net/minecraft/world/level/block/state/BlockBehaviour$Properties"
                and member == "forceSolidOff"
                for owner, member, _descriptor in info.method_refs
            )
        )
        if force_solid_off_classes:
            analysis.block(
                "usa forceSolidOff, que no es representable (el generador lo rechaza siempre)"
            )
        if force_solid_on_classes:
            rejected: list[tuple[str, list[str]]] = []
            accepted = False
            for class_name in force_solid_on_classes:
                info = classes[class_name]
                block_templates = sorted(
                    ref for ref in info.class_refs if ref in ALL_BLOCK_TEMPLATE_CLASSES
                )
                candidates = block_templates or sorted(
                    ref for ref in class_refs_all if ref in ALL_BLOCK_TEMPLATE_CLASSES
                )
                if any(ref in FORCE_SOLID_ON_TEMPLATE_CLASSES for ref in candidates):
                    accepted = True
                else:
                    rejected.append((class_name, candidates))
            for class_name, candidates in rejected:
                templates = ", ".join(candidates) if candidates else "ninguna"
                analysis.block(
                    "usa forceSolidOn con una plantilla de bloque que no lo activa en "
                    f"vanilla 26.4.1 (pin 0342a42): {class_name} ({templates}); solo se acepta "
                    "en FenceBlock, FenceGateBlock y WallBlock"
                )
            if accepted and not rejected:
                analysis.support(
                    "forceSolidOn coincide con la plantilla vanilla elegida que ya lo activa "
                    "en el pin 0342a42"
                )
        if unsupported_item_props:
            names = ", ".join(sorted(unsupported_item_props))
            analysis.caveat(
                "usa propiedades de Item.Properties que el generador no conserva: " + names
            )
        if unsupported_block_props:
            names = ", ".join(sorted(unsupported_block_props))
            analysis.caveat(
                "usa propiedades de bloque con lógica/estado no conservadas: " + names
            )
        if command_context_methods:
            names = ", ".join(sorted(command_context_methods))
            analysis.caveat(
                "los comandos usan contexto de jugador/mundo/servidor no modelado en el puente "
                f"(CommandSourceStack.{names})"
            )
        if unsupported_player_methods:
            names = ", ".join(sorted(unsupported_player_methods))
            analysis.caveat(
                "los comandos usan métodos de jugador no modelados en el puente: " + names
            )
        if unsupported_stats_fields or unsupported_stats_methods:
            names = ", ".join(
                sorted(unsupported_stats_fields) + sorted(unsupported_stats_methods)
            )
            analysis.caveat(
                "los comandos usan estadísticas no modeladas en el puente "
                f"(solo Stats.CUSTOM.get(Stats.PLAY_TIME) y getValue): {names}"
            )
        if reflection_used:
            analysis.caveat(
                "usa reflexión (Class.forName/getMethod/...); no se puede verificar estáticamente "
                "qué contenido registra"
            )

        # Class references classification.
        allowed_refs = 0
        class_problem: dict[tuple[str, str], set[str]] = {}
        for ref in sorted(class_refs_all):
            if ref in own_class_names:
                continue
            if ref.startswith("net/minecraft/") or ref.startswith("net/fabricmc/") or ref.startswith("java/"):
                pass
            result = classify_external_class(ref)
            if result is None:
                allowed_refs += 1
                continue
            severity, reason = result
            if severity == "blocker":
                analysis.block(reason)
            else:
                bucket = class_problem.setdefault((severity, reason), set())
                bucket.add(ref)
        # Summarize partial references by reason.
        for (severity, reason), refs in class_problem.items():
            if len(refs) > 3:
                sample = ", ".join(sorted(refs)[:3]) + f" (+{len(refs) - 3} más)"
                analysis.caveat(f"{reason}: {sample}")
            else:
                analysis.caveat(f"{reason}: {', '.join(sorted(refs))}")

        # Feature evidence.
        supported_items_or_blocks = any(
            owner == "net/minecraft/core/registries/BuiltInRegistries" and member in {"ITEM", "BLOCK"}
            for owner, member, _ in field_refs_all
        )
        if supported_items_or_blocks:
            analysis.support("registro de contenido mediante BuiltInRegistries.ITEM/BLOCK")
        if any(
            owner == "net/minecraft/core/registries/BuiltInRegistries"
            and member == "CREATIVE_MODE_TAB"
            for owner, member, _ in field_refs_all
        ):
            analysis.support(
                "pestaña creativa propia registrada en BuiltInRegistries.CREATIVE_MODE_TAB "
                "(se genera una pestaña del mod)"
            )
        if any("CommandRegistrationCallback" in ref for ref in class_refs_all) or any(
            owner.endswith("CommandRegistrationCallback") for owner, _, _ in method_refs_all
        ):
            analysis.support("comandos mediante CommandRegistrationCallback")
        if any(
            owner == "net/minecraft/commands/CommandSourceStack" and member == "getPlayerOrException"
            for owner, member, _ in method_refs_all
        ):
            analysis.support(
                "comandos con contexto de jugador y estadística minecraft:play_time mediante el puente"
            )
        if any("CreativeModeTabEvents" in ref for ref in class_refs_all):
            analysis.support("pestaña creativa mediante CreativeModeTabEvents (se genera una pestaña propia)")
        if any(ref == "dev/ferroloom/api/FerroLoomCommands" for ref in class_refs_all):
            analysis.support("comandos mediante la API FerroLoomCommands")
        variant_refs = sorted(ref for ref in class_refs_all if ref in VARIANT_BLOCK_TEMPLATES)
        if variant_refs:
            kinds = ", ".join(VARIANT_BLOCK_TEMPLATE_NAMES[ref] for ref in variant_refs)
            analysis.support(f"plantillas de bloque variante de Horizon ({kinds})")
        if any(ref == "net/minecraft/world/item/Item" for ref in class_refs_all) or any(
            ref == "net/minecraft/world/level/block/Block" for ref in class_refs_all
        ):
            if not supported_items_or_blocks:
                analysis.caveat(
                    "usa Item/Block pero no se detectó una llamada estática a Registry.register; "
                    "el registro puede ser dinámico y no se puede confirmar"
                )
        if not analysis.supported:
            analysis.caveat(
                "no se detectó contenido del alcance 0.1 de forma estática; no se puede "
                "confirmar compatibilidad"
            )
        # Verdict.
        if analysis.blockers:
            analysis.verdict = "no compatible"
        elif analysis.partial:
            analysis.verdict = "parcial"
        else:
            analysis.verdict = "compatible"

        analysis.resources = {
            "classes": len(classes),
            "copied_files": len(copied),
            "dropped_minecraft_files": len(dropped_minecraft),
            "recipes": len(copied_recipes),
            "tags": len(copied_tags),
            "namespaces": sorted(own_namespaces),
        }
        return analysis


def analysis_to_dict(analysis: Analysis) -> dict:
    return {
        "file": str(analysis.path),
        "mod_id": analysis.mod_id,
        "name": analysis.name,
        "version": analysis.version,
        "verdict": analysis.verdict,
        "blockers": analysis.blockers,
        "partial_reasons": analysis.partial,
        "supported": analysis.supported,
        "resources": analysis.resources,
    }


def format_analysis(analysis: Analysis) -> str:
    lines = [
        f"Archivo: {analysis.path}",
        f"Mod: {analysis.mod_id or '?'} {analysis.version or ''} {analysis.name or ''}".rstrip(),
        f"Veredicto: {analysis.verdict}",
        "Motivos:",
    ]
    if analysis.blockers:
        lines.append(f"- [bloqueo] {len(analysis.blockers)} motivo(s):")
        for reason in analysis.blockers:
            lines.append(f"  - {reason}")
    if analysis.partial:
        lines.append(f"- [parcial] {len(analysis.partial)} motivo(s):")
        for reason in analysis.partial:
            lines.append(f"  - {reason}")
    if analysis.supported:
        lines.append(f"- [soportado/detectado] {len(analysis.supported)}:")
        for reason in analysis.supported:
            lines.append(f"  - {reason}")
    lines.append(
        "Nota: veredicto solo estático; no se ha ejecutado código del mod ni se garantiza "
        "el resultado de onInitialize."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path, help="Fabric mod jar to analyze (read-only)")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = parser.parse_args(argv)
    try:
        analysis = analyze_jar(args.jar)
    except AnalysisError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(analysis_to_dict(analysis), ensure_ascii=False, indent=2))
    else:
        print(format_analysis(analysis))
    return {"compatible": 0, "parcial": 1, "no compatible": 2}[analysis.verdict]


if __name__ == "__main__":
    raise SystemExit(main())
