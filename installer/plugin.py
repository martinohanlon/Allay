"""The Allay plugin: find or get its jar, put it in a server's plugins folder, and write its config (the agent's address and the shared secret)."""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

import httpx

from .serverinfo import InstallError

REPO = os.environ.get("ALLAY_RELEASE_REPO", "martinohanlon/allay")     # where released plugin jars are published (GitHub Releases)
USER_AGENT = "allay-installer (downloads the plugin jar of a release)"
PLUGIN_API_VERSION = (26, 2)          # plugin.yml api-version: a server older than this refuses to load the plugin


def agent_secret(root: Path, env: dict | None = None) -> str:
    """The secret the plugin and the agent share: ALLAY_SECRET, else the file .agent-secret (made with a random value the first time).
    Same rule as scripts/_common."""
    env = os.environ if env is None else env
    if env.get("ALLAY_SECRET"):
        return env["ALLAY_SECRET"]
    f = root / ".agent-secret"
    if not f.exists():
        f.write_text(secrets.token_hex(24), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


def jar_files(folder: Path) -> list[Path]:
    return sorted(folder.glob("Allay-*.jar"), key=lambda p: p.stat().st_mtime, reverse=True)


def find_local_jar(root: Path) -> Path | None:
    """A jar already on this machine: dist/ (a downloaded release) or plugin/target/ (built here). The newest."""
    found = [j for folder in (root / "dist", root / "plugin" / "target") if folder.is_dir() for j in jar_files(folder)]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def download_release(dest: Path, repo: str = REPO, client: httpx.Client | None = None, say: Callable[[str], None] = print) -> Path | None:
    """Download the latest release's Allay-*.jar into `dest`. None when there is no release (or no network): the caller tries the next way.
    The jar is checked against the release's .sha256 file when it has one."""
    c = client or httpx.Client(timeout=60.0, follow_redirects=True, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    try:
        r = c.get(f"https://api.github.com/repos/{repo}/releases/latest")
        if r.status_code != 200:
            return None
        assets = {a["name"]: a["browser_download_url"] for a in r.json().get("assets", [])}
        name = next((n for n in assets if re.fullmatch(r"Allay-.+\.jar", n)), None)
        if not name:
            return None
        data = c.get(assets[name])
        data.raise_for_status()
        if f"{name}.sha256" in assets:
            expected = c.get(assets[f"{name}.sha256"]).text.split()[0].lower()
            if hashlib.sha256(data.content).hexdigest() != expected:
                raise InstallError(f"The downloaded {name} does not match its published checksum, so it was not installed.")
        else:
            say(f"    note: the release has no checksum file for {name}")
        dest.mkdir(parents=True, exist_ok=True)
        out = dest / name
        out.write_bytes(data.content)
        return out
    except httpx.HTTPError:
        return None


def build_with_maven(root: Path, say: Callable[[str], None] = print) -> Path | None:
    """Build the plugin from source when a JDK and Maven are present. None when they are not."""
    mvn = shutil.which("mvn") or shutil.which("mvn.cmd")
    if not mvn or not shutil.which("javac"):
        return None
    say("    building the plugin with Maven (a minute) ...")
    run = subprocess.run([mvn, "-B", "-q", "-DskipTests", "package"], cwd=root / "plugin", capture_output=True, text=True)
    if run.returncode != 0:
        raise InstallError("The plugin build failed:\n" + (run.stdout + run.stderr)[-1500:])
    return find_local_jar(root)


def get_plugin_jar(root: Path, explicit: Path | None = None, say: Callable[[str], None] = print, repo: str = REPO,
                   client: httpx.Client | None = None) -> Path:
    """The plugin jar to install: the one you name, else one already here, else the latest release, else built from source."""
    if explicit:
        if not explicit.is_file():
            raise InstallError(f"{explicit} is not a file.")
        return explicit
    jar = find_local_jar(root)
    if jar:
        return jar
    say("    no plugin jar here; looking for the latest release ...")
    jar = download_release(root / "dist", repo, client, say)
    if jar:
        return jar
    jar = build_with_maven(root, say)
    if jar:
        return jar
    raise InstallError("There is no plugin jar. Either download Allay-<version>.jar from the project's releases page into the dist/ folder, "
                       "or install a JDK 25 and Maven (scripts/install-java, then Maven 3.9) and run this again to build it, "
                       "or pass --plugin-jar PATH.")


def install_jar(jar: Path, plugins_dir: Path) -> list[str]:
    """Copy the jar into plugins/, replacing any older Allay jar. Returns what was removed. A running Windows server locks its plugin jars."""
    plugins_dir.mkdir(parents=True, exist_ok=True)
    removed = []
    for old in plugins_dir.glob("Allay-*.jar"):
        if old.name != jar.name:
            try:
                old.unlink()
            except PermissionError as e:
                raise InstallError(f"{old} is in use (is the server running?). Stop the server, then run this again.") from e
            removed.append(old.name)
    try:
        shutil.copy2(jar, plugins_dir / jar.name)
    except PermissionError as e:
        raise InstallError(f"{plugins_dir / jar.name} is in use (is the server running?). Stop the server, then run this again.") from e
    return removed


def yaml_str(text: str) -> str:
    """A YAML single-quoted string: nothing inside is an escape, so a Windows path needs no doubling."""
    return "'" + str(text).replace("'", "''") + "'"


def start_section(command: list[str], working_dir: Path) -> str:
    """The plugin's agent-start block: it starts the agent with the server (see AgentLauncher in the plugin)."""
    return ("agent-start:\n  enabled: true\n  command: [" + ", ".join(yaml_str(c) for c in command) + "]\n"
            f"  working-dir: {yaml_str(str(working_dir))}\n")


def config_text(url: str, secret: str, start: str | None = None) -> str:
    return f'agent-url: "{url}"\nshared-secret: "{secret}"\ntimeout-seconds: 120\n' + (("\n" + start) if start else "")


def write_config(plugins_dir: Path, url: str, secret: str, overwrite: bool = False, start: str | None = None) -> str:
    """Write plugins/Allay/config.yml. `start` is the agent-start block (start_section), or None to leave the agent to be started by hand.
    Returns 'created', 'replaced', 'kept' (already right), 'updated' (right, and the agent-start block was added) or 'differs' (kept: it
    holds other values, which may be on purpose; --force-config replaces it)."""
    f = plugins_dir / "Allay" / "config.yml"
    new = config_text(url, secret, start)
    if f.exists() and not overwrite:
        old = f.read_text(encoding="utf-8")
        same = re.search(r'^shared-secret:\s*"([^"]*)"', old, re.M)
        addr = re.search(r'^agent-url:\s*"([^"]*)"', old, re.M)
        if not (same and addr and same.group(1) == secret and addr.group(1) == url):
            return "differs"
        if start and not re.search(r"^agent-start:", old, re.M):
            f.write_text(old.rstrip("\n") + "\n\n" + start, encoding="utf-8")
            return "updated"
        return "kept"
    existed = f.exists()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(new, encoding="utf-8")
    return "replaced" if existed else "created"
