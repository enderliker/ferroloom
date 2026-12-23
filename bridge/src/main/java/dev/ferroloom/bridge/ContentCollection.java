package dev.ferroloom.bridge;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Content observed in a running Fabric mod during initialization. */
public final class ContentCollection {
    public List<ContentRegistration> items = new ArrayList<>();
    public Map<String, List<String>> creativeTabItems = new LinkedHashMap<>();
}
