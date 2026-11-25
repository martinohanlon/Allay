package com.allay.plugin;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class PlayerSnapshotTest {

    @Test
    void aFullSnapshotHasTheFieldsTheAgentReads() {
        JsonObject json = new PlayerSnapshot("Steve")
                .where("minecraft:overworld", "minecraft:plains", 112.4, 68.0, -203.9)
                .vitals(18.5, 17)
                .holding("minecraft:stone_pickaxe")
                .item("minecraft:iron_ingot", 3)
                .toJson();
        assertEquals("Steve", json.get("name").getAsString());
        assertEquals("minecraft:overworld", json.get("dimension").getAsString());
        assertEquals("minecraft:plains", json.get("biome").getAsString());
        assertEquals(112.4, json.get("x").getAsDouble());
        assertEquals(68.0, json.get("y").getAsDouble());
        assertEquals(-203.9, json.get("z").getAsDouble());
        assertEquals(18.5, json.get("health").getAsDouble());
        assertEquals(17, json.get("food").getAsInt());
        assertEquals("minecraft:stone_pickaxe", json.get("holding").getAsString());
        JsonObject stack = json.getAsJsonArray("inventory").get(0).getAsJsonObject();
        assertEquals("minecraft:iron_ingot", stack.get("id").getAsString());
        assertEquals(3, stack.get("count").getAsInt());
    }

    @Test
    void noUuidIsSentBecauseTheAgentTakesItFromTheRequest() {
        assertFalse(new PlayerSnapshot("Steve").toJson().has("uuid"));
    }

    @Test
    void stacksOfTheSameItemAreMerged() {
        JsonArray inv = new PlayerSnapshot("Steve")
                .item("minecraft:cobblestone", 64).item("minecraft:stick", 2).item("minecraft:cobblestone", 20)
                .toJson().getAsJsonArray("inventory");
        assertEquals(2, inv.size());
        assertEquals("minecraft:cobblestone", inv.get(0).getAsJsonObject().get("id").getAsString());
        assertEquals(84, inv.get(0).getAsJsonObject().get("count").getAsInt());
    }

    @Test
    void emptyStacksAirAndBlankIdsAreIgnored() {
        PlayerSnapshot snap = new PlayerSnapshot("Steve")
                .item("minecraft:air", 1).item("", 3).item(null, 3).item("minecraft:stick", 0).item("minecraft:stick", -2);
        assertEquals(0, snap.distinctItems());
        assertTrue(snap.toJson().getAsJsonArray("inventory").isEmpty());
    }

    @Test
    void anEmptyHandIsLeftOut() {
        assertFalse(new PlayerSnapshot("Steve").holding("minecraft:air").toJson().has("holding"));
        assertFalse(new PlayerSnapshot("Steve").holding(null).toJson().has("holding"));
    }

    @Test
    void whatWasNotSetIsLeftOutNotSentAsZero() {
        JsonObject json = new PlayerSnapshot("Console-less").toJson();
        assertFalse(json.has("x") || json.has("health") || json.has("biome") || json.has("dimension"));
    }

    @Test
    void thereIsACeilingOnDistinctItemsButAHeldItemStillAddsUp() {
        PlayerSnapshot snap = new PlayerSnapshot("Steve");
        for (int i = 0; i < PlayerSnapshot.MAX_ITEMS + 50; i++) {
            snap.item("minecraft:item_" + i, 1);
        }
        snap.item("minecraft:item_0", 5);
        assertEquals(PlayerSnapshot.MAX_ITEMS, snap.distinctItems());
        assertEquals(6, snap.toJson().getAsJsonArray("inventory").get(0).getAsJsonObject().get("count").getAsInt());
    }
}
