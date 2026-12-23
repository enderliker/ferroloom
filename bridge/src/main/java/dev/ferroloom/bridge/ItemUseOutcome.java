package dev.ferroloom.bridge;

import java.util.ArrayList;
import java.util.List;

/** Result of invoking a Fabric mod's real Item.use in the minimal Java context. */
public final class ItemUseOutcome {
    public final String result;
    public final List<String> messages;

    public ItemUseOutcome(String result, List<String> messages) {
        this.result = result;
        this.messages = new ArrayList<>(messages);
    }
}
