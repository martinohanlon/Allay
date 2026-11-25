package com.allay.plugin;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * What the agent needs to know about the asking player, taken on the server's main thread when they type the command and sent with
 * the question. No Minecraft types, so it can be unit tested: the plugin class reads the player and fills this in.
 *
 * Item and biome ids are Minecraft's namespaced keys ("minecraft:iron_ingot"), the same ids the agent's graph uses.
 */
final class PlayerSnapshot {

    /** A player has 41 slots; the agent refuses more than 200 entries, so this is a ceiling, not a rule. */
    static final int MAX_ITEMS = 150;

    private final String name;
    private final Map<String, Integer> inventory = new LinkedHashMap<>();
    private String dimension;
    private String biome;
    private String holding;
    private Double x;
    private Double y;
    private Double z;
    private Double health;
    private Integer food;

    PlayerSnapshot(String name) {
        this.name = name;
    }

    /** Adds a stack. Stacks of the same item are merged; empty stacks and unnamed items (air) are ignored. */
    PlayerSnapshot item(String id, int count) {
        if (id == null || id.isBlank() || count <= 0 || id.equals("minecraft:air")) {
            return this;
        }
        if (inventory.size() < MAX_ITEMS || inventory.containsKey(id)) {
            inventory.merge(id, count, Integer::sum);
        }
        return this;
    }

    PlayerSnapshot where(String dimension, String biome, double x, double y, double z) {
        this.dimension = dimension;
        this.biome = biome;
        this.x = x;
        this.y = y;
        this.z = z;
        return this;
    }

    PlayerSnapshot vitals(double health, int food) {
        this.health = health;
        this.food = food;
        return this;
    }

    /** The item in the main hand; air or null means an empty hand and is left out. */
    PlayerSnapshot holding(String id) {
        this.holding = id == null || id.equals("minecraft:air") ? null : id;
        return this;
    }

    int distinctItems() {
        return inventory.size();
    }

    /** The JSON the agent's POST /ask takes as "state". The agent sets the uuid from the request, so none is sent here. */
    JsonObject toJson() {
        JsonObject json = new JsonObject();
        json.addProperty("name", name);
        if (dimension != null) {
            json.addProperty("dimension", dimension);
        }
        if (biome != null) {
            json.addProperty("biome", biome);
        }
        if (x != null) {
            json.addProperty("x", x);
            json.addProperty("y", y);
            json.addProperty("z", z);
        }
        if (health != null) {
            json.addProperty("health", health);
            json.addProperty("food", food);
        }
        if (holding != null) {
            json.addProperty("holding", holding);
        }
        JsonArray stacks = new JsonArray();
        inventory.forEach((id, count) -> {
            JsonObject stack = new JsonObject();
            stack.addProperty("id", id);
            stack.addProperty("count", count);
            stacks.add(stack);
        });
        json.add("inventory", stacks);
        return json;
    }
}
