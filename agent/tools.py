"""The tools the model may call: one definition each (name, description, parameters, function, size budget).

The same definition describes the tool to the model and runs it. Descriptions are short because the model reads them on every question.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .budget import DEFAULT_BUDGET
from .graph import Graph
from .live import tool_my_state
from .names import KIND_NAMES
from .wiki import WIKI_BUDGET, tool_search_wiki
from .recipes import WHAT_BUDGET, tool_get_recipes, tool_what_do_i_need
from .world import tool_find, tool_where_to_find


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable[[Graph, dict], Any]
    budget: int = DEFAULT_BUDGET   # characters of JSON the result may use (see budget.fit)
    needs_wiki: bool = False       # only offered to the model when the store holds wiki chunks (scripts/build-wiki was run)

    def spec(self) -> dict:
        """The tool in the function-calling format Ollama (and OpenAI) take."""
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}


def _name_param(description: str) -> dict:
    return {"type": "object", "properties": {"name": {"type": "string", "description": description}},
            "required": ["name"], "additionalProperties": False}


TOOLS: list[Tool] = [
    Tool("get_recipes",
         "How to craft or smelt ONE item: station, ingredients and layout. Give the item that is the RESULT.",
         _name_param("item name"), tool_get_recipes),
    Tool("what_do_i_need",
         "The whole route to make an item from raw materials: ordered steps, the materials to gather and where to get each. "
         "Use for 'what do I need for X', 'what am I missing' or 'from scratch'. It already subtracts what the player holds.",
         {"type": "object", "properties": {"name": {"type": "string", "description": "item name"},
                                           "quantity": {"type": "integer", "description": "how many (default 1)"}},
          "required": ["name"], "additionalProperties": False},
         tool_what_do_i_need, budget=WHAT_BUDGET),
    Tool("where_to_find",
         "Where something is and how it is got: what mines or drops an item, the TOOL needed to mine a block, ore heights and biomes, "
         "where a mob spawns and what it DROPS, what a biome or structure has.",
         _name_param("item, block, mob, biome or structure"), tool_where_to_find),
    Tool("my_state",
         "The asking player's own inventory, what they hold in hand, their position, biome, health and food. "
         "Use for 'what do I have', 'where am I'. No arguments: it is always the player who asked.",
         {"type": "object", "properties": {}, "additionalProperties": False}, tool_my_state),
    Tool("search_wiki",
         "Passages from the Minecraft Wiki tutorials, for how-to, tips, why and what-is questions: starting out, surviving the first night, "
         "mining safely, shelters, food and hunger, smelting, the Nether portal, trading. NOT for recipes, drops, spawns or ore heights.",
         {"type": "object", "properties": {"query": {"type": "string", "description": "the question, in a few words"}},
          "required": ["query"], "additionalProperties": False},
         tool_search_wiki, budget=WIKI_BUDGET, needs_wiki=True),
    Tool("find",
         "Search names of items, blocks, mobs, biomes and structures. Typos are fine. Use only when another tool says a name is unknown or ambiguous.",
         {"type": "object", "properties": {"query": {"type": "string", "description": "words from the name"},
                                           "kind": {"type": "string", "enum": list(KIND_NAMES), "description": "only this kind (optional)"}},
          "required": ["query"], "additionalProperties": False},
         tool_find),
]
TOOLS_BY_NAME = {t.name: t for t in TOOLS}
