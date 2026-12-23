package dev.ferroloom.fixture.lingering;

import net.fabricmc.api.ModInitializer;

/** Leaves a non-daemon thread running forever to test bridge shutdown. */
public final class LingeringMod implements ModInitializer {
    @Override
    public void onInitialize() {
        Thread thread = new Thread(() -> {
            while (true) {
                try {
                    Thread.sleep(60_000L);
                } catch (InterruptedException ignored) {
                    // Keep running: only a real JVM exit must stop this thread.
                }
            }
        }, "ferroloom-lingering-non-daemon");
        thread.setDaemon(false);
        thread.start();
    }
}
