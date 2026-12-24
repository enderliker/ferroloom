package dev.ferroloom.bridge;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Content observed in a running Fabric mod during initialization. */
public final class ContentCollection {
    public List<ContentRegistration> items = new ArrayList<>();
    public List<BlockRegistration> blocks = new ArrayList<>();
    public List<String> warnings = new ArrayList<>();
    public List<String> omittedItems = new ArrayList<>();
    public List<String> omittedBlocks = new ArrayList<>();
    public Map<String, List<String>> unsupportedRegistries = new LinkedHashMap<>();
    public Map<String, List<String>> creativeTabItems = new LinkedHashMap<>();
    public List<CreativeTabRegistration> creativeTabs = new ArrayList<>();
}
