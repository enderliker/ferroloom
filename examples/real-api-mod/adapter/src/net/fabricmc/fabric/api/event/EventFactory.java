package net.fabricmc.fabric.api.event;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

/** Minimal adapter of Fabric API's event factory: calls every listener in registration order. */
public final class EventFactory {
    private EventFactory() {
    }

    @SuppressWarnings("unchecked")
    public static <T> Event<T> create(Class<T> type) {
        if (type == null || !type.isInterface()) {
            throw new IllegalArgumentException("listener type must be an interface");
        }
        return new Event<T>() {
            private final List<T> listeners = new CopyOnWriteArrayList<>();

            {
                invoker = (T) Proxy.newProxyInstance(
                        type.getClassLoader(),
                        new Class<?>[] {type},
                        (proxy, method, args) -> {
                            Object result = null;
                            for (T listener : listeners) {
                                try {
                                    result = method.invoke(listener, args);
                                } catch (InvocationTargetException e) {
                                    Throwable cause = e.getCause();
                                    if (cause instanceof Exception exception) {
                                        throw exception;
                                    }
                                    if (cause instanceof Error error) {
                                        throw error;
                                    }
                                    throw new RuntimeException(cause);
                                }
                            }
                            if (method.getReturnType() == boolean.class) {
                                return result == null ? Boolean.TRUE : result;
                            }
                            return result;
                        });
            }

            @Override
            public void register(T listener) {
                if (listener == null) {
                    throw new NullPointerException("listener");
                }
                listeners.add(listener);
            }
        };
    }
}
