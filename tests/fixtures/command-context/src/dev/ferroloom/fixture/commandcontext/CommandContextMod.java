package dev.ferroloom.fixture.commandcontext;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;

import net.minecraft.commands.Commands;
import net.minecraft.network.chat.Component;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.permissions.PermissionCheck;
import net.minecraft.server.permissions.Permissions;
import net.minecraft.stats.Stats;

/** Fixture exercising command player context, statistics and source permissions. */
public final class CommandContextMod implements ModInitializer {
    private static volatile ServerPlayer remembered;

    private static Component text(String value) {
        return Component.literal(value);
    }

    @Override
    public void onInitialize() {
        CommandRegistrationCallback.EVENT.register((dispatcher, registry, selection) -> {
            dispatcher.register(Commands.literal("playtime").executes(ctx -> {
                ServerPlayer player = ctx.getSource().getPlayerOrException();
                int ticks = player.getStats().getValue(Stats.CUSTOM.get(Stats.PLAY_TIME));
                long totalSeconds = ticks / 20L;
                long hours = totalSeconds / 3600L;
                long minutes = (totalSeconds % 3600L) / 60L;
                String formatted = String.format("%02d:%02d", hours, minutes);
                ctx.getSource().sendSuccess(() -> text("Playtime: " + formatted), false);
                return 1;
            }));
            dispatcher.register(Commands.literal("restricted")
                    .requires(Commands.hasPermission(new PermissionCheck.Require(Permissions.COMMANDS_OWNER)))
                    .executes(ctx -> {
                        ServerPlayer player = ctx.getSource().getPlayerOrException();
                        ctx.getSource().sendSuccess(
                                () -> text("restricted-ok:" + player.getScoreboardName()), false);
                        return 1;
                    }));
            dispatcher.register(Commands.literal("playerinfo").executes(ctx -> {
                ServerPlayer player = ctx.getSource().getPlayerOrException();
                int ticks = player.getStats().getValue(Stats.CUSTOM.get(Stats.PLAY_TIME));
                ctx.getSource().sendSuccess(() -> text(
                        "playerinfo:" + player.getScoreboardName() + ":"
                                + player.getUUID() + ":" + ticks), false);
                return 1;
            }));
            dispatcher.register(Commands.literal("levels").executes(ctx -> {
                ServerPlayer player = ctx.getSource().getPlayerOrException();
                boolean sourceOp = ctx.getSource().permissions()
                        .hasPermission(Permissions.COMMANDS_OWNER);
                boolean playerOp = player.permissions()
                        .hasPermission(Permissions.COMMANDS_OWNER);
                ctx.getSource().sendSuccess(() -> text(
                        "levels:source=" + sourceOp + ",player=" + playerOp), false);
                return 1;
            }));
            dispatcher.register(Commands.literal("otherstat").executes(ctx -> {
                ServerPlayer player = ctx.getSource().getPlayerOrException();
                int value = player.getStats().getValue(Stats.CUSTOM.get(Stats.JUMP));
                ctx.getSource().sendSuccess(() -> text("otherstat:" + value), false);
                return 1;
            }));
            dispatcher.register(Commands.literal("unsupported").executes(ctx -> {
                ServerPlayer player = ctx.getSource().getPlayerOrException();
                player.level();
                return 1;
            }));
            dispatcher.register(Commands.literal("playerid").executes(ctx -> {
                ServerPlayer player = ctx.getSource().getPlayerOrException();
                int id = player.getId();
                ctx.getSource().sendSuccess(() -> text("playerid:" + id), false);
                return 1;
            }));
            dispatcher.register(Commands.literal("remember").executes(ctx -> {
                ServerPlayer player = ctx.getSource().getPlayerOrException();
                remembered = player;
                ctx.getSource().sendSuccess(
                        () -> text("remembered:" + player.getScoreboardName()), false);
                return 1;
            }));
            dispatcher.register(Commands.literal("stale").executes(ctx -> {
                ServerPlayer previous = remembered;
                if (previous == null) {
                    ctx.getSource().sendFailure(text("no remembered player"));
                    return 0;
                }
                String name = previous.getScoreboardName();
                ctx.getSource().sendSuccess(() -> text("stale:" + name), false);
                return 1;
            }));
        });
    }
}
