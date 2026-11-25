"""Shared fixtures: one real graph, built once from the Paper jar into a temp folder. Tests that need it are skipped without the jar."""
import os

os.environ["ALLAY_NO_ENV_FILE"] = "1"          # a developer's own .env must not change what the tests expect; set before anything reads it

import pytest  # noqa: E402

from agent.graph import Graph  # noqa: E402
from graph import build, recipes

needs_jar = pytest.mark.skipif(not recipes.DEFAULT_JAR.exists(), reason="Paper jar not downloaded (scripts/get-server)")


@pytest.fixture(scope="session")
def graph(tmp_path_factory):
    if not recipes.DEFAULT_JAR.exists():
        pytest.skip("Paper jar not downloaded (scripts/get-server)")
    path = tmp_path_factory.mktemp("agent-store") / "world.rl"
    assert build.main(["--out", str(path)]) == 0
    g = Graph(path)
    yield g
    g.close()
