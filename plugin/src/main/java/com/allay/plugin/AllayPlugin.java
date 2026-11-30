package com.allay.plugin;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.Bukkit;
import org.bukkit.Location;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;
import org.bukkit.inventory.ItemStack;
import org.bukkit.plugin.java.JavaPlugin;
import org.jetbrains.annotations.NotNull;

import java.io.IOException;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.UUID;

/**
 * Allay, the thin plugin: sends /allay questions, with a snapshot of the asking player, to the local agent service and shows the reply.
 * The snapshot is read here, on the main thread, because the command already runs there; the HTTP call runs off it, so a slow model never
 * stalls the game. The rules live in {@link AskGuard}, {@link Replies} and {@link PlayerSnapshot}; this class connects them to Bukkit.
 */
public final class AllayPlugin extends JavaPlugin {

    /** Stands in for the server console, which has no UUID. */
    private static final UUID CONSOLE_ID = new UUID(0L, 0L);

    private final AskGuard guard = new AskGuard();
    private AgentClient agent;
    private AgentLauncher launcher;
    private boolean configured;

    @Override
    public void onEnable() {
        saveDefaultConfig();
        String secret = getConfig().getString("shared-secret", "");
        configured = !secret.isBlank();
        if (!configured) {
            getLogger().warning("shared-secret is not set in config.yml; /allay will not work until it is (scripts/build-plugin writes it).");
        }
        agent = new AgentClient(
                getConfig().getString("agent-url", "http://127.0.0.1:8765"),
                secret,
                Duration.ofSeconds(getConfig().getLong("timeout-seconds", 120)));
        getLogger().info("Allay plugin enabled (agent: " + getConfig().getString("agent-url") + ")");
        if (configured && getConfig().getBoolean("agent-start.enabled", false)) {
            String dir = getConfig().getString("agent-start.working-dir", "");
            if (dir.isBlank() || getConfig().getStringList("agent-start.command").isEmpty()) {
                getLogger().warning("agent-start is enabled but its command or working-dir is not set; start the agent yourself (scripts/start-agent).");
            } else {
                launcher = new AgentLauncher(getConfig().getStringList("agent-start.command"), Path.of(dir),
                        getDataFolder().toPath().resolve("agent.log"), secret, agent);
                Bukkit.getScheduler().runTaskAsynchronously(this, this::startAgent);
            }
        }
    }

    @Override
    public void onDisable() {
        if (launcher != null) {
            launcher.stop();   // only an agent this plugin started; one started by hand is left running
        }
    }

    /** Off the main thread: start the agent if none is running, and say when it is ready (a model can take a while to load). */
    private void startAgent() {
        try {
            if (!launcher.startIfNeeded()) {
                getLogger().info("An agent is already running; using it.");
                return;
            }
            getLogger().info("Starting the agent (its log: " + getDataFolder().toPath().resolve("agent.log") + ")");
            if (launcher.awaitReady(Duration.ofSeconds(120))) {
                getLogger().info("The agent is ready.");
            } else if (isEnabled()) {
                getLogger().warning("The agent did not become ready. See agent.log; /allay will not answer until it does.");
            }
        } catch (IOException e) {
            getLogger().warning("Could not start the agent: " + e.getMessage() + " (start it yourself with scripts/start-agent)");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    @Override
    public boolean onCommand(@NotNull CommandSender sender, @NotNull Command command,
                             @NotNull String label, @NotNull String[] args) {
        if (command.getName().equalsIgnoreCase("allay-explain")) {
            return explain(sender);
        }
        if (!command.getName().equalsIgnoreCase("allay")) {
            return false;
        }
        Player player = sender instanceof Player p ? p : null;
        UUID id = player != null ? player.getUniqueId() : CONSOLE_ID;
        String question = AskGuard.question(args);

        switch (guard.begin(id, question, configured)) {
            case USAGE -> {
                sender.sendMessage(Component.text("Usage: /allay <question>", NamedTextColor.YELLOW));
                return true;
            }
            case TOO_LONG -> {
                sender.sendMessage(Component.text("That question is too long (max "
                        + AskGuard.MAX_QUESTION_LENGTH + " characters).", NamedTextColor.RED));
                return true;
            }
            case NOT_CONFIGURED -> {
                sender.sendMessage(Component.text("Allay is not configured yet. Ask an admin.", NamedTextColor.RED));
                return true;
            }
            case BUSY -> {
                sender.sendMessage(Component.text("Still thinking about your last question...", NamedTextColor.YELLOW));
                return true;
            }
            case ACCEPTED -> {
                // continue below
            }
        }

        // On the main thread, now: this is what the player holds at the moment they ask.
        var state = player == null ? null : snapshot(player).toJson();

        sender.sendMessage(Component.text("Allay: thinking...", NamedTextColor.GRAY));
        Bukkit.getScheduler().runTaskAsynchronously(this, () -> {
            Component reply;
            try {
                reply = format(agent.ask(id.toString(), question, state));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                reply = Component.text("Allay was interrupted.", NamedTextColor.RED);
            } catch (Exception e) {
                getLogger().warning("Request to the agent service failed: " + e);
                reply = Component.text("Allay is not available right now. Try again later.", NamedTextColor.RED);
            } finally {
                guard.finish(id);
            }
            Component message = reply;
            // Reply on the main thread; the player may have logged out in the meantime.
            Bukkit.getScheduler().runTask(this, () -> {
                CommandSender target = player == null ? sender : Bukkit.getPlayer(id);
                if (target != null) {
                    target.sendMessage(message);
                }
            });
        });
        return true;
    }

    /**
     * /allay-explain: asks the service for the player's book (their last answers and the sources behind them) and opens it. The service
     * keeps the history and lays out the pages; the book is opened, not given as an item.
     */
    private boolean explain(CommandSender sender) {
        if (!(sender instanceof Player player)) {
            sender.sendMessage(Component.text("Only a player can open the notes book.", NamedTextColor.RED));
            return true;
        }
        if (!configured) {
            sender.sendMessage(Component.text("Allay is not configured yet. Ask an admin.", NamedTextColor.RED));
            return true;
        }
        UUID id = player.getUniqueId();
        Bukkit.getScheduler().runTaskAsynchronously(this, () -> {
            ExplainBook book = null;
            Component failure = null;
            try {
                book = agent.explain(id.toString());
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                failure = Component.text("Allay was interrupted.", NamedTextColor.RED);
            } catch (Exception e) {
                getLogger().warning("Explain request to the agent failed: " + e);
                failure = Component.text("Allay is not available right now. Try again later.", NamedTextColor.RED);
            }
            ExplainBook result = book;
            Component message = failure;
            Bukkit.getScheduler().runTask(this, () -> {
                Player target = Bukkit.getPlayer(id);       // the player may have logged out in the meantime
                if (target == null) {
                    return;
                }
                if (message != null) {
                    target.sendMessage(message);
                } else if (result.isEmpty()) {
                    target.sendMessage(Component.text("Nothing to show yet. Ask something with /allay <question> first.", NamedTextColor.YELLOW));
                } else {
                    target.openBook(BookRender.book(result));
                }
            });
        });
        return true;
    }

    /** Reads the player. Main thread only. */
    private static PlayerSnapshot snapshot(Player player) {
        Location at = player.getLocation();
        PlayerSnapshot snap = new PlayerSnapshot(player.getName())
                .where(player.getWorld().getKey().asString(), player.getWorld().getBiome(at).key().asString(), at.getX(), at.getY(), at.getZ())
                .vitals(player.getHealth(), player.getFoodLevel())
                .holding(player.getInventory().getItemInMainHand().getType().key().asString());
        // main inventory, armor and off hand
        for (ItemStack stack : player.getInventory().getContents()) {
            if (stack != null) {
                snap.item(stack.getType().key().asString(), stack.getAmount());
            }
        }
        return snap;
    }

    /** The answer as gold chat lines, one component line per line of text. */
    private static Component format(String answer) {
        List<String> lines = Replies.lines(answer);
        Component text = Component.empty();
        for (int i = 0; i < lines.size(); i++) {
            text = text.append(Component.text(lines.get(i), NamedTextColor.GOLD));
            if (i < lines.size() - 1) {
                text = text.append(Component.newline());
            }
        }
        return text;
    }
}
