//! Validation and application of deferred actions proposed by Java Item.use.
//!
//! Java only proposes actions; Horizon validates every action on the server thread
//! before applying any of them. Invalid batches are rejected as a whole.

use std::collections::{HashMap, HashSet};

use mod_api::{
    BlockState, BlockUpdateFlags, Host, HostBlockStates, HostTransaction, Identifier, ItemStack,
    LevelRef, PlayerRef, ServerHost,
};

use crate::ipc::ItemAction;

pub const MAX_ACTIONS_PER_REQUEST: usize = 16;
pub const MAX_ITEM_ACTION_COUNT: i64 = 64;
pub const MAX_TOTAL_ITEM_COUNT: i64 = 256;
pub const MAX_COOLDOWN_TICKS: i64 = 72_000;
pub const MAX_BLOCK_DISTANCE: i32 = 8;

const KNOWN_BLOCK_FLAG_BITS: i32 = 1 | 2 | 4 | 16 | 32 | 64 | 128 | 256 | 512;

#[derive(Debug)]
enum ValidatedAction {
    Give {
        item: mod_api::ItemKey,
        item_id: String,
        count: u32,
    },
    Remove {
        item_id: String,
        count: u32,
    },
    Place {
        state: BlockState,
        pos: [i32; 3],
        flags: BlockUpdateFlags,
    },
    Cooldown {
        group: String,
        ticks: i32,
    },
}

fn item_key(host: &dyn Host, item_id: &str) -> Result<mod_api::ItemKey, String> {
    if !crate::ipc::validate_item_id(item_id) {
        return Err(format!("invalid item id {item_id:?}"));
    }
    let identifier =
        Identifier::parse(item_id).map_err(|_| format!("invalid item id {item_id:?}"))?;
    host.item_key(&identifier)
        .ok_or_else(|| format!("unknown item {item_id:?}"))
}

fn validate_cooldown_group(group: &str) -> Result<(), String> {
    if group.is_empty()
        || group.len() > crate::ipc::MAX_ITEM_ID_BYTES
        || group.chars().any(char::is_control)
        || !group.contains(':')
    {
        return Err(format!("invalid cooldown group {group:?}"));
    }
    Ok(())
}

fn block_flags(raw: i64) -> Result<BlockUpdateFlags, String> {
    let raw = i32::try_from(raw).map_err(|_| format!("block flags out of range: {raw}"))?;
    if raw < 0 || raw & !KNOWN_BLOCK_FLAG_BITS != 0 {
        return Err(format!("unsupported block update flags {raw}"));
    }
    let mut flags = BlockUpdateFlags::NONE;
    if raw & 1 != 0 {
        flags = flags | BlockUpdateFlags::NEIGHBORS;
    }
    if raw & 2 != 0 {
        flags = flags | BlockUpdateFlags::CLIENTS;
    }
    if raw & 4 != 0 {
        flags = flags | BlockUpdateFlags::INVISIBLE;
    }
    if raw & 16 != 0 {
        flags = flags | BlockUpdateFlags::KNOWN_SHAPE;
    }
    if raw & 32 != 0 {
        flags = flags | BlockUpdateFlags::SUPPRESS_DROPS;
    }
    if raw & 64 != 0 {
        flags = flags | BlockUpdateFlags::MOVE_BY_PISTON;
    }
    if raw & 128 != 0 {
        flags = flags | BlockUpdateFlags::SKIP_SHAPE_UPDATE_ON_WIRE;
    }
    if raw & 256 != 0 {
        flags = flags | BlockUpdateFlags::SKIP_BLOCK_ENTITY_SIDE_EFFECTS;
    }
    if raw & 512 != 0 {
        flags = flags | BlockUpdateFlags::SKIP_ON_PLACE;
    }
    Ok(flags)
}

fn within_distance(a: [i32; 3], b: [i32; 3]) -> bool {
    (0..3).all(|index| (a[index] as i64 - b[index] as i64).abs() <= MAX_BLOCK_DISTANCE as i64)
}

fn validate_actions(
    host: &mut dyn ServerHost,
    player: PlayerRef,
    level: LevelRef,
    actions: &[ItemAction],
) -> Result<Vec<ValidatedAction>, String> {
    if actions.len() > MAX_ACTIONS_PER_REQUEST {
        return Err(format!(
            "too many actions in one request ({} > {MAX_ACTIONS_PER_REQUEST})",
            actions.len()
        ));
    }
    let entity = player.entity();
    if entity.is_alive(host) != Some(true) {
        return Err("player is not alive".to_owned());
    }
    let player_pos = entity
        .block_position(host)
        .ok_or_else(|| "player position is unavailable".to_owned())?;
    if player.level(host).is_none() {
        return Err("player level is unavailable".to_owned());
    }

    let inventory = player
        .inventory_slots(host)
        .ok_or_else(|| "player inventory is unavailable".to_owned())?;
    let mut available: HashMap<String, i64> = HashMap::new();
    for (_, stack) in &inventory {
        *available.entry(stack.item().id(host)).or_default() += i64::from(stack.count());
    }
    let mut removed: HashMap<String, i64> = HashMap::new();
    let mut total_items = 0i64;
    let mut positions: HashSet<[i32; 3]> = HashSet::new();
    let mut validated = Vec::with_capacity(actions.len());

    for action in actions {
        match action {
            ItemAction::GiveItem { item, count } => {
                if !(1..=MAX_ITEM_ACTION_COUNT).contains(count) {
                    return Err(format!(
                        "give_item count {count} is outside 1..={MAX_ITEM_ACTION_COUNT}"
                    ));
                }
                total_items = total_items.saturating_add(*count);
                if total_items > MAX_TOTAL_ITEM_COUNT {
                    return Err(format!(
                        "total item count exceeds {MAX_TOTAL_ITEM_COUNT} per request"
                    ));
                }
                let key = item_key(host, item)?;
                let max_stack = host.max_stack_size(key).unwrap_or(64) as i64;
                if *count > max_stack {
                    return Err(format!(
                        "give_item count {count} exceeds max stack size {max_stack} for {item}"
                    ));
                }
                validated.push(ValidatedAction::Give {
                    item: key,
                    item_id: item.clone(),
                    count: *count as u32,
                });
            }
            ItemAction::RemoveItem { item, count } => {
                if !(1..=MAX_ITEM_ACTION_COUNT).contains(count) {
                    return Err(format!(
                        "remove_item count {count} is outside 1..={MAX_ITEM_ACTION_COUNT}"
                    ));
                }
                total_items = total_items.saturating_add(*count);
                if total_items > MAX_TOTAL_ITEM_COUNT {
                    return Err(format!(
                        "total item count exceeds {MAX_TOTAL_ITEM_COUNT} per request"
                    ));
                }
                let key = item_key(host, item)?;
                let max_stack = host.max_stack_size(key).unwrap_or(64) as i64;
                if *count > max_stack {
                    return Err(format!(
                        "remove_item count {count} exceeds max stack size {max_stack} for {item}"
                    ));
                }
                let already = *removed.get(item).unwrap_or(&0);
                let have = *available.get(item).unwrap_or(&0);
                if already.saturating_add(*count) > have {
                    return Err(format!(
                        "remove_item {item} count {} exceeds available {}",
                        already + *count,
                        have
                    ));
                }
                removed.insert(item.clone(), already + *count);
                validated.push(ValidatedAction::Remove {
                    item_id: item.clone(),
                    count: *count as u32,
                });
            }
            ItemAction::PlaceBlock { state, pos, flags } => {
                if state.is_empty() || state.len() > 256 || state.chars().any(char::is_control) {
                    return Err("invalid block state string".to_owned());
                }
                let pos = [
                    i32::try_from(pos[0]).map_err(|_| "block x is outside int range".to_owned())?,
                    i32::try_from(pos[1]).map_err(|_| "block y is outside int range".to_owned())?,
                    i32::try_from(pos[2]).map_err(|_| "block z is outside int range".to_owned())?,
                ];
                if !positions.insert(pos) {
                    return Err(format!("duplicate place_block position {pos:?}"));
                }
                if !within_distance(pos, player_pos) {
                    return Err(format!(
                        "place_block position {pos:?} is too far from player at {player_pos:?}"
                    ));
                }
                if !level.is_loaded(host, pos) || level.in_world_bounds(host, pos) != Some(true) {
                    return Err(format!(
                        "place_block position {pos:?} is not loaded or in bounds"
                    ));
                }
                let state = host
                    .block_state_id(state)
                    .ok_or_else(|| format!("unknown block state {state:?}"))?;
                if host.block_states().is_air(state) == Some(true) {
                    return Err("place_block state is air".to_owned());
                }
                let current = level
                    .block_state(host, pos)
                    .ok_or_else(|| format!("block at {pos:?} is unavailable"))?;
                if host.block_states().is_air(current) != Some(true) {
                    return Err(format!(
                        "block at {pos:?} is not air; refusing to overwrite"
                    ));
                }
                let flags = block_flags(*flags)?;
                validated.push(ValidatedAction::Place { state, pos, flags });
            }
            ItemAction::Cooldown { item, group, ticks } => {
                if !(1..=MAX_COOLDOWN_TICKS).contains(ticks) {
                    return Err(format!(
                        "cooldown ticks {ticks} is outside 1..={MAX_COOLDOWN_TICKS}"
                    ));
                }
                let group = match (item, group) {
                    (Some(item), None) => {
                        let key = item_key(host, item)?;
                        let stack = ItemStack::of(key);
                        host.item_cooldown_group(&stack)
                    }
                    (None, Some(group)) => group.clone(),
                    _ => {
                        return Err("cooldown needs exactly one of item or group".to_owned());
                    }
                };
                validate_cooldown_group(&group)?;
                validated.push(ValidatedAction::Cooldown {
                    group,
                    ticks: *ticks as i32,
                });
            }
        }
    }
    Ok(validated)
}

fn apply_remove(
    host: &mut dyn ServerHost,
    player: PlayerRef,
    item_id: &str,
    count: u32,
) -> Result<(), String> {
    let mut remaining = count;
    let slots = player
        .inventory_slots(host)
        .ok_or_else(|| "player inventory is unavailable".to_owned())?;
    for (slot, stack) in slots {
        if remaining == 0 {
            break;
        }
        if stack.item().id(host) != item_id {
            continue;
        }
        let have = stack.count();
        if have > remaining {
            let mut left = stack.clone();
            left.set_count(have - remaining)
                .map_err(|error| format!("invalid remaining stack: {error:?}"))?;
            player
                .set_inventory_slot(host, slot, Some(left))
                .map_err(|error| format!("inventory write refused: {error:?}"))?;
            remaining = 0;
        } else {
            player
                .set_inventory_slot(host, slot, None)
                .map_err(|error| format!("inventory write refused: {error:?}"))?;
            remaining -= have;
        }
    }
    if remaining > 0 {
        return Err(format!(
            "inventory changed before removing {count} of {item_id} (missing {remaining})"
        ));
    }
    Ok(())
}

/// Validates all actions first, then applies them on the server thread in one
/// transaction; block writes are restored if a later action fails.
pub fn apply_actions(
    host: &mut dyn ServerHost,
    player: PlayerRef,
    level: LevelRef,
    actions: &[ItemAction],
) -> Result<(), String> {
    if actions.is_empty() {
        return Ok(());
    }
    let validated = validate_actions(host, player, level, actions)?;
    let mut placed: Vec<([i32; 3], BlockState)> = Vec::new();
    let mut cooldowns: Vec<String> = Vec::new();
    let result = host.transaction(|host, _tx| -> Result<(), String> {
        for action in validated {
            match action {
                ValidatedAction::Give {
                    item,
                    item_id,
                    count,
                } => {
                    let stack = ItemStack::new(item, count)
                        .ok_or_else(|| format!("invalid give_item stack for {item_id}"))?;
                    player
                        .give_stack(host, stack)
                        .map_err(|error| format!("give_stack refused for {item_id}: {error:?}"))?;
                }
                ValidatedAction::Remove { item_id, count } => {
                    apply_remove(host, player, &item_id, count)?;
                }
                ValidatedAction::Place { state, pos, flags } => {
                    let current = level
                        .block_state(host, pos)
                        .ok_or_else(|| format!("block at {pos:?} became unavailable"))?;
                    if host.block_states().is_air(current) != Some(true) {
                        return Err(format!(
                            "block at {pos:?} is no longer air; refusing to overwrite"
                        ));
                    }
                    let changed = level
                        .set_block(host, pos, state, flags)
                        .map_err(|error| format!("set_block at {pos:?} failed: {error:?}"))?;
                    if !changed {
                        return Err(format!("set_block at {pos:?} was refused"));
                    }
                    placed.push((pos, current));
                }
                ValidatedAction::Cooldown { group, ticks } => {
                    if !player.set_item_cooldown(host, &group, ticks) {
                        return Err(format!("could not set cooldown for {group}"));
                    }
                    cooldowns.push(group);
                }
            }
        }
        Ok(())
    });
    if let Err(error) = result {
        for (pos, old_state) in placed.into_iter().rev() {
            let restore_flags = BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS;
            let _ = level.set_block(host, pos, old_state, restore_flags);
        }
        for group in cooldowns {
            let _ = player.remove_item_cooldown(host, &group);
        }
        return Err(error);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn block_flags_accept_known_bits_and_reject_unknown_or_negative() {
        let flags = block_flags(3).expect("flags 3");
        assert!(flags.contains(BlockUpdateFlags::NEIGHBORS));
        assert!(flags.contains(BlockUpdateFlags::CLIENTS));
        assert!(!flags.contains(BlockUpdateFlags::INVISIBLE));
        let all = block_flags(KNOWN_BLOCK_FLAG_BITS as i64).expect("all known flags");
        assert!(all.contains(BlockUpdateFlags::SKIP_ON_PLACE));
        assert!(block_flags(8).is_err());
        assert!(block_flags(1 << 20).is_err());
        assert!(block_flags(-1).is_err());
        assert!(block_flags(i64::from(i32::MAX) + 1).is_err());
    }

    #[test]
    fn block_distance_uses_each_axis_bound_inclusively() {
        let origin = [10, 64, -20];
        assert!(within_distance([10, 64, -20], origin));
        assert!(within_distance([18, 64 + 8, -20 - 8], origin));
        assert!(!within_distance([19, 64, -20], origin));
        assert!(!within_distance([10, 64 - 9, -20], origin));
        assert!(!within_distance([10, 64, -20 + 9], origin));
        assert!(within_distance(
            [i32::MAX, 64, -20],
            [i32::MAX - MAX_BLOCK_DISTANCE, 64, -20]
        ));
    }

    #[test]
    fn cooldown_groups_require_a_namespaced_identifier() {
        assert!(validate_cooldown_group("minecraft:stone").is_ok());
        assert!(validate_cooldown_group("ferroloom_content:ruby_wand").is_ok());
        assert!(validate_cooldown_group("").is_err());
        assert!(validate_cooldown_group("stone").is_err());
        assert!(validate_cooldown_group("minecraft:stone\n").is_err());
        assert!(validate_cooldown_group(&format!("a:{}", "x".repeat(200))).is_err());
    }
}
