package dev.ferroloom.bridge;

/** The mod's Item.use used player or world state that FerroLoom's Java context does not model. */
public final class ItemUseUnsupportedException extends Exception {
    public ItemUseUnsupportedException(String message, Throwable cause) {
        super(message, cause);
    }
}
