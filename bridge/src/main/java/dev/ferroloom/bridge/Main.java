package dev.ferroloom.bridge;

import java.io.PrintStream;

/**
 * Entry point of the FerroLoom JVM bridge.
 *
 * <p>stdout is reserved exclusively for the NDJSON protocol. The original stdout
 * stream is captured and then {@code System.out} is redirected to stderr
 * <em>before</em> Fabric Loader or any mod is loaded, so a {@code System.out.println}
 * in a mod can never corrupt the protocol.
 */
public final class Main {
    private Main() {
    }

    public static void main(String[] args) {
        // Capture the real stdout for the protocol and redirect System.out first.
        PrintStream protocolOut = System.out;
        System.setOut(System.err);

        BridgeOptions options;
        try {
            options = BridgeOptions.parse(args);
        } catch (IllegalArgumentException e) {
            System.err.println("ferroloom-bridge: " + e.getMessage());
            System.err.println(BridgeOptions.usage());
            System.exit(2);
            return;
        }

        new Bridge(options, protocolOut).run();
    }
}
