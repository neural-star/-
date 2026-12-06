"""Keep the onboarding entry, local document links and release identity usable."""

import json
import re
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

from backend.app.main import app
from backend.app.version import VERSION

ROOT = Path(__file__).resolve().parents[2]
LINK = re.compile(r"\[[^\]\n]*\]\(([^)\n]+)\)")


def test_relative_markdown_links_resolve():
    documents = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]
    broken = []
    for document in documents:
        # Examples in fenced snippets are not document navigation.
        text = re.sub(r"```.*?```", "", document.read_text(encoding="utf-8"), flags=re.S)
        for target in LINK.findall(text):
            target = target.strip().strip("<>")
            parsed = urlsplit(target)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            path = (document.parent / unquote(parsed.path)).resolve()
            if not path.exists():
                broken.append(f"{document.relative_to(ROOT)} -> {target}")
    assert not broken, "Broken local links:\n" + "\n".join(broken)


def test_version_has_one_project_source_and_matches_clients():
    with (ROOT / "pyproject.toml").open("rb") as source:
        project = tomllib.load(source)["project"]
    frontend = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text(encoding="utf-8"))
    assert VERSION == project["version"] == frontend["version"] == app.version
    assert app.openapi()["info"]["version"] == VERSION
    assert lock["version"] == lock["packages"][""]["version"] == VERSION


def test_readme_is_a_short_onboarding_entry_with_native_windows_commands():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 200
    for command in (
        "uv sync --locked",
        "npm.cmd --prefix frontend ci",
        "npm.cmd --prefix frontend run build",
        "--host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log",
        "git fetch origin refs/heads/main:refs/remotes/origin/main",
        "git merge --ff-only origin/main",
    ):
        assert command in text
    assert "docs/USER_GUIDE.md" in text
    assert "docs/archive/README.md" in text
    assert "版履歴" in text and "完全移行" in text
