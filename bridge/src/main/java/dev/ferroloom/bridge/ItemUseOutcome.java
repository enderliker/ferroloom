package dev.ferroloom.bridge;

import java.util.ArrayList;
import java.util.List;

/** Result of invoking a Fabric mod's real Item.use in the minimal Java context. */
public final class ItemUseOutcome {
    public final String result;
    public final List<String> messages;
    public final List<ItemAction> actions;

    public ItemUseOutcome(String result, List<String> messages, List<ItemAction> actions) {
        this.result = result;
        this.messages = new ArrayList<>(messages);
        this.actions = new ArrayList<>(actions);
    }
}
