"""Smoke-test both distributions outside the checkout."""

import shutil
import subprocess
import tempfile
from importlib.metadata import version
from pathlib import Path

uv = shutil.which("uv")
if not uv:
    raise SystemExit("uv required")
for suffix in ("*.whl", "*.tar.gz"):
    (artifact,) = Path("dist").resolve().glob(suffix)
    with tempfile.TemporaryDirectory() as work:
        result = subprocess.run(  # noqa: S603
            [uv, "run", "--isolated", "--no-project", "--with", str(artifact), "tps", "--version"],
            cwd=work,
            capture_output=True,
            text=True,
            check=True,
        )
        if result.stdout.strip() != version("tonie-podcast-sync"):
            raise SystemExit("Unexpected package version")
