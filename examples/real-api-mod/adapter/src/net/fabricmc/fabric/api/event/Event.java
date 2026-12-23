package net.fabricmc.fabric.api.event;

/** Minimal adapter of Fabric API's {@code Event<T>} for the command callback experiment. */
public abstract class Event<T> {
    protected volatile T invoker;

    public T invoker() {
        return invoker;
    }

    public abstract void register(T listener);
}
