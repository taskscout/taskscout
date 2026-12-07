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
        for name in ("index.md", "install.md"):
            shutil.copyfile(ROOT / "docs" / name, staging / name)
        shutil.copytree(ROOT / "docs/assets", staging / "assets")
        shutil.copyfile(ROOT / "install.sh", staging / "install.sh")

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        _, marker, recommendations = readme.partition("## Apps by role\n")
        if not marker:
            raise ValueError("README must contain an 'Apps by role' section.")
        (staging / "models-and-tools.md").write_text(
            "# Models and tools\n\n" + marker + recommendations, encoding="utf-8",
        )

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
