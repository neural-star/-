"""Read the repository version; uv's package=false has no installed metadata."""

import tomllib
from pathlib import Path


def read_project_version() -> str:
    project_file = Path(__file__).resolve().parents[2] / "pyproject.toml"
    with project_file.open("rb") as source:
        version = tomllib.load(source)["project"]["version"]
    if not isinstance(version, str) or not version:
        raise ValueError("project.version must be a nonempty string")
    return version


VERSION = read_project_version()
