package dev.ferroloom.bridge;

import java.io.PrintStream;

import net.fabricmc.loader.impl.util.log.LogCategory;
import net.fabricmc.loader.impl.util.log.LogHandler;
import net.fabricmc.loader.impl.util.log.LogLevel;

/** Routes Fabric Loader's own log records to stderr with the bridge's stable prefix. */
final class BridgeLogHandler implements LogHandler {
    private final PrintStream err;

    BridgeLogHandler(PrintStream err) {
        this.err = err;
    }

    @Override
    public void log(long time, LogLevel level, LogCategory category, String msg, Throwable exc,
            boolean fromReplay, boolean wasSuppressed) {
        err.printf("@@FERROLOOM_LOG@@ %-5s %s - %s%n", level.name(), category, msg);
        if (exc != null) {
            exc.printStackTrace(err);
        }
        err.flush();
    }

    @Override
    public boolean shouldLog(LogLevel level, LogCategory category) {
        return level == LogLevel.ERROR || level == LogLevel.WARN || level == LogLevel.INFO;
    }

    @Override
    public void close() {
        err.flush();
    }
}
