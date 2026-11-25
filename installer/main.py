"""Install Allay: the local model, the game-data graph, the wiki, and the plugin on a Minecraft server.

    scripts/install                       a new server: Allay sets up Paper in ./server for you
    scripts/install --server PATH         an existing Paper server: Allay only adds itself to it (your world and settings are not touched)
    scripts/install --check               look and report; change nothing

Safe to run again: models already pulled are skipped, the graph is rebuilt (a second), the wiki comes from its cache, and a plugin config you
have edited is kept. See README, "Install".
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import httpx

from . import ollama
from . import plugin as plug
from .serverinfo import InstallError, ServerInfo, detect, find_game_data_jar, parse_version

ROOT = Path(__file__).resolve().parent.parent
MIN_JAVA = 25                       # Paper 26.x; only needed here to set up a new server or to fetch game data (an existing server has its own)


class Console:
    def __init__(self, yes: bool = False):
        self.yes = yes

    def say(self, text: str = "") -> None:
        print(text, flush=True)

    def step(self, n: int, total: int, title: str) -> None:
        print(f"\n[{n}/{total}] {title}", flush=True)

    def ask(self, question: str, default: bool = True) -> bool:
        """Yes/no. --yes answers yes; with no terminal to ask on, the default is used."""
        if self.yes:
            return True
        if not sys.stdin or not sys.stdin.isatty():
            return default
        answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
        return default if not answer else answer.startswith("y")


def java_major() -> int | None:
    try:
        out = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr
    except OSError:
        return None
    m = re.search(r'version "(\d+)', out)
    return int(m.group(1)) if m else None


def run_script(name: str, *args: str) -> int:
    """Run one of this project's scripts (the PowerShell one on Windows, the bash one elsewhere)."""
    scripts = ROOT / "scripts"
    if sys.platform == "win32":
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(scripts / f"{name}.ps1"), *args]
    else:
        cmd = ["bash", str(scripts / f"{name}.sh"), *args]
    return subprocess.run(cmd, cwd=ROOT).returncode


def flag(name: str) -> str:
    """A script option spelt for the shell in use: -Version on Windows, --version elsewhere."""
    return "-" + name.title() if sys.platform == "win32" else "--" + name


def ensure_java(c: Console) -> None:
    major = java_major()
    if major and major >= MIN_JAVA:
        return
    c.say(f"  Java {MIN_JAVA} or newer is needed here ({'found Java ' + str(major) if major else 'none found'}).")
    if not c.ask("  Install it now (Eclipse Temurin, with winget/brew/apt)?"):
        raise InstallError(f"Install Java {MIN_JAVA}+ (scripts/install-java), open a new terminal, and run this again.")
    if run_script("install-java") != 0:
        raise InstallError("The Java install failed. Install Temurin JDK 25 from https://adoptium.net/ and run this again.")
    if not (java_major() or 0) >= MIN_JAVA:
        raise InstallError("Java is installed, but this terminal does not see it yet. Open a new terminal and run this again.")


def ensure_ollama(c: Console, url: str) -> None:
    if ollama.reachable(url):
        c.say(f"  Ollama is running at {url}.")
        return
    binary = ollama.find_binary()
    if not binary:
        c.say("  Ollama is not installed. It runs the language model on your machine.")
        if sys.platform == "win32" and c.ask("  Install it now with winget?"):
            run = subprocess.run(["winget", "install", "-e", "--id", "Ollama.Ollama", "--accept-package-agreements", "--accept-source-agreements"])
            binary = ollama.find_binary() if run.returncode == 0 else None
        if not binary:
            raise InstallError(f"Install Ollama from {ollama.DOWNLOAD_PAGE}, then run this again.")
    if ollama.reachable(url):
        return
    c.say("  Starting Ollama ...")
    if not ollama.start_server(url, binary):
        raise InstallError(f"Ollama did not start. Start it yourself (the Ollama app, or: ollama serve) and run this again. Looked at {url}.")


def build_graph(c: Console, jar: Path, store: Path) -> None:
    from graph import build
    try:
        code = build.main(["--jar", str(jar), "--out", str(store)])
    except SystemExit as e:                       # graph.build stops with a message when the store is open elsewhere
        raise InstallError(str(e.code)) from e
    if code:
        raise InstallError("The graph build failed.")


def build_wiki(c: Console, store: Path) -> None:
    from graph import wiki
    code = wiki.main(["--store", str(store)])
    if code:
        c.say("  The wiki step did not finish. Allay works without it; run scripts/build-wiki later (pages already fetched are cached).")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="install", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", type=Path, help="an existing Paper server folder to add Allay to (default: set up a new server in ./server)")
    ap.add_argument("--no-wiki", action="store_true", help="skip the Minecraft Wiki tutorials (saves a 275 MB model and about four minutes)")
    ap.add_argument("--skip-models", action="store_true", help="do not pull models (you have them, or Ollama is elsewhere)")
    ap.add_argument("--yes", "-y", action="store_true", help="answer yes to every question (installs Ollama and Java if they are missing)")
    ap.add_argument("--plugin-jar", type=Path, help="use this plugin jar instead of finding or building one")
    ap.add_argument("--agent-url", help="where the plugin reaches the agent (default http://127.0.0.1:<ALLAY_PORT>; change it only if the agent runs on another machine)")
    ap.add_argument("--no-autostart", action="store_true", help="do not have the plugin start the agent with the server (you run scripts/start-agent yourself)")
    ap.add_argument("--force-config", action="store_true", help="replace the plugin's config.yml even if it holds other values")
    ap.add_argument("--force", action="store_true", help="install even though the server's version is older than the plugin supports")
    ap.add_argument("--check", action="store_true", help="report what would happen and change nothing")
    return ap.parse_args(argv)


def inspect_server(c: Console, a: argparse.Namespace) -> ServerInfo | None:
    """Look at --server and say whether Allay can go there. None for a new server (set up by Allay)."""
    if not a.server:
        return None
    info = detect(a.server)
    c.say(f"  Server: {info.path}")
    c.say(f"  Type: {info.flavor}, Minecraft {info.mc_version or 'version not found'}")
    for note in info.notes:
        c.say(f"  Note: {note}")
    if not info.can_run_plugins:
        raise InstallError("Allay cannot run on this server (see the note above). Nothing was changed.")
    if info.mc_version:
        if parse_version(info.mc_version) < plug.PLUGIN_API_VERSION and not a.force:
            raise InstallError(f"The plugin is built for Minecraft {'.'.join(map(str, plug.PLUGIN_API_VERSION))} or newer and this server runs "
                               f"{info.mc_version}, so the server would refuse to load it. Update the server (Paper keeps your world), or pass --force.")
    else:
        c.say("  Note: could not read the server's version, so compatibility is not checked.")
    return info


def run(a: argparse.Namespace, c: Console) -> int:
    from agent.config import Settings
    from graph.wiki import EMBED_MODEL
    s = Settings.from_env()
    c.say("Allay install" + (" (check only: nothing will be changed)" if a.check else ""))
    total = 6 if not a.no_wiki else 5
    c.step(1, total, "Your server")
    info = inspect_server(c, a)
    server = info.path if info else ROOT / "server"
    if not info:
        c.say(f"  A new Paper server will be set up in {server} (the Minecraft EULA is never accepted for you).")
    plugins_dir = server / "plugins"
    ram = ollama.total_ram_gb()
    if ram is not None and ram < 8:
        c.say(f"  Warning: this machine has {ram:.0f} GB of memory. The model needs about 3 GB while the server needs its own; expect slowness.")

    # -- Ollama and models
    wanted = [s.model] + ([] if a.no_wiki else [EMBED_MODEL])
    c.step(2, total, "Ollama and the models: " + ", ".join(wanted))
    if a.check:
        up = ollama.reachable(s.ollama_url)
        c.say("  Ollama: " + (f"running at {s.ollama_url}" if up else "not reachable (install would set it up)"))
        if up:
            need = ollama.missing(wanted, ollama.local_models(s.ollama_url))
            c.say("  To download: " + (", ".join(need) if need else "nothing, the models are already there"))
    else:
        ensure_ollama(c, s.ollama_url)
        if a.skip_models:
            c.say("  Skipping models (--skip-models).")
        else:
            need = ollama.missing(wanted, ollama.local_models(s.ollama_url))
            for model in need:
                c.say(f"  Downloading {model} (this is the long part; it is kept for next time) ...")
                ollama.pull(s.ollama_url, model, c.say)
            c.say("  Models ready." if need else "  The models are already there.")

    # -- game data
    c.step(3, total, "The game's data (recipes, drops, spawns, ore) from the server's own jar")
    jar = find_game_data_jar(server, s.store.parent / "jars") if (info or (server / "versions").exists()) else None
    if jar:
        c.say(f"  Found it: {jar}")
    elif a.check:
        c.say("  Not found yet: install would download Paper's data for " + (info.mc_version if info and info.mc_version else "the pinned version") + ".")
    else:
        version = info.mc_version if info and info.mc_version else (ROOT / "scripts" / "paper-version.txt").read_text().strip()
        ensure_java(c)
        c.say(f"  Fetching the game data for Minecraft {version} (downloads Paper and Mojang's jar once; the server itself is not started) ...")
        if run_script("get-server", flag("version"), version) != 0:
            raise InstallError("Could not get the game data. See the message above.")
        jar = ROOT / "server" / "versions" / version / f"paper-{version}.jar"
        if not jar.exists():
            raise InstallError(f"Expected {jar} after get-server.")
    if a.check:
        c.step(4, total, "The graph")
        c.say(f"  Would build {s.store} from that jar.")
        if not a.no_wiki:
            c.step(5, total, "The Minecraft Wiki tutorials")
            c.say("  Would add them (about four minutes the first time, cached after).")
    else:
        c.step(4, total, f"The graph, built into {s.store}")
        build_graph(c, jar, s.store)
        if not a.no_wiki:
            c.step(5, total, "The Minecraft Wiki tutorials (first time: about four minutes on a laptop CPU, then cached)")
            build_wiki(c, s.store)

    # -- plugin
    c.step(total, total, f"The plugin, into {plugins_dir}")
    url = a.agent_url or f"http://127.0.0.1:{s.port}"
    if a.check:
        found = a.plugin_jar or plug.find_local_jar(ROOT)
        c.say(f"  Plugin jar: {found or 'none here; install would download the latest release, or build it if a JDK and Maven are present'}")
        c.say(f"  Config: {plugins_dir / 'Allay' / 'config.yml'} (agent at {url})")
        return 0
    jar_file = plug.get_plugin_jar(ROOT, a.plugin_jar, c.say)
    removed = plug.install_jar(jar_file, plugins_dir)
    c.say(f"  Installed {jar_file.name}" + (f" (replaced {', '.join(removed)})" if removed else ""))
    start = None if a.no_autostart else plug.start_section([sys.executable, "-m", "agent.service"], ROOT)
    result = plug.write_config(plugins_dir, url, plug.agent_secret(ROOT), a.force_config, start)
    c.say({"created": "  Wrote the plugin's config (with the shared secret" + ("" if a.no_autostart else " and how to start the agent") + ").",
           "replaced": "  Replaced the plugin's config.",
           "kept": "  The plugin's config is already right.",
           "updated": "  The plugin's config was right; added how to start the agent with the server.",
           "differs": "  The plugin's config holds a different address or secret than this install; it was kept. Run again with --force-config "
                      "to replace it, or the plugin and the agent will not talk."}[result])
    finish(c, info, server, autostart=not a.no_autostart)
    return 0


def finish(c: Console, info: ServerInfo | None, server: Path, autostart: bool = True) -> None:
    win = sys.platform == "win32"
    agent = "scripts\\start-agent.ps1" if win else "scripts/start-agent.sh"
    start = "scripts\\start.ps1 -AcceptEula" if win else "scripts/start.sh --accept-eula"
    c.say("\nDone. To use it:")
    if info and autostart:
        c.say("  1. Restart your server (not /reload). The plugin starts the agent with it; the server log says when it is ready.")
        c.say(f"     (You can still run the agent yourself with {agent}; if one is already running, the plugin uses it.)")
        c.say("  2. In the game:  /allay where do I find diamonds?")
    elif info:
        c.say(f"  1. Start the agent and leave it running:   {agent}")
        c.say("  2. Restart your server so it loads the plugin (not /reload).")
        c.say("  3. In the game:  /allay where do I find diamonds?")
    else:
        c.say(f"  1. Read https://aka.ms/MinecraftEULA, then:   {start}")
        c.say("     It starts the agent and the server together; stopping the server stops the agent.")
        c.say("  2. Join localhost with a Minecraft Java client and type:  /allay where do I find diamonds?")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    a = parse_args(argv)
    try:
        return run(a, Console(a.yes))
    except InstallError as e:
        print(f"\nStopped: {e}", file=sys.stderr)
        return 1
    except httpx.HTTPError as e:
        print(f"\nStopped: a network call failed ({type(e).__name__}: {e}). Check your connection and run this again; finished steps are skipped.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Run it again to continue; finished steps are skipped.", file=sys.stderr)
        return 130
