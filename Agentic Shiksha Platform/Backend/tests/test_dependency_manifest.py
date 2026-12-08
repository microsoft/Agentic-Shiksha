import re
import tomllib
import unittest
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version


BACKEND_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOTS = (
    BACKEND_ROOT,
    BACKEND_ROOT.parents[1] / "Admin-Dashboard" / "backend",
)


class DependencyManifestTests(unittest.TestCase):
    def test_pip_runtime_requirements_match_manifest_and_lock(self) -> None:
        for backend_root in BACKEND_ROOTS:
            with self.subTest(backend=backend_root):
                project = tomllib.loads(
                    (backend_root / "pyproject.toml").read_text(encoding="utf-8")
                )
                lock = tomllib.loads((backend_root / "uv.lock").read_text(encoding="utf-8"))
                exported = (backend_root / "requirements.txt").read_text(encoding="utf-8")
                entries = re.findall(
                    r"(?m)^([a-zA-Z0-9][a-zA-Z0-9_.-]*==[^\s;\\]+)[^\r\n]*\n"
                    r"((?:[ \t]+--hash=sha256:[0-9a-f]{64}[^\r\n]*(?:\n|$))+)",
                    exported,
                )
                requirements = {pin.lower() for pin, _ in entries}
                all_pins = {
                    pin.lower()
                    for pin in re.findall(
                        r"(?m)^([a-zA-Z0-9][a-zA-Z0-9_.-]*==[^\s;\\]+)", exported
                    )
                }
                self.assertEqual(requirements, all_pins, "Every pin must include hashes")

                runtime_pins = {
                    dependency.lower() for dependency in project["project"]["dependencies"]
                }
                locked_packages = {
                    f"{package['name']}=={package['version']}".lower(): package
                    for package in lock["package"]
                }
                self.assertLessEqual(runtime_pins, requirements)
                self.assertLessEqual(requirements, locked_packages.keys())
                for pin, hashes in entries:
                    package = locked_packages[pin.lower()]
                    distributions = package.get("wheels", []) + (
                        [package["sdist"]] if "sdist" in package else []
                    )
                    self.assertEqual(
                        set(re.findall(r"sha256:[0-9a-f]{64}", hashes)),
                        {distribution["hash"] for distribution in distributions},
                        f"Distribution hashes differ from the lockfile for {pin}",
                    )

                for constraint in project["tool"]["uv"]["constraint-dependencies"]:
                    requirement = Requirement(constraint)
                    name = canonicalize_name(requirement.name)
                    pins = {pin for pin in locked_packages if pin.split("==", 1)[0] == name}
                    self.assertTrue(pins, f"Constraint {name} has no locked version")
                    self.assertLessEqual(pins, requirements)
                    for pin in pins:
                        self.assertIn(
                            Version(pin.split("==", 1)[1]),
                            requirement.specifier,
                            f"Locked {pin} violates {constraint}",
                        )

                dev_pins = {
                    dependency.lower() for dependency in project["dependency-groups"]["dev"]
                }
                self.assertTrue(requirements.isdisjoint(dev_pins))
