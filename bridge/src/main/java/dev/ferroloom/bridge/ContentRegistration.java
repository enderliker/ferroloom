package dev.ferroloom.bridge;

/** One registry entry observed after a Fabric mod's onInitialize. */
public final class ContentRegistration {
    public String kind;
    public String id;
    public String javaClass;
    public String template;
    public Integer maxStackSize;
    public String rarity;
    /** Vanilla block placed by this item, when it is a BlockItem outside the mod's blocks. */
    public String block;

    public ContentRegistration() {
    }

    public ContentRegistration(
            String kind,
            String id,
            String javaClass,
            String template,
            Integer maxStackSize,
            String rarity) {
        this.kind = kind;
        this.id = id;
        this.javaClass = javaClass;
        this.template = template;
        this.maxStackSize = maxStackSize;
        this.rarity = rarity;
    }
}
