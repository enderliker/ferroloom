package dev.ferroloom.fixture.noisy;

import net.fabricmc.api.ModInitializer;

/** Prints to System.out to prove the bridge keeps stdout reserved for the protocol. */
public final class NoisyMod implements ModInitializer {
    static {
        System.out.println("NOISY_STDOUT_FROM_STATIC_INIT");
        System.out.flush();
    }

    @Override
    public void onInitialize() {
        System.out.println("NOISY_STDOUT_FROM_ON_INITIALIZE");
        System.out.flush();
    }
}
