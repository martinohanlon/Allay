package com.allay.plugin;

import org.bukkit.configuration.file.YamlConfiguration;
import org.bukkit.plugin.java.JavaPlugin;
import org.junit.jupiter.api.Test;

import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Checks plugin.yml and config.yml as they will be packaged, without starting a server. */
class PluginDescriptorTest {

    private static YamlConfiguration load(String resource) throws Exception {
        try (InputStream in = PluginDescriptorTest.class.getResourceAsStream("/" + resource)) {
            assertNotNull(in, resource + " is missing from the plugin");
            return YamlConfiguration.loadConfiguration(new InputStreamReader(in, StandardCharsets.UTF_8));
        }
    }

    @Test
    void nameAndMainClass() throws Exception {
        YamlConfiguration yml = load("plugin.yml");
        assertEquals("Allay", yml.getString("name"));
        Class<?> main = Class.forName(yml.getString("main"), false, getClass().getClassLoader());
        assertTrue(JavaPlugin.class.isAssignableFrom(main), "main must extend JavaPlugin");
        assertEquals(AllayPlugin.class, main);
    }

    @Test
    void versionIsFilledInFromTheBuild() throws Exception {
        String version = load("plugin.yml").getString("version");
        assertEquals(System.getProperty("projectVersion"), version);
        assertTrue(version.matches("\\d+\\.\\d+\\.\\d+.*"), "version should look like 1.2.3, got " + version);
    }

    @Test
    void apiVersionMatchesTheMinecraftVersionOfThePaperApi() throws Exception {
        String[] parts = System.getProperty("paperApiVersion").split("\\.");     // for example 26.2.build.129-stable
        assertEquals(parts[0] + "." + parts[1], load("plugin.yml").getString("api-version"));
    }

    @Test
    void theAskAndExplainCommandsAreDeclaredWithTheirPermissionsGrantedToEveryone() throws Exception {
        YamlConfiguration yml = load("plugin.yml");
        assertEquals(Set.of("allay", "allay-explain"), yml.getConfigurationSection("commands").getKeys(false));
        assertEquals("allay.explain", yml.getString("commands.allay-explain.permission"));
        assertEquals("/allay-explain", yml.getString("commands.allay-explain.usage"));
        assertTrue(yml.getStringList("commands.allay-explain.aliases").isEmpty(), "no aliases: the old /agent-explain name is gone");
        assertEquals("true", String.valueOf(yml.get("permissions.allay.explain.default")));
        assertEquals("allay.ask", yml.getString("commands.allay.permission"));
        assertEquals("/allay <question>", yml.getString("commands.allay.usage"));
        assertEquals("true", String.valueOf(yml.get("permissions.allay.ask.default")));
        assertTrue(yml.getStringList("commands.allay.aliases").isEmpty(), "no aliases: the old /agent name is gone");
    }

    @Test
    void defaultConfigPointsAtTheLocalServiceAndShipsNoSecret() throws Exception {
        YamlConfiguration cfg = load("config.yml");
        assertEquals("http://127.0.0.1:8765", cfg.getString("agent-url"));
        assertEquals("", cfg.getString("shared-secret"), "the packaged config must never contain a real secret");
        assertTrue(cfg.getLong("timeout-seconds") >= 60, "a local model on a CPU needs more than a few seconds");
    }

    @Test
    void startingTheAgentFromThePluginIsOffUntilTheInstallerTurnsItOn() throws Exception {
        YamlConfiguration cfg = load("config.yml");
        assertFalse(cfg.getBoolean("agent-start.enabled"), "off by default: the installer fills in the command for this machine");
        assertTrue(cfg.getStringList("agent-start.command").isEmpty());
        assertEquals("", cfg.getString("agent-start.working-dir"));
    }

    @Test
    void theStartBlockTheInstallerWritesIsReadBackIntact() {
        // the exact shape scripts/install writes: single-quoted strings, so a Windows path and an apostrophe survive
        String written = "agent-start:\n  enabled: true\n"
                + "  command: ['C:\\Users\\M O''Brien\\.venv\\Scripts\\python.exe', '-m', 'agent.service']\n"
                + "  working-dir: 'C:\\allay'\n";
        YamlConfiguration cfg = YamlConfiguration.loadConfiguration(new java.io.StringReader(written));
        assertTrue(cfg.getBoolean("agent-start.enabled"));
        assertEquals(java.util.List.of("C:\\Users\\M O'Brien\\.venv\\Scripts\\python.exe", "-m", "agent.service"), cfg.getStringList("agent-start.command"));
        assertEquals("C:\\allay", cfg.getString("agent-start.working-dir"));
    }
}
