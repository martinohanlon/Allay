package com.allay.plugin;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Starts a real child process (a one-file Java program stands in for the agent) and a local HTTP server stands in for its /health. */
class AgentLauncherTest {

    private static final String JAVA = Path.of(System.getProperty("java.home"), "bin", "java").toString();

    @TempDir
    Path dir;
    private HttpServer server;
    private volatile int healthStatus = 503;
    private AgentClient client;
    private AgentLauncher launcher;

    @BeforeEach
    void start() throws IOException {
        server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        server.createContext("/health", ex -> {
            ex.sendResponseHeaders(healthStatus, -1);
            ex.close();
        });
        server.start();
        client = new AgentClient("http://127.0.0.1:" + server.getAddress().getPort(), "s3cret", Duration.ofSeconds(5));
    }

    @AfterEach
    void stop() {
        if (launcher != null) {
            launcher.stop();
        }
        server.stop(0);
    }

    private AgentLauncher launcher(List<String> command, Path workingDir) {
        launcher = new AgentLauncher(command, workingDir, dir.resolve("logs").resolve("agent.log"), "s3cret", client);
        return launcher;
    }

    private void childProgram() throws IOException {
        Files.writeString(dir.resolve("Child.java"),
                "public class Child { public static void main(String[] a) throws Exception {"
                        + " System.out.println(\"secret=\" + System.getenv(\"ALLAY_SECRET\") + \" dir=\" + new java.io.File(\"\").getAbsoluteFile().getName());"
                        + " System.out.flush(); Thread.sleep(60000); } }");
    }

    private static boolean waitFor(java.util.function.BooleanSupplier condition) throws InterruptedException {
        for (int i = 0; i < 80; i++) {
            if (condition.getAsBoolean()) {
                return true;
            }
            Thread.sleep(250);
        }
        return false;
    }

    @Test
    void healthyIsTrueOnlyWhenTheAgentAnswers200() {
        assertFalse(client.healthy());
        healthStatus = 200;
        assertTrue(client.healthy());
        server.stop(0);
        assertFalse(client.healthy(), "an agent that is not there is not healthy, and nothing is thrown");
    }

    @Test
    void anAgentThatIsAlreadyRunningIsLeftAlone() throws Exception {
        healthStatus = 200;
        assertFalse(launcher(List.of(JAVA, "Child.java"), dir).startIfNeeded());
        assertFalse(launcher.running());
        assertFalse(Files.exists(dir.resolve("logs")), "nothing was started, so nothing was logged");
    }

    @Test
    void itStartsTheAgentWithTheSecretInItsEnvironmentAndLogsItsOutput() throws Exception {
        childProgram();
        assertTrue(launcher(List.of(JAVA, "Child.java"), dir).startIfNeeded());
        assertTrue(launcher.running());
        Path log = dir.resolve("logs").resolve("agent.log");
        assertTrue(waitFor(() -> readLog(log).contains("secret=s3cret")), "the child should have seen the secret: " + readLog(log));
        assertTrue(readLog(log).contains("dir=" + dir.getFileName()), "and run in the working folder");
    }

    @Test
    void stopEndsTheAgentItStarted() throws Exception {
        childProgram();
        launcher(List.of(JAVA, "Child.java"), dir).startIfNeeded();
        assertTrue(launcher.running());
        launcher.stop();
        assertFalse(launcher.running());
        launcher.stop();   // a second stop is harmless
    }

    @Test
    void awaitReadyWaitsForHealthAndGivesUpWhenTheProcessDies() throws Exception {
        launcher(List.of(JAVA, "--version"), dir).startIfNeeded();      // exits at once
        assertFalse(launcher.awaitReady(Duration.ofSeconds(10)));
        healthStatus = 200;
        assertTrue(launcher.awaitReady(Duration.ofSeconds(5)));
    }

    @Test
    void aBadCommandOrFolderIsAnErrorWithAMessage() {
        assertThrows(IOException.class, () -> launcher(List.of(), dir).startIfNeeded());
        IOException e = assertThrows(IOException.class, () -> launcher(List.of(JAVA, "x"), dir.resolve("missing")).startIfNeeded());
        assertTrue(e.getMessage().contains("working-dir"));
        assertThrows(IOException.class, () -> launcher(List.of("no-such-program-allay"), dir).startIfNeeded());
    }

    private static String readLog(Path log) {
        try {
            return Files.exists(log) ? Files.readString(log) : "";
        } catch (IOException e) {
            return "";
        }
    }
}
