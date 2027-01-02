"""Build the public documentation from an explicit list of Markdown sources."""

import os
from pathlib import Path
import shutil
import tempfile

from mkdocs.commands.build import build
from mkdocs.config import load_config


ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="taskwarrior-docs-") as directory:
        staging = Path(directory)
        for name in ("index.md", "install.md", "cloud-local-sync.md", "scheduled-agenda.md", "models-and-tools.md", "benchmarks.md", "changelog.md"):
            shutil.copyfile(ROOT / "docs" / name, staging / name)
        shutil.copytree(ROOT / "docs/assets", staging / "assets")
        shutil.copyfile(ROOT / "install.sh", staging / "install.sh")

        options = {}
        if os.environ.get("PAGES_URL"):
            options["site_url"] = os.environ["PAGES_URL"]
        if os.environ.get("GITHUB_REPOSITORY") and os.environ.get("GITHUB_SERVER_URL"):
            options["repo_url"] = os.environ["GITHUB_SERVER_URL"] + "/" + os.environ["GITHUB_REPOSITORY"]
            options["edit_uri"] = ""
        config = load_config(
            config_file=str(ROOT / "mkdocs.yml"),
            docs_dir=str(staging),
            site_dir=str(ROOT / ".pages-site"),
            strict=True,
            **options,
        )
        build(config)


if __name__ == "__main__":
    main()
