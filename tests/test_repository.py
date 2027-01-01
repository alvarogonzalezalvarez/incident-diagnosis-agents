import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize(
    "path", ["ledger.jsonl", "runs/x/trace.jsonl", "runs/x/transcript.json", "review.diff", ".env"]
)
def test_repository_files_ignored(path):
    assert subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0


def test_repository_files():
    assert "There are no results yet" in (ROOT / "README.md").read_text()
    license_text = (ROOT / "LICENSE").read_text()
    assert license_text.startswith("MIT License")
    assert "Álvaro González Álvarez" in license_text
