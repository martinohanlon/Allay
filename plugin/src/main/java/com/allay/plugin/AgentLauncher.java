package com.allay.plugin;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.TimeUnit;

/**
 * Starts the agent service as a child process of the server, so installing Allay on an existing server needs no second thing to start.
 * It only starts what is not already running (someone may have started the agent by hand), and it only stops what it started. The shared
 * secret goes to the child in its environment, from the plugin's own config, so there is one place to set it. Blocking calls: not for the
 * main thread.
 */
final class AgentLauncher {

    private final List<String> command;
    private final Path workingDir;
    private final Path logFile;
    private final String secret;
    private final AgentClient client;
    private volatile Process process;

    AgentLauncher(List<String> command, Path workingDir, Path logFile, String secret, AgentClient client) {
        this.command = List.copyOf(command);
        this.workingDir = workingDir;
        this.logFile = logFile;
        this.secret = secret;
        this.client = client;
    }

    /** True when this launcher started the agent and it is still running. */
    boolean running() {
        Process p = process;
        return p != null && p.isAlive();
    }

    /** Starts the agent unless one already answers. Returns false (and starts nothing) when one does. */
    boolean startIfNeeded() throws IOException {
        if (client.healthy()) {
            return false;
        }
        if (command.isEmpty()) {
            throw new IOException("agent-start.command is empty");
        }
        if (!Files.isDirectory(workingDir)) {
            throw new IOException("agent-start.working-dir is not a folder: " + workingDir);
        }
        Files.createDirectories(logFile.toAbsolutePath().getParent());
        ProcessBuilder builder = new ProcessBuilder(command)
                .directory(workingDir.toFile())
                .redirectErrorStream(true)
                .redirectOutput(ProcessBuilder.Redirect.appendTo(logFile.toFile()));
        builder.environment().put("ALLAY_SECRET", secret);
        process = builder.start();
        return true;
    }

    /** Waits until the agent answers. False if it exits first or the time runs out. */
    boolean awaitReady(Duration limit) throws InterruptedException {
        long deadline = System.nanoTime() + limit.toNanos();
        while (System.nanoTime() < deadline) {
            if (client.healthy()) {
                return true;
            }
            Process p = process;
            if (p != null && !p.isAlive()) {
                return false;
            }
            Thread.sleep(500);
        }
        return false;
    }

    /** Stops the agent this launcher started (and anything it started: on Windows the venv's python.exe launches the real one). */
    void stop() {
        Process p = process;
        if (p == null) {
            return;
        }
        p.descendants().forEach(ProcessHandle::destroy);
        p.destroy();
        try {
            if (!p.waitFor(5, TimeUnit.SECONDS)) {
                p.descendants().forEach(ProcessHandle::destroyForcibly);
                p.destroyForcibly();
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            p.destroyForcibly();
        }
        process = null;
    }
}
