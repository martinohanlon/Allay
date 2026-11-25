"""The .env reader: the plain KEY=value format, an existing variable wins, and .env.example holds only settings that exist."""
import re
from pathlib import Path

from graph import envfile

ROOT = Path(__file__).resolve().parent.parent


def test_parse_handles_comments_quotes_export_and_trailing_comments():
    text = '# a comment\n\nA=1\nexport B = "two words"\nC=\'x\'\nD=value # note\nE=a#b\nnot a setting\n=novalue\nF=\n'
    assert envfile.parse(text) == {"A": "1", "B": "two words", "C": "x", "D": "value", "E": "a#b", "F": ""}


def test_load_sets_missing_variables_and_never_replaces_one_that_is_set(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("ALLAY_TEST_A=file\nALLAY_TEST_B=file\n", encoding="utf-8")
    monkeypatch.delenv("ALLAY_NO_ENV_FILE", raising=False)
    monkeypatch.delenv("ALLAY_TEST_A", raising=False)
    monkeypatch.setenv("ALLAY_TEST_B", "terminal")
    assert envfile.load(f) == ["ALLAY_TEST_A"]
    import os
    assert os.environ["ALLAY_TEST_A"] == "file" and os.environ["ALLAY_TEST_B"] == "terminal"
    monkeypatch.delenv("ALLAY_TEST_A")                      # load() put it there directly: remove it again


def test_a_missing_file_is_fine_and_the_switch_turns_reading_off(tmp_path, monkeypatch):
    monkeypatch.delenv("ALLAY_NO_ENV_FILE", raising=False)
    assert envfile.load(tmp_path / "nope") == []
    (tmp_path / ".env").write_text("ALLAY_TEST_C=1\n", encoding="utf-8")
    monkeypatch.setenv("ALLAY_NO_ENV_FILE", "1")
    assert envfile.load(tmp_path / ".env") == []


def test_the_data_dir_follows_the_variable(monkeypatch, tmp_path):
    monkeypatch.setenv("ALLAY_DATA_DIR", str(tmp_path))
    assert envfile.data_dir() == tmp_path
    monkeypatch.delenv("ALLAY_DATA_DIR")
    assert envfile.data_dir() == ROOT / "data"


def test_env_example_names_only_real_settings_and_covers_the_ones_the_code_reads():
    example = set(re.findall(r"^#?\s*(ALLAY_[A-Z_]+)=", (ROOT / ".env.example").read_text(encoding="utf-8"), re.M))
    used = set()
    for folder in ("agent", "graph"):
        for py in (ROOT / folder).glob("*.py"):
            used |= set(re.findall(r'["\'](ALLAY_[A-Z_]+)["\']', py.read_text(encoding="utf-8")))
    internal = {"ALLAY_ENV_FILE", "ALLAY_NO_ENV_FILE"}
    assert used - internal <= example, f"in the code but not in .env.example: {sorted(used - internal - example)}"
    assert example <= used | internal | {"ALLAY_SECRET"}, f"in .env.example but not read anywhere: {sorted(example - used)}"
