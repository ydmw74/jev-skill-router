"""Regression tests for resolving the skills directory (SKILLS_ROOT).

Resolution order: JEV_SKILLS_ROOT > HERMES_HOME/skills > the profile that owns
this plugin (the directory above the nearest "plugins" ancestor) >
~/.hermes/skills.

Each test copies the module into a real directory layout under a temporary
HOME, then imports it from there, so the tests exercise the real path walk
rather than a reconstruction of it.
"""
import importlib.util
import os
import pathlib
import shutil
import tempfile
import types
import unittest

MODULE = "jev_skill_router_under_test"
# src/jev_skill_router/mcp_server.py in this repository
SOURCE = pathlib.Path(__file__).resolve().parent.parent / "src" / "jev_skill_router" / "mcp_server.py"
SKILL_MD = "---\nname: {name}\ndescription: {name} skill\n---\nbody\n"


def _write_skill(root: pathlib.Path, name: str) -> None:
    skill = root / "skills" / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(SKILL_MD.format(name=name), encoding="utf-8")


class SkillsRootCase(unittest.TestCase):
    def setUp(self):
        self._old_home = os.environ.get("HOME")
        self.base = pathlib.Path(tempfile.mkdtemp())
        self.home = self.base / "home"
        self.home.mkdir()
        os.environ["HOME"] = str(self.home)
        self._saved = {k: os.environ.pop(k) for k in ("HERMES_HOME", "JEV_SKILLS_ROOT") if k in os.environ}

    def tearDown(self):
        os.environ.pop(MODULE, None)
        for key, value in self._saved.items():
            os.environ[key] = value
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        shutil.rmtree(self.base, ignore_errors=True)

    def place(self, package_parent: pathlib.Path) -> pathlib.Path:
        """Copy the module to <package_parent>/jev_skill_router/mcp_server.py."""
        package_dir = package_parent / "jev_skill_router"
        package_dir.mkdir(parents=True)
        (package_dir / "__init__.py").write_text("", encoding="utf-8")
        shutil.copy(SOURCE, package_dir / "mcp_server.py")
        return package_dir / "mcp_server.py"

    def load_from(self, module_file: pathlib.Path) -> types.ModuleType:
        spec = importlib.util.spec_from_file_location(MODULE, module_file)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def load(self, package_parent: pathlib.Path) -> types.ModuleType:
        return self.load_from(self.place(package_parent))

    def roster(self, module: types.ModuleType) -> list:
        return [s["name"] for s in module.load_roster()]

    def plugin(self, profile: pathlib.Path, name: str = "jev-skill-router-mcp") -> pathlib.Path:
        """<profile>/plugins/<name>/src, the layout mcp.json of this repository installs."""
        return profile / "plugins" / name / "src"

    # ---- precedence -------------------------------------------------------

    def test_env_override_wins(self):
        profile = self.base / "hermes" / "profiles" / "alice"
        _write_skill(profile, "alice-skill")
        os.environ["JEV_SKILLS_ROOT"] = str(self.base / "explicit")
        module = self.load(self.plugin(profile))
        self.assertEqual(module.SKILLS_ROOT, str(self.base / "explicit"))

    def test_hermes_home_wins_over_plugin_location(self):
        profile = self.base / "hermes" / "profiles" / "alice"
        _write_skill(profile, "alice-skill")
        other = self.base / "somewhere-else"
        _write_skill(other, "other-skill")
        os.environ["HERMES_HOME"] = str(other)
        module = self.load(self.plugin(profile))
        self.assertEqual(module.SKILLS_ROOT, str(other / "skills"))
        self.assertEqual(self.roster(module), ["other-skill"])

    # ---- the case this fixes: HERMES_HOME unset ---------------------------

    def test_plugin_in_profile_finds_the_profile_skills(self):
        profile = self.base / "hermes" / "profiles" / "alice"
        _write_skill(profile, "alice-skill")
        _write_skill(self.home / ".hermes", "default-home-skill")
        module = self.load(self.plugin(profile))
        self.assertEqual(module.SKILLS_ROOT, str(profile / "skills"))
        self.assertEqual(self.roster(module), ["alice-skill"])

    def test_plugin_in_the_default_home_finds_its_skills(self):
        home = self.home / ".hermes"
        _write_skill(home, "home-skill")
        module = self.load(self.plugin(home))
        self.assertEqual(module.SKILLS_ROOT, str(home / "skills"))
        self.assertEqual(self.roster(module), ["home-skill"])

    def test_plugin_nested_deeper_still_finds_the_profile(self):
        """Only the "plugins" ancestor matters, not how deep the plugin nests its code."""
        profile = self.base / "hermes" / "profiles" / "alice"
        _write_skill(profile, "alice-skill")
        module = self.load(self.plugin(profile) / "vendor" / "nested")
        self.assertEqual(module.SKILLS_ROOT, str(profile / "skills"))

    def test_plugin_dir_is_a_symlink_to_a_clone_inside_the_profile_tree(self):
        """A plugin reached through a symlinked plugins/ entry resolves the profile of the link."""
        profile = self.base / "hermes" / "profiles" / "alice"
        _write_skill(profile, "alice-skill")
        shared = self.base / "shared" / "plugins" / "jev-skill-router-mcp" / "src"
        module_file = self.place(shared)
        link = self.plugin(profile).parent
        link.parent.mkdir(parents=True)
        link.symlink_to(shared.parent, target_is_directory=True)
        # load through the link path, as an MCP server launched from <profile>/plugins would
        module = self.load_from(link / "src" / "jev_skill_router" / "mcp_server.py")
        self.assertEqual(module.SKILLS_ROOT, str(profile / "skills"))

    # ---- fallbacks --------------------------------------------------------

    def test_profile_without_skills_dir_falls_back_to_home(self):
        profile = self.base / "hermes" / "profiles" / "alice"
        profile.mkdir(parents=True)
        _write_skill(self.home / ".hermes", "default-home-skill")
        module = self.load(self.plugin(profile))
        self.assertEqual(module.SKILLS_ROOT, str(self.home / ".hermes" / "skills"))

    def test_pip_install_with_a_stray_skills_dir_is_not_used(self):
        """site-packages has no "plugins" ancestor: a neighbouring skills/ dir must be ignored."""
        site_packages = self.base / "venv" / "lib" / "python3.13" / "site-packages"
        _write_skill(self.base / "venv", "stray-venv-skill")
        _write_skill(self.home / ".hermes", "default-home-skill")
        module = self.load(site_packages)
        self.assertEqual(module.SKILLS_ROOT, str(self.home / ".hermes" / "skills"))
        self.assertEqual(self.roster(module), ["default-home-skill"])

    def test_plain_clone_without_plugins_dir_falls_back_to_home(self):
        _write_skill(self.home / ".hermes", "default-home-skill")
        module = self.load(self.base / "plain-clone" / "src")
        self.assertEqual(module.SKILLS_ROOT, str(self.home / ".hermes" / "skills"))

    def test_plugins_dir_without_profile_skills_is_not_trusted(self):
        """A "plugins" directory whose parent has no skills/ is not a profile we can use."""
        _write_skill(self.base / "someapp" / "plugins", "misplaced-skill")
        _write_skill(self.home / ".hermes", "default-home-skill")
        module = self.load(self.base / "someapp" / "plugins" / "thing" / "src")
        self.assertEqual(module.SKILLS_ROOT, str(self.home / ".hermes" / "skills"))


if __name__ == "__main__":
    unittest.main()
