package com.allay.plugin;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Runs the real client against a small local HTTP server standing in for the agent service. */
class AgentClientTest {

    private HttpServer server;
    private final AtomicReference<String> method = new AtomicReference<>();
    private final AtomicReference<String> path = new AtomicReference<>();
    private final AtomicReference<String> key = new AtomicReference<>();
    private final AtomicReference<String> contentType = new AtomicReference<>();
    private final AtomicReference<String> body = new AtomicReference<>();

    private volatile int status = 200;
    private volatile String reply = "{\"requestId\":\"abc\",\"answer\":\"Smelt raw iron.\",\"status\":\"ok\"}";
    private volatile long delayMillis = 0;

    @BeforeEach
    void start() throws IOException {
        server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        server.createContext("/", this::handle);
        server.start();
    }

    @AfterEach
    void stop() {
        server.stop(0);
    }

    private void handle(HttpExchange ex) throws IOException {
        method.set(ex.getRequestMethod());
        path.set(ex.getRequestURI().getPath());
        key.set(ex.getRequestHeaders().getFirst("X-Agent-Secret"));
        contentType.set(ex.getRequestHeaders().getFirst("Content-Type"));
        body.set(new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
        try {
            Thread.sleep(delayMillis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        byte[] out = reply.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().add("Content-Type", "application/json");
        ex.sendResponseHeaders(status, out.length);
        ex.getResponseBody().write(out);
        ex.close();
    }

    private String baseUrl() {
        return "http://127.0.0.1:" + server.getAddress().getPort();
    }

    private AgentClient client(String base, Duration timeout) {
        return new AgentClient(base, "secret-123", timeout);
    }

    private static final String UUID1 = "11111111-2222-3333-4444-555555555555";

    @Test
    void returnsTheAnswerText() throws Exception {
        assertEquals("Smelt raw iron.", client(baseUrl(), Duration.ofSeconds(5)).ask(UUID1, "how?", null));
    }

    @Test
    void postsJsonToAskWithTheSecretAndTheSnapshot() throws Exception {
        JsonObject state = new PlayerSnapshot("Steve").item("minecraft:iron_ingot", 3).toJson();
        client(baseUrl(), Duration.ofSeconds(5)).ask(UUID1, "What am I missing for an iron pickaxe?", state);
        assertEquals("POST", method.get());
        assertEquals("/ask", path.get());
        assertEquals("secret-123", key.get());
        assertTrue(contentType.get().startsWith("application/json"));
        JsonObject sent = new Gson().fromJson(body.get(), JsonObject.class);
        assertEquals(UUID1, sent.get("playerUuid").getAsString());
        assertEquals("What am I missing for an iron pickaxe?", sent.get("question").getAsString());
        assertEquals("Steve", sent.getAsJsonObject("state").get("name").getAsString());
        assertEquals("minecraft:iron_ingot",
                sent.getAsJsonObject("state").getAsJsonArray("inventory").get(0).getAsJsonObject().get("id").getAsString());
        assertEquals(3, sent.size());
    }

    @Test
    void theConsoleSendsNoState() throws Exception {
        client(baseUrl(), Duration.ofSeconds(5)).ask("00000000-0000-0000-0000-000000000000", "hi", null);
        assertFalse(new Gson().fromJson(body.get(), JsonObject.class).has("state"));
    }

    @Test
    void escapesQuotesAndNewlinesInTheQuestion() throws Exception {
        String question = "say \"hi\"\nthen \\ done é";
        client(baseUrl(), Duration.ofSeconds(5)).ask(UUID1, question, null);
        assertEquals(question, new Gson().fromJson(body.get(), JsonObject.class).get("question").getAsString());
    }

    @Test
    void aTrailingSlashOnTheBaseUrlIsIgnored() throws Exception {
        client(baseUrl() + "///", Duration.ofSeconds(5)).ask(UUID1, "q", null);
        assertEquals("/ask", path.get());
    }

    @Test
    void anAnswerWithSeveralLinesIsReturnedWhole() throws Exception {
        reply = "{\"requestId\":\"x\",\"answer\":\"- one\\n- two\"}";
        assertEquals("- one\n- two", client(baseUrl(), Duration.ofSeconds(5)).ask(UUID1, "q", null));
    }

    @Test
    void aWrongSecretIsAnError() {
        status = 401;
        reply = "{\"detail\":\"bad or missing secret\"}";
        IOException e = assertThrows(IOException.class, () -> client(baseUrl(), Duration.ofSeconds(5)).ask(UUID1, "q", null));
        assertTrue(e.getMessage().contains("401"));
    }

    @Test
    void aServerErrorIsAnError() {
        status = 500;
        assertThrows(IOException.class, () -> client(baseUrl(), Duration.ofSeconds(5)).ask(UUID1, "q", null));
    }

    @Test
    void aBodyThatIsNotJsonJsonWithoutAnAnswerOrANonStringAnswerIsAnIoError() {
        for (String bad : new String[]{"<html>oops</html>", "{\"requestId\":\"x\"}", "{\"answer\":{\"text\":\"nested\"}}", ""}) {
            reply = bad;
            assertThrows(IOException.class, () -> client(baseUrl(), Duration.ofSeconds(5)).ask(UUID1, "q", null), bad);
        }
    }

    @Test
    void aSlowAgentTimesOut() {
        delayMillis = 1500;
        long started = System.nanoTime();
        assertThrows(IOException.class, () -> client(baseUrl(), Duration.ofMillis(300)).ask(UUID1, "q", null));
        long tookMillis = (System.nanoTime() - started) / 1_000_000;
        assertTrue(tookMillis < 1400, "should give up near the timeout, not wait for the reply (took " + tookMillis + " ms)");
    }

    private static final String BOOK = "{\"title\":\"Allay notes\",\"author\":\"Allay\",\"pages\":["
            + "{\"lines\":[{\"text\":\"Allay notes\"},{\"text\":\"1. How?\",\"goto\":2}]},"
            + "{\"lines\":[{\"text\":\"- wiki: Tutorial:Mining\",\"url\":\"https://minecraft.wiki/w/Tutorial:Mining\"}]}]}";

    @Test
    void explainPostsThePlayerUuidToExplainWithTheSharedSecret() throws Exception {
        reply = BOOK;
        client(baseUrl(), Duration.ofSeconds(5)).explain(UUID1);
        assertEquals("POST", method.get());
        assertEquals("/explain", path.get());
        assertEquals("secret-123", key.get());
        assertTrue(contentType.get().startsWith("application/json"));
        JsonObject sent = new Gson().fromJson(body.get(), JsonObject.class);
        assertEquals(UUID1, sent.get("playerUuid").getAsString());
        assertEquals(1, sent.size());
    }

    @Test
    void explainReturnsTheBookAndAcceptsOneWithNoPages() throws Exception {
        reply = BOOK;
        ExplainBook book = client(baseUrl(), Duration.ofSeconds(5)).explain(UUID1);
        assertEquals(2, book.pages().size());
        assertEquals(2, book.pages().get(0).get(1).jumpTo());
        assertEquals("https://minecraft.wiki/w/Tutorial:Mining", book.pages().get(1).get(0).url());
        reply = "{\"title\":\"Allay notes\",\"author\":\"Allay\",\"pages\":[]}";
        assertTrue(client(baseUrl(), Duration.ofSeconds(5)).explain(UUID1).isEmpty());
    }

    @Test
    void explainFailsLikeAskDoes() {
        status = 401;
        assertThrows(IOException.class, () -> client(baseUrl(), Duration.ofSeconds(5)).explain(UUID1));
        status = 200;
        reply = "<html>oops</html>";
        assertThrows(IOException.class, () -> client(baseUrl(), Duration.ofSeconds(5)).explain(UUID1));
        reply = "{\"answer\":\"not a book\"}";
        assertThrows(IOException.class, () -> client(baseUrl(), Duration.ofSeconds(5)).explain(UUID1));
    }

    @Test
    void aTrailingSlashOnTheBaseUrlIsIgnoredForExplainToo() throws Exception {
        reply = BOOK;
        client(baseUrl() + "//", Duration.ofSeconds(5)).explain(UUID1);
        assertEquals("/explain", path.get());
    }

    @Test
    void anAgentThatIsNotRunningIsAnIoError() {
        int closedPort = server.getAddress().getPort();
        server.stop(0);
        assertThrows(IOException.class, () -> client("http://127.0.0.1:" + closedPort, Duration.ofSeconds(2)).ask(UUID1, "q", null));
    }
}
