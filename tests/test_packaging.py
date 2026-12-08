"""Packaging regression: the wire contract must work WITHOUT the repo checkout.

The third audit round found a blocker: ``wire.py`` located
``tools/schema/validate.py`` through ``Path(__file__).resolve().parents[3]``, so
a ``pip install``ed wheel raised "cannot locate ..." on every ``to_wire()`` /
``from_wire()`` call. The fix bundles ``feishu_agent_mesh/schema/*.schema.json``
as package data and validates through ``feishu_agent_mesh.contract``.

These tests simulate the installed layout twice:

1. a bare package-directory copy (fast, always runs);
2. a real ``pip install . --target`` build (skipped only when pip/setuptools
   are genuinely unavailable), which additionally proves the
   ``[tool.setuptools.package-data]`` declaration puts the schemas in the wheel.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
CORE_PY = REPO_ROOT / "packages" / "core-py"
PACKAGE_DIR = CORE_PY / "feishu_agent_mesh"

# Runs in a fresh interpreter with ONLY the (copied/installed) package importable
# and a cwd outside the repository, so the old parents[3] lookup cannot pass.
SMOKE = """
import json
import feishu_agent_mesh
from feishu_agent_mesh import PeerIdentity, PeerRoster, from_wire
from feishu_agent_mesh.contract import bundled_schema_dir

schema_dir = bundled_schema_dir()
assert (schema_dir / "outbound_plan.schema.json").is_file(), schema_dir
assert (schema_dir / "peer_roster.schema.json").is_file(), schema_dir

peer = PeerIdentity(
    logical_id="dsh-dafeiyu",
    display_name="大肥鱼",
    local_open_id="ou_dsh_seen_by_agy",
    peer_app_id="cli_dsh_node",
)
wire = peer.to_wire()
assert wire["peer_app_id"] == "cli_dsh_node", wire
assert from_wire(PeerIdentity, wire).to_wire() == wire

roster = PeerRoster(self_app_id="cli_agy_node", peers=[peer])
roster_wire = roster.to_wire()
assert [item["logical_id"] for item in roster_wire["peers"]] == ["dsh-dafeiyu"]
assert from_wire(PeerRoster, roster_wire).to_wire() == roster_wire

print(json.dumps(
    {"schema_dir": str(schema_dir), "module": feishu_agent_mesh.__file__},
    ensure_ascii=False,
))
"""

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")


def _run_smoke(package_root: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(package_root)
    env.pop("PYTHONHOME", None)
    return subprocess.run(
        [sys.executable, "-c", SMOKE],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


def _smoke_report(result: subprocess.CompletedProcess[str]) -> dict:
    return json.loads(result.stdout.strip().splitlines()[-1])


class TestCopiedPackageLayout(unittest.TestCase):
    def test_package_copy_validates_against_its_bundled_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            sandbox = tmp / "core-py"
            copied = sandbox / "feishu_agent_mesh"
            shutil.copytree(PACKAGE_DIR, copied, ignore=_IGNORE)
            self.assertTrue(
                (copied / "schema" / "outbound_plan.schema.json").is_file(),
                "the package directory must carry schema/*.schema.json",
            )

            result = _run_smoke(sandbox, cwd=tmp)
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, msg=output)
            self.assertNotIn("cannot locate", output.lower())

            report = _smoke_report(result)
            self.assertIn(
                str(tmp.resolve()).lower(),
                str(Path(report["schema_dir"]).resolve()).lower(),
                "the child process must load the copied schemas, not the repo",
            )
            self.assertIn("feishu_agent_mesh", report["module"])


@unittest.skipUnless(
    importlib.util.find_spec("pip") is not None
    and importlib.util.find_spec("setuptools") is not None,
    "pip and setuptools are required for the wheel-install smoke test",
)
class TestInstalledWheel(unittest.TestCase):
    def test_pip_install_target_ships_schemas_package_data(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            source = tmp / "source"
            (source / "packages").mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "pyproject.toml", source / "pyproject.toml")
            shutil.copy2(REPO_ROOT / "README.md", source / "README.md")
            shutil.copytree(CORE_PY, source / "packages" / "core-py", ignore=_IGNORE)

            target = tmp / "site"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    str(source),
                    "--target",
                    str(target),
                    "--no-deps",
                    "--no-build-isolation",
                    "--no-index",
                    "--disable-pip-version-check",
                    "--quiet",
                ],
                cwd=str(tmp),
                capture_output=True,
                text=True,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, msg=output)

            installed = target / "feishu_agent_mesh"
            self.assertTrue(
                (installed / "schema" / "outbound_plan.schema.json").is_file(),
                "pip install must ship schema/*.schema.json as package data",
            )
            self.assertTrue(
                (installed / "schema" / "peer_roster.schema.json").is_file(),
                "all four schemas must be packaged",
            )

            smoke = _run_smoke(target, cwd=tmp)
            self.assertEqual(smoke.returncode, 0, msg=smoke.stdout + smoke.stderr)
            self.assertNotIn("cannot locate", (smoke.stdout + smoke.stderr).lower())


if __name__ == "__main__":
    unittest.main()
