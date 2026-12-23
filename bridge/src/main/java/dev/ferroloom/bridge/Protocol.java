package dev.ferroloom.bridge;

import java.io.PrintStream;
import java.util.List;
import java.util.Map;

/** Writes NDJSON protocol events to the original stdout. */
final class Protocol {
    private final PrintStream out;

    Protocol(PrintStream out) {
        this.out = out;
    }

    void hello(String bridgeVersion, String javaVersion, String fabricLoaderVersion) {
        emit("{\"type\":\"hello\",\"protocol\":" + Bridge.PROTOCOL_VERSION
                + ",\"bridge\":" + Json.quote(bridgeVersion)
                + ",\"java\":" + Json.quote(javaVersion)
                + ",\"fabricLoader\":" + Json.quote(fabricLoaderVersion) + "}");
    }

    void modDiscovered(String id, String version, String name, Map<String, List<String>> entrypoints) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"type\":\"mod_discovered\",\"id\":").append(Json.quote(id));
        sb.append(",\"version\":").append(Json.quote(version));
        sb.append(",\"name\":").append(Json.quote(name));
        sb.append(",\"entrypoints\":{");
        boolean firstKey = true;
        for (Map.Entry<String, List<String>> entry : entrypoints.entrySet()) {
            if (!firstKey) {
                sb.append(',');
            }
            firstKey = false;
            sb.append(Json.quote(entry.getKey())).append(":[");
            boolean firstValue = true;
            for (String value : entry.getValue()) {
                if (!firstValue) {
                    sb.append(',');
                }
                firstValue = false;
                sb.append(Json.quote(value));
            }
            sb.append(']');
        }
        sb.append("}}");
        emit(sb.toString());
    }

    void entrypointBegin(String modId, String stage, String className) {
        emit("{\"type\":\"entrypoint_begin\",\"mod\":" + Json.quote(modId)
                + ",\"stage\":" + Json.quote(stage)
                + ",\"class\":" + Json.quote(className) + "}");
    }

    void entrypointOk(String modId, String stage, String className) {
        emit("{\"type\":\"entrypoint_ok\",\"mod\":" + Json.quote(modId)
                + ",\"stage\":" + Json.quote(stage)
                + ",\"class\":" + Json.quote(className) + "}");
    }

    void ready(int mods) {
        emit("{\"type\":\"ready\",\"mods\":" + mods + "}");
    }

    void fabricCommands(List<String> commands) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"type\":\"fabric_commands\",\"commands\":[");
        boolean first = true;
        for (String command : commands) {
            if (!first) {
                sb.append(',');
            }
            first = false;
            sb.append(Json.quote(command));
        }
        sb.append("]}");
        emit(sb.toString());
    }

    void commandResponseOk(long id, String text, boolean truncated) {
        emit("{\"type\":\"command_response\",\"id\":" + id
                + ",\"status\":\"ok\",\"text\":" + Json.quote(text)
                + ",\"truncated\":" + truncated + "}");
    }

    void commandResponseError(long id, String code, String message) {
        emit("{\"type\":\"command_response\",\"id\":" + id
                + ",\"status\":\"error\",\"code\":" + Json.quote(code)
                + ",\"message\":" + Json.quote(message) + "}");
    }

    void eventResponseOk(long id, List<String> messages) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"type\":\"event_response\",\"id\":").append(id);
        sb.append(",\"status\":\"ok\",\"messages\":[");
        boolean first = true;
        for (String message : messages) {
            if (!first) {
                sb.append(',');
            }
            first = false;
            sb.append(Json.quote(message));
        }
        sb.append("]}");
        emit(sb.toString());
    }

    void eventResponseError(long id, String code, String message) {
        emit("{\"type\":\"event_response\",\"id\":" + id
                + ",\"status\":\"error\",\"code\":" + Json.quote(code)
                + ",\"message\":" + Json.quote(message) + "}");
    }

    void fabricItemBehaviors(List<String> items) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"type\":\"fabric_item_behaviors\",\"items\":[");
        boolean first = true;
        for (String item : items) {
            if (!first) {
                sb.append(',');
            }
            first = false;
            sb.append(Json.quote(item));
        }
        sb.append("]}");
        emit(sb.toString());
    }

    void itemUseResponseOk(
            long id, String result, List<String> messages, List<ItemAction> actions) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"type\":\"item_use_response\",\"id\":").append(id);
        sb.append(",\"status\":\"ok\",\"result\":").append(Json.quote(result));
        sb.append(",\"messages\":[");
        boolean first = true;
        for (String message : messages) {
            if (!first) {
                sb.append(',');
            }
            first = false;
            sb.append(Json.quote(message));
        }
        sb.append("],\"actions\":[");
        first = true;
        for (ItemAction action : actions) {
            if (!first) {
                sb.append(',');
            }
            first = false;
            sb.append("{\"kind\":").append(Json.quote(action.kind));
            if (action.item != null) {
                sb.append(",\"item\":").append(Json.quote(action.item));
            }
            if (action.group != null) {
                sb.append(",\"group\":").append(Json.quote(action.group));
            }
            if (action.state != null) {
                sb.append(",\"state\":").append(Json.quote(action.state));
            }
            if (ItemAction.GIVE_ITEM.equals(action.kind)
                    || ItemAction.REMOVE_ITEM.equals(action.kind)) {
                sb.append(",\"count\":").append(action.count);
            }
            if (ItemAction.PLACE_BLOCK.equals(action.kind)) {
                sb.append(",\"pos\":[")
                        .append(action.pos[0]).append(',').append(action.pos[1]).append(',')
                        .append(action.pos[2]).append("],\"flags\":").append(action.flags);
            }
            if (ItemAction.COOLDOWN.equals(action.kind)) {
                sb.append(",\"ticks\":").append(action.ticks);
            }
            sb.append('}');
        }
        sb.append("]}");
        emit(sb.toString());
    }

    void itemUseResponseError(long id, String code, String message) {
        emit("{\"type\":\"item_use_response\",\"id\":" + id
                + ",\"status\":\"error\",\"code\":" + Json.quote(code)
                + ",\"message\":" + Json.quote(message) + "}");
    }

    void error(String code, String message, String modId, String stage, String className) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"type\":\"error\",\"code\":").append(Json.quote(code));
        sb.append(",\"message\":").append(Json.quote(message));
        if (modId != null) {
            sb.append(",\"mod\":").append(Json.quote(modId));
        }
        if (stage != null) {
            sb.append(",\"stage\":").append(Json.quote(stage));
        }
        if (className != null) {
            sb.append(",\"class\":").append(Json.quote(className));
        }
        sb.append('}');
        emit(sb.toString());
    }

    void emit(String line) {
        synchronized (this) {
            out.println(line);
            out.flush();
        }
    }

    void flush() {
        synchronized (this) {
            out.flush();
        }
    }
}
