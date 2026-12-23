package dev.ferroloom.bridge;

import java.util.Collection;
import java.util.List;
import java.util.UUID;

/** Optional adapter contract for observing registrations made by Fabric mods. */
public interface FabricContentBridge {
    ContentCollection collectContent(Collection<String> namespaces) throws Exception;

    /** Item IDs whose Java class overrides Item.use(Level, Player, InteractionHand). */
    List<String> collectItemBehaviors(Collection<String> namespaces) throws Exception;

    /**
     * Runs the registered Item's real use method against FerroLoom's minimal Java context.
     * playerPos is the block position of the clicking player's feet from the native event.
     */
    ItemUseOutcome useItem(
            String itemId, String hand, UUID playerUuid, String playerName, int[] playerPos)
            throws Exception;
}
