package dev.ferroloom.bridge;

import java.util.ArrayList;
import java.util.List;

/** One creative tab registered by a mod in BuiltInRegistries.CREATIVE_MODE_TAB. */
public final class CreativeTabRegistration {
    public String id;
    public String title;
    public String icon;
    public List<String> items = new ArrayList<>();
}
