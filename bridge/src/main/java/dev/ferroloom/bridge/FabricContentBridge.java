package dev.ferroloom.bridge;

import java.util.Collection;

/** Optional adapter contract for observing registrations made by Fabric mods. */
public interface FabricContentBridge {
    ContentCollection collectContent(Collection<String> namespaces) throws Exception;
}
