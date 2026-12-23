package dev.ferroloom.bridge;

/** One deferred world/player action proposed by a Fabric mod's Item.use. */
public final class ItemAction {
    public static final String GIVE_ITEM = "give_item";
    public static final String REMOVE_ITEM = "remove_item";
    public static final String PLACE_BLOCK = "place_block";
    public static final String COOLDOWN = "cooldown";

    public final String kind;
    public final String item;
    public final String group;
    public final int count;
    public final String state;
    public final int[] pos;
    public final int flags;
    public final int ticks;

    private ItemAction(
            String kind,
            String item,
            String group,
            int count,
            String state,
            int[] pos,
            int flags,
            int ticks) {
        this.kind = kind;
        this.item = item;
        this.group = group;
        this.count = count;
        this.state = state;
        this.pos = pos;
        this.flags = flags;
        this.ticks = ticks;
    }

    public static ItemAction giveItem(String item, int count) {
        return new ItemAction(GIVE_ITEM, item, null, count, null, null, 0, 0);
    }

    public static ItemAction removeItem(String item, int count) {
        return new ItemAction(REMOVE_ITEM, item, null, count, null, null, 0, 0);
    }

    public static ItemAction placeBlock(String state, int x, int y, int z, int flags) {
        return new ItemAction(PLACE_BLOCK, null, null, 0, state, new int[] {x, y, z}, flags, 0);
    }

    public static ItemAction cooldownItem(String item, int ticks) {
        return new ItemAction(COOLDOWN, item, null, 0, null, null, 0, ticks);
    }

    public static ItemAction cooldownGroup(String group, int ticks) {
        return new ItemAction(COOLDOWN, null, group, 0, null, null, 0, ticks);
    }
}
