package dev.ferroloom.bridge;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.ArrayList;
import java.util.Map;

/** One block registry entry observed after a Fabric mod's onInitialize. */
public final class BlockRegistration {
    public String kind = "block";
    public String id;
    public String javaClass;
    public String template;
    public Map<String, Object> properties = new LinkedHashMap<>();
    public boolean hasBlockItem = true;
    public String blockItemId;
    public boolean useBlockDescriptionPrefix = true;
    public Integer maxStackSize;
    public String rarity;
    public List<String> warnings = new ArrayList<>();
}
