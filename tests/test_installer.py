"""The installer: reading a server folder, finding the game-data jar, pulling models, installing the plugin, and the whole flow with the slow
and outside parts replaced. Nothing here downloads, starts Ollama or touches a real server."""
import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

import httpx
import pytest

from installer import main as inst
from installer import ollama, plugin
from installer.serverinfo import InstallError, detect, find_game_data_jar, has_game_data, parse_version, read_version


def make_jar(path: Path, entries: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path


DATA = {"data/minecraft/recipe/stick.json": b"{}", "version.json": b"{}"}


def paper_server(tmp_path: Path, version: str = "26.2") -> Path:
    s = tmp_path / "srv"
    (s / "config").mkdir(parents=True)
    (s / "config" / "paper-global.yml").write_text("x")
    (s / "server.properties").write_text("")
    (s / "version_history.json").write_text(json.dumps({"currentVersion": f"{version}-135-abcdef (MC: {version})"}))
    return s


# ----------------------------------------------------------------------------- the server folder

def test_versions_compare_the_way_minecraft_numbers_them():
    assert parse_version("26.2") == (26, 2) and parse_version("1.21.4") == (1, 21, 4) and parse_version("26.2-rc1") == (26, 2)
    assert parse_version("1.21.4") < parse_version("26.2") < parse_version("26.10")
    with pytest.raises(ValueError):
        parse_version("latest")


def test_the_version_comes_from_paper_s_history_else_the_log(tmp_path):
    s = paper_server(tmp_path, "1.21.4")
    assert read_version(s) == "1.21.4"
    (s / "version_history.json").unlink()
    (s / "logs").mkdir()
    (s / "logs" / "latest.log").write_text("[x] Starting minecraft server version 1.21.1\n[y] Starting minecraft server version 26.2\n")
    assert read_version(s) == "26.2"
    (s / "logs" / "latest.log").unlink()
    assert read_version(s) is None


def test_paper_is_recognised_and_can_run_plugins(tmp_path):
    info = detect(paper_server(tmp_path))
    assert info.flavor == "paper" and info.mc_version == "26.2" and info.can_run_plugins and info.notes == []
    assert info.plugins_dir == tmp_path / "srv" / "plugins"


@pytest.mark.parametrize("marker, flavor, runs", [("purpur.yml", "purpur", True), ("spigot.yml", "spigot", True), ("bukkit.yml", "bukkit", True),
                                                   ("fabric-server-launch.properties", "unknown", False)])
def test_other_flavours(tmp_path, marker, flavor, runs):
    s = tmp_path / "s"
    s.mkdir()
    (s / "server.properties").write_text("")
    (s / marker).write_text("")
    info = detect(s)
    assert info.flavor == flavor and info.can_run_plugins is runs and info.notes
    assert ("only been tried on Paper" in " ".join(info.notes)) == (runs and flavor != "paper")


def test_folia_is_refused_and_a_folder_that_is_not_a_server_is_an_error(tmp_path):
    s = paper_server(tmp_path)
    make_jar(s / "versions" / "26.2" / "folia-26.2.jar", {})
    assert detect(s).flavor == "folia" and not detect(s).can_run_plugins
    (tmp_path / "empty").mkdir()
    with pytest.raises(InstallError, match="does not look like"):
        detect(tmp_path / "empty")
    with pytest.raises(InstallError, match="not a folder"):
        detect(tmp_path / "nope")


# ----------------------------------------------------------------------------- the game-data jar

def test_the_merged_jar_paper_keeps_in_versions_is_found(tmp_path):
    s = paper_server(tmp_path)
    jar = make_jar(s / "versions" / "26.2" / "paper-26.2.jar", DATA)
    make_jar(s / "paper-26.2-135.jar", {"META-INF/versions.list": b""})       # the launcher has no data
    assert has_game_data(jar) and find_game_data_jar(s, tmp_path / "x") == jar


def test_a_vanilla_bundler_is_opened_and_the_inner_jar_used(tmp_path):
    s = tmp_path / "van"
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("data/minecraft/recipe/stick.json", "{}")
    make_jar(s / "server.jar", {"META-INF/versions/26.2/server-26.2.jar": inner.getvalue()})
    found = find_game_data_jar(s, tmp_path / "jars")
    assert found and found.parent == tmp_path / "jars" and has_game_data(found)
    assert find_game_data_jar(s, tmp_path / "jars") == found                       # a second run reuses it


def test_no_jar_with_data_gives_none(tmp_path):
    s = paper_server(tmp_path)
    make_jar(s / "paper-26.2-135.jar", {"a": b""})
    assert find_game_data_jar(s, tmp_path / "x") is None
    assert find_game_data_jar(tmp_path / "missing", tmp_path / "x") is None


# ----------------------------------------------------------------------------- Ollama

def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_model_names_match_with_or_without_latest():
    assert ollama.full_name("nomic-embed-text") == "nomic-embed-text:latest" and ollama.full_name("qwen3:8b") == "qwen3:8b"
    have = {"nomic-embed-text:latest", "qwen3:4b"}
    assert ollama.missing(["nomic-embed-text", "qwen3:4b", "qwen3:8b", "qwen3:8b"], have) == ["qwen3:8b"]


def test_reachable_and_local_models():
    def handler(req):
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.9"})
        return httpx.Response(200, json={"models": [{"name": "nomic-embed-text:latest"}]})
    c = client(handler)
    assert ollama.reachable("http://x", c) and ollama.local_models("http://x", c) == {"nomic-embed-text:latest"}
    assert not ollama.reachable("http://x", client(lambda r: httpx.Response(500)))
    assert not ollama.reachable("http://x", client(lambda r: (_ for _ in ()).throw(httpx.ConnectError("down"))))


def test_pull_reports_progress_in_steps_and_finishes():
    lines = [json.dumps({"status": "pulling manifest"})]
    lines += [json.dumps({"status": "pulling abc", "total": 2_500_000_000, "completed": int(2_500_000_000 * p / 100)}) for p in (3, 12, 15, 40, 100)]
    lines.append(json.dumps({"status": "success"}))
    said = []
    ollama.pull("http://x", "m", said.append, client(lambda r: httpx.Response(200, content="\n".join(lines).encode())))
    assert [s.split(": ")[1].split("%")[0] for s in said[:-1]] == ["12", "40", "100"] and said[-1].endswith("done")


def test_a_failed_pull_says_why():
    err = json.dumps({"error": "pull model manifest: file does not exist"})
    with pytest.raises(InstallError, match="file does not exist"):
        ollama.pull("http://x", "nope", lambda s: None, client(lambda r: httpx.Response(200, content=err.encode())))
    with pytest.raises(InstallError, match="HTTP 404"):
        ollama.pull("http://x", "nope", lambda s: None, client(lambda r: httpx.Response(404)))


# ----------------------------------------------------------------------------- the plugin

def test_the_secret_is_the_variable_else_a_file_made_once(tmp_path):
    assert plugin.agent_secret(tmp_path, {"ALLAY_SECRET": "mine"}) == "mine" and not (tmp_path / ".agent-secret").exists()
    first = plugin.agent_secret(tmp_path, {})
    assert len(first) == 48 and plugin.agent_secret(tmp_path, {}) == first == (tmp_path / ".agent-secret").read_text()


def test_the_newest_local_jar_wins_and_old_projects_jars_are_ignored(tmp_path):
    for folder, name, t in (("dist", "Allay-0.1.0.jar", 100), ("plugin/target", "Allay-0.2.0.jar", 200), ("plugin/target", "WhatToMine-0.1.0.jar", 300)):
        j = make_jar(tmp_path / folder / name, {})
        os.utime(j, (t, t))
    assert plugin.find_local_jar(tmp_path).name == "Allay-0.2.0.jar"
    assert plugin.find_local_jar(tmp_path / "nowhere") is None


def test_installing_replaces_an_older_jar_and_leaves_other_plugins(tmp_path):
    plugins = tmp_path / "plugins"
    make_jar(plugins / "Allay-0.1.0.jar", {})
    make_jar(plugins / "Other.jar", {})
    new = make_jar(tmp_path / "Allay-0.2.0.jar", {})
    assert plugin.install_jar(new, plugins) == ["Allay-0.1.0.jar"]
    assert sorted(p.name for p in plugins.glob("*.jar")) == ["Allay-0.2.0.jar", "Other.jar"]


def test_the_config_is_written_once_and_a_different_one_is_kept(tmp_path):
    p = tmp_path / "plugins"
    assert plugin.write_config(p, "http://127.0.0.1:8765", "s1") == "created"
    text = (p / "Allay" / "config.yml").read_text()
    assert 'agent-url: "http://127.0.0.1:8765"' in text and 'shared-secret: "s1"' in text
    assert plugin.write_config(p, "http://127.0.0.1:8765", "s1") == "kept"
    assert plugin.write_config(p, "http://127.0.0.1:8765", "other") == "differs" and 'shared-secret: "s1"' in (p / "Allay" / "config.yml").read_text()
    assert plugin.write_config(p, "http://127.0.0.1:8765", "other", overwrite=True) == "replaced" and '"other"' in (p / "Allay" / "config.yml").read_text()


def release_client(jar: bytes, sha: str | None = None, with_sha=True, status=200) -> httpx.Client:
    def handler(req):
        u = str(req.url)
        if u.endswith("/releases/latest"):
            if status != 200:
                return httpx.Response(status)
            assets = [{"name": "Allay-0.2.0.jar", "browser_download_url": "https://dl/jar"}]
            if with_sha:
                assets.append({"name": "Allay-0.2.0.jar.sha256", "browser_download_url": "https://dl/sha"})
            return httpx.Response(200, json={"assets": assets})
        if u == "https://dl/jar":
            return httpx.Response(200, content=jar)
        return httpx.Response(200, text=(sha or hashlib.sha256(jar).hexdigest()) + "  Allay-0.2.0.jar\n")
    return client(handler)


def test_a_release_is_downloaded_and_checked(tmp_path):
    got = plugin.download_release(tmp_path / "dist", "o/r", release_client(b"JAR"), lambda s: None)
    assert got.name == "Allay-0.2.0.jar" and got.read_bytes() == b"JAR"


def test_a_jar_that_does_not_match_its_checksum_is_not_kept(tmp_path):
    with pytest.raises(InstallError, match="checksum"):
        plugin.download_release(tmp_path / "dist", "o/r", release_client(b"JAR", sha="0" * 64), lambda s: None)
    assert not (tmp_path / "dist").exists()


def test_no_release_is_not_an_error_here(tmp_path):
    assert plugin.download_release(tmp_path / "dist", "o/r", release_client(b"JAR", status=404), lambda s: None) is None


def test_the_jar_is_found_in_order_and_the_last_resort_explains_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin, "build_with_maven", lambda root, say=print: None)
    given = make_jar(tmp_path / "mine.jar", {})
    assert plugin.get_plugin_jar(tmp_path, given) == given
    with pytest.raises(InstallError, match="not a file"):
        plugin.get_plugin_jar(tmp_path, tmp_path / "nope.jar")
    got = plugin.get_plugin_jar(tmp_path, None, lambda s: None, client=release_client(b"JAR"))        # nothing local: the release
    assert got.parent == tmp_path / "dist"
    (tmp_path / "empty").mkdir()
    with pytest.raises(InstallError, match="no plugin jar"):
        plugin.get_plugin_jar(tmp_path / "empty", None, lambda s: None, client=release_client(b"", status=404))


# ----------------------------------------------------------------------------- the whole flow

@pytest.fixture
def flow(tmp_path, monkeypatch):
    """A paper server, with Ollama, the graph, the wiki and the downloads replaced by recorders."""
    calls = []
    server = paper_server(tmp_path)
    make_jar(server / "versions" / "26.2" / "paper-26.2.jar", DATA)
    monkeypatch.setattr(inst, "ROOT", tmp_path / "root")
    (tmp_path / "root").mkdir()
    monkeypatch.setattr(inst, "ensure_ollama", lambda c, url: calls.append("ensure_ollama"))
    monkeypatch.setattr(ollama, "local_models", lambda url, client=None: {"nomic-embed-text:latest"})
    monkeypatch.setattr(ollama, "pull", lambda url, model, say=print, client=None: calls.append(("pull", model)))
    monkeypatch.setattr(inst, "build_graph", lambda c, jar, store: calls.append(("graph", jar.name)))
    monkeypatch.setattr(inst, "build_wiki", lambda c, store: calls.append("wiki"))
    monkeypatch.setattr(ollama, "total_ram_gb", lambda: 32.0)
    jar = make_jar(tmp_path / "Allay-0.2.0.jar", {})
    monkeypatch.setenv("ALLAY_NO_ENV_FILE", "1")
    monkeypatch.delenv("ALLAY_SECRET", raising=False)
    return server, jar, calls


def test_installing_on_an_existing_server_does_everything_in_order(flow, capsys):
    server, jar, calls = flow
    before = {p.relative_to(server).as_posix() for p in server.rglob("*")}
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--yes"]) == 0
    assert calls == ["ensure_ollama", ("pull", "qwen3:4b-instruct-2507-q4_K_M"), ("graph", "paper-26.2.jar"), "wiki"]    # the embedding model was there
    added = {p.relative_to(server).as_posix() for p in server.rglob("*")} - before
    assert added == {"plugins", "plugins/Allay", "plugins/Allay/config.yml", "plugins/Allay-0.2.0.jar"}        # nothing else of the server changed
    assert 'shared-secret: "' in (server / "plugins" / "Allay" / "config.yml").read_text()
    out = capsys.readouterr().out
    assert "Restart your server" in out and "starts the agent with it" in out
    cfg = (server / "plugins" / "Allay" / "config.yml").read_text()
    assert "agent-start:\n  enabled: true" in cfg and "'-m', 'agent.service'" in cfg and f"working-dir: {plugin.yaml_str(str(inst.ROOT))}" in cfg


def test_no_autostart_leaves_the_agent_to_be_started_by_hand(flow, capsys):
    server, jar, calls = flow
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--no-wiki", "--skip-models", "--yes", "--no-autostart"]) == 0
    assert "agent-start" not in (server / "plugins" / "Allay" / "config.yml").read_text()
    assert "Start the agent and leave it running" in capsys.readouterr().out


def test_the_start_block_survives_windows_paths_and_apostrophes():
    block = plugin.start_section([r"C:\Users\M O'Brien\.venv\Scripts\python.exe", "-m", "agent.service"], Path(r"C:\allay"))
    # single quotes: nothing is an escape, so backslashes stay as they are and an apostrophe is doubled
    assert r"command: ['C:\Users\M O''Brien\.venv\Scripts\python.exe', '-m', 'agent.service']" in block
    assert "working-dir: 'C:\\allay'" in block and block.startswith("agent-start:\n  enabled: true\n")


def test_an_older_config_gets_the_start_block_added_without_losing_its_values(tmp_path):
    p = tmp_path / "plugins"
    assert plugin.write_config(p, "http://127.0.0.1:8765", "s1") == "created"
    block = plugin.start_section(["py", "-m", "agent.service"], tmp_path)
    assert plugin.write_config(p, "http://127.0.0.1:8765", "s1", start=block) == "updated"
    text = (p / "Allay" / "config.yml").read_text()
    assert 'shared-secret: "s1"' in text and text.count("agent-start:") == 1
    assert plugin.write_config(p, "http://127.0.0.1:8765", "s1", start=block) == "kept"


def test_the_options_skip_what_they_say(flow):
    server, jar, calls = flow
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--no-wiki", "--skip-models", "--yes"]) == 0
    assert calls == ["ensure_ollama", ("graph", "paper-26.2.jar")]


def test_check_changes_nothing(flow, monkeypatch):
    server, jar, calls = flow
    monkeypatch.setattr(ollama, "reachable", lambda url, client=None: True)
    before = sorted(server.rglob("*"))
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--check"]) == 0
    assert calls == [] and sorted(server.rglob("*")) == before


def test_a_server_that_is_too_old_or_not_paper_is_refused_before_anything_happens(flow, tmp_path, capsys):
    server, jar, calls = flow
    (server / "version_history.json").write_text(json.dumps({"currentVersion": "1.21.4-1 (MC: 1.21.4)"}))
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--yes"]) == 1
    assert "refuse to load it" in capsys.readouterr().err and calls == [] and not (server / "plugins").exists()
    van = tmp_path / "van"
    van.mkdir()
    (van / "server.properties").write_text("")
    assert inst.main(["--server", str(van), "--yes"]) == 1 and calls == []
    assert "cannot run" in capsys.readouterr().err


def test_a_config_with_another_secret_is_kept_and_the_install_says_so(flow, capsys):
    server, jar, calls = flow
    (server / "plugins" / "Allay").mkdir(parents=True)
    (server / "plugins" / "Allay" / "config.yml").write_text('agent-url: "http://10.0.0.5:8765"\nshared-secret: "old"\n')
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--no-wiki", "--skip-models", "--yes"]) == 0
    assert "different address or secret" in capsys.readouterr().out
    assert 'shared-secret: "old"' in (server / "plugins" / "Allay" / "config.yml").read_text()
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--no-wiki", "--skip-models", "--yes", "--force-config"]) == 0
    assert 'shared-secret: "old"' not in (server / "plugins" / "Allay" / "config.yml").read_text()


def test_a_missing_game_jar_is_fetched_with_the_servers_own_version(flow, monkeypatch):
    server, jar, calls = flow
    for j in server.glob("versions/*/*.jar"):
        j.unlink()
    got = []
    monkeypatch.setattr(inst, "ensure_java", lambda c: calls.append("java"))
    monkeypatch.setattr(inst, "run_script", lambda name, *a: (got.append((name, a)), make_jar(inst.ROOT / "server/versions/26.2/paper-26.2.jar", DATA), 0)[2])
    assert inst.main(["--server", str(server), "--plugin-jar", str(jar), "--no-wiki", "--skip-models", "--yes"]) == 0
    assert got[0][0] == "get-server" and got[0][1][1] == "26.2" and "java" in calls
