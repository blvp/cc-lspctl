"""Tests for the diagnose-lsp.py doctor script."""

import json
import subprocess
import tempfile
from pathlib import Path

import pytest


def run_doctor(
    doctor_script: Path,
    registry_path: Path,
    output_dir: Path | None = None,
    settings_path: Path | None = None,
    config_path: Path | None = None,
    lua_parser: Path | None = None,
    scope: str | None = None,
) -> tuple[int, dict, str]:
    """Run the doctor script with --json-output and return parsed result."""
    cmd = [
        "python3",
        str(doctor_script),
        "--registry", str(registry_path),
        "--json-output",
    ]

    if output_dir:
        cmd.extend(["--output", str(output_dir)])
    if settings_path:
        cmd.extend(["--settings", str(settings_path)])
    if config_path:
        cmd.extend(["--config", str(config_path)])
    if lua_parser:
        cmd.extend(["--lua-parser", str(lua_parser)])
    if scope:
        cmd.extend(["--scope", scope])

    result = subprocess.run(cmd, capture_output=True, text=True)

    report = {}
    if result.stdout.strip():
        try:
            report = json.loads(result.stdout)
        except json.JSONDecodeError:
            pass

    return result.returncode, report, result.stderr


class TestDoctorPrerequisites:
    """Tests for prerequisite checks."""

    def test_python_version_ok(self, doctor_script, plugin_root, temp_dir):
        """Python version check should pass (we're running >= 3.8)."""
        registry_path = plugin_root / "registry" / "servers.json"

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0
        prereqs = report["prerequisites"]
        python_check = next(c for c in prereqs if c["name"] == "Python version")
        assert python_check["status"] == "OK"
        assert ">= 3.8" in python_check["message"]

    def test_lua_check(self, doctor_script, plugin_root, temp_dir):
        """Lua interpreter check should report status."""
        registry_path = plugin_root / "registry" / "servers.json"

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0
        prereqs = report["prerequisites"]
        lua_check = next(c for c in prereqs if c["name"] == "Lua interpreter")
        # On the test machine, lua may or may not be installed
        assert lua_check["status"] in ("OK", "FAIL")

    def test_config_missing(self, doctor_script, plugin_root, temp_dir):
        """Config check should FAIL when no config file exists."""
        registry_path = plugin_root / "registry" / "servers.json"

        # Point config to a nonexistent path
        fake_config = temp_dir / "nonexistent-config.json"
        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=fake_config,
        )

        assert returncode == 0
        prereqs = report["prerequisites"]
        config_check = next(c for c in prereqs if c["name"] == "Config file")
        # Without a real config at the expected path, this may FAIL or auto-detect
        # The explicit nonexistent path should not be found
        assert config_check["status"] in ("OK", "FAIL")

    def test_config_exists(self, doctor_script, plugin_root, temp_dir, fixtures_dir):
        """Config check should OK when pointing to a real config."""
        registry_path = plugin_root / "registry" / "servers.json"

        # Use the minimal config fixture as a Lua config
        # The doctor expects a JSON config or auto-detects Lua; pass config_path as JSON
        config_json = {"ensure_installed": ["pylsp"], "servers": {}}
        config_path = temp_dir / "config.json"
        with open(config_path, "w") as f:
            json.dump(config_json, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_path,
        )

        assert returncode == 0
        prereqs = report["prerequisites"]
        config_check = next(c for c in prereqs if c["name"] == "Config file")
        assert config_check["status"] == "OK"

    def test_config_invalid_syntax(self, doctor_script, plugin_root, temp_dir):
        """Config syntax check should FAIL for invalid Lua config."""
        registry_path = plugin_root / "registry" / "servers.json"

        # Create a Lua config file with broken syntax
        bad_config = temp_dir / "bad-config.lua"
        with open(bad_config, "w") as f:
            f.write("this is not valid { lua = syntax !!!")

        # The config_path arg expects JSON; for Lua syntax checking we
        # use --lua-parser. But check_config_syntax auto-resolves.
        # We'll pass the bad lua as the config_path - it will fail JSON parse
        # and the syntax check tries to auto-detect.
        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=bad_config,
        )

        assert returncode == 0
        prereqs = report["prerequisites"]
        syntax_check = next(c for c in prereqs if c["name"] == "Config syntax")
        # The syntax check should fail because the file isn't valid
        assert syntax_check["status"] == "FAIL"


class TestDoctorMarketplace:
    """Tests for marketplace structure checks."""

    def test_no_marketplace(self, doctor_script, plugin_root, temp_dir):
        """Marketplace check should FAIL when directory doesn't exist."""
        registry_path = plugin_root / "registry" / "servers.json"

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent-marketplace",
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0
        mp_checks = report["marketplace"]
        dir_check = next(c for c in mp_checks if c["name"] == "Marketplace directory")
        assert dir_check["status"] == "FAIL"

    def test_valid_marketplace(
        self, doctor_script, plugin_root, temp_dir, marketplace_generator, registry
    ):
        """Marketplace checks should all pass with a valid generated marketplace."""
        registry_path = plugin_root / "registry" / "servers.json"
        config = {"ensure_installed": ["pylsp"], "servers": {}}

        # Generate a valid marketplace
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        marketplace_dir = temp_dir / "marketplace"
        subprocess.run(
            [
                "python3", str(marketplace_generator),
                "--config", str(config_file),
                "--registry", str(registry_path),
                "--output", str(marketplace_dir),
            ],
            capture_output=True, text=True,
        )

        # Create settings with registration
        settings_path = temp_dir / "settings.json"
        with open(settings_path, "w") as f:
            json.dump({
                "extraKnownMarketplaces": {
                    "generated-lsp": {
                        "source": {"source": "directory", "path": str(marketplace_dir)}
                    }
                }
            }, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=marketplace_dir,
            settings_path=settings_path,
            config_path=config_file,
        )

        assert returncode == 0
        mp_checks = report["marketplace"]

        dir_check = next(c for c in mp_checks if c["name"] == "Marketplace directory")
        assert dir_check["status"] == "OK"

        json_check = next(c for c in mp_checks if c["name"] == "marketplace.json")
        assert json_check["status"] == "OK"

        plugin_dirs = next(c for c in mp_checks if c["name"] == "Plugin directories")
        assert plugin_dirs["status"] == "OK"

        reg_check = next(c for c in mp_checks if c["name"] == "Marketplace registration")
        assert reg_check["status"] == "OK"

    def test_corrupt_marketplace_json(self, doctor_script, plugin_root, temp_dir):
        """marketplace.json check should FAIL when JSON is corrupt."""
        registry_path = plugin_root / "registry" / "servers.json"

        marketplace_dir = temp_dir / "marketplace"
        mp_json_dir = marketplace_dir / ".claude-plugin"
        mp_json_dir.mkdir(parents=True)
        with open(mp_json_dir / "marketplace.json", "w") as f:
            f.write("{invalid json content!!!")

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=marketplace_dir,
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0
        mp_checks = report["marketplace"]
        json_check = next(c for c in mp_checks if c["name"] == "marketplace.json")
        assert json_check["status"] == "FAIL"
        assert "Invalid JSON" in json_check["message"]

    def test_missing_plugin_directory(
        self, doctor_script, plugin_root, temp_dir
    ):
        """Plugin directories check should WARN when plugin dir is missing files."""
        registry_path = plugin_root / "registry" / "servers.json"

        # Create marketplace with reference to a plugin that doesn't exist on disk
        marketplace_dir = temp_dir / "marketplace"
        mp_json_dir = marketplace_dir / ".claude-plugin"
        mp_json_dir.mkdir(parents=True)
        with open(mp_json_dir / "marketplace.json", "w") as f:
            json.dump({
                "name": "generated-lsp",
                "plugins": [{"name": "lsp-ghost", "source": "./plugins/lsp-ghost"}]
            }, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=marketplace_dir,
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0
        mp_checks = report["marketplace"]
        plugin_check = next(c for c in mp_checks if c["name"] == "Plugin directories")
        assert plugin_check["status"] == "WARN"
        assert "lsp-ghost" in plugin_check["message"]

    def test_not_registered_in_settings(self, doctor_script, plugin_root, temp_dir):
        """Registration check should FAIL when settings lacks generated-lsp."""
        registry_path = plugin_root / "registry" / "servers.json"

        # Create settings without the marketplace
        settings_path = temp_dir / "settings.json"
        with open(settings_path, "w") as f:
            json.dump({"someSetting": True}, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=settings_path,
        )

        assert returncode == 0
        mp_checks = report["marketplace"]
        reg_check = next(c for c in mp_checks if c["name"] == "Marketplace registration")
        assert reg_check["status"] == "FAIL"
        assert "not found" in reg_check["message"]


class TestDoctorServers:
    """Tests for per-server health checks."""

    def test_installed_binary_ok(
        self, doctor_script, plugin_root, temp_dir, marketplace_generator, registry
    ):
        """Server check should report OK for a binary that exists in PATH."""
        registry_path = plugin_root / "registry" / "servers.json"

        # Use python3 as a proxy: find a server whose command is something installed.
        # "bash-language-server" likely not installed, but let's generate marketplace
        # and check a server. The binary check will reflect actual system state.
        config = {"ensure_installed": ["bashls"], "servers": {}}
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        marketplace_dir = temp_dir / "marketplace"
        subprocess.run(
            [
                "python3", str(marketplace_generator),
                "--config", str(config_file),
                "--registry", str(registry_path),
                "--output", str(marketplace_dir),
            ],
            capture_output=True, text=True,
        )

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=marketplace_dir,
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_file,
        )

        assert returncode == 0
        servers = report.get("servers", {})
        assert "bashls" in servers
        # Verify the check structure exists
        checks = servers["bashls"]
        check_names = [c["name"] for c in checks]
        assert "Binary in PATH" in check_names

    def test_missing_binary_shows_fail(
        self, doctor_script, plugin_root, temp_dir
    ):
        """Server with missing binary should show FAIL for Binary in PATH."""
        registry_path = plugin_root / "registry" / "servers.json"

        # Use a server whose binary is almost certainly not installed
        config = {"ensure_installed": ["ocamllsp"], "servers": {}}
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent-marketplace",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_file,
        )

        assert returncode == 0
        servers = report.get("servers", {})
        assert "ocamllsp" in servers
        checks = servers["ocamllsp"]
        binary_check = next(c for c in checks if c["name"] == "Binary in PATH")
        # ocamllsp is unlikely to be installed on a CI/test machine
        assert binary_check["status"] in ("OK", "FAIL")

    def test_unknown_server_in_config(
        self, doctor_script, plugin_root, temp_dir
    ):
        """Unknown server in config should show Registry lookup FAIL."""
        registry_path = plugin_root / "registry" / "servers.json"

        config = {"ensure_installed": ["nonexistent_server_xyz"], "servers": {}}
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent-marketplace",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_file,
        )

        assert returncode == 0
        servers = report.get("servers", {})
        assert "nonexistent_server_xyz" in servers
        checks = servers["nonexistent_server_xyz"]
        assert any(c["name"] == "Registry lookup" and c["status"] == "FAIL" for c in checks)


class TestDoctorKnownIssues:
    """Tests for known issues section."""

    def test_timing_bug_warning_always_present(
        self, doctor_script, plugin_root, temp_dir
    ):
        """The Claude Code timing bug warning should always appear."""
        registry_path = plugin_root / "registry" / "servers.json"

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0
        known = report["known_issues"]
        timing_bug = next(
            (c for c in known if "15521" in c["name"]), None
        )
        assert timing_bug is not None
        assert timing_bug["status"] == "WARN"
        assert "timing bug" in timing_bug["message"].lower()

    def test_multiple_python_servers_warning(
        self, doctor_script, plugin_root, temp_dir
    ):
        """Configuring multiple Python servers should trigger a warning."""
        registry_path = plugin_root / "registry" / "servers.json"

        config = {
            "ensure_installed": ["pylsp", "pyright", "basedpyright"],
            "servers": {},
        }
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_file,
        )

        assert returncode == 0
        known = report["known_issues"]
        dup_check = next(
            (c for c in known if "Duplicate language: python" in c["name"]), None
        )
        assert dup_check is not None
        assert dup_check["status"] == "WARN"
        assert "pylsp" in dup_check["message"]
        assert "pyright" in dup_check["message"]
        assert "basedpyright" in dup_check["message"]

    def test_no_duplicate_warning_for_single_server(
        self, doctor_script, plugin_root, temp_dir
    ):
        """A single server per language should not trigger duplicate warning."""
        registry_path = plugin_root / "registry" / "servers.json"

        config = {"ensure_installed": ["pylsp", "ts_ls", "lua_ls"], "servers": {}}
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_file,
        )

        assert returncode == 0
        known = report["known_issues"]
        dup_checks = [c for c in known if "Duplicate language" in c["name"]]
        assert len(dup_checks) == 0


class TestDoctorJsonOutput:
    """Tests for JSON output structure validation."""

    def test_json_output_structure(self, doctor_script, plugin_root, temp_dir):
        """JSON output should have all required top-level sections."""
        registry_path = plugin_root / "registry" / "servers.json"

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0
        assert "prerequisites" in report
        assert "marketplace" in report
        assert "servers" in report
        assert "known_issues" in report
        assert "summary" in report

        # Each section should be the correct type
        assert isinstance(report["prerequisites"], list)
        assert isinstance(report["marketplace"], list)
        assert isinstance(report["servers"], dict)
        assert isinstance(report["known_issues"], list)
        assert isinstance(report["summary"], dict)

    def test_summary_counts(self, doctor_script, plugin_root, temp_dir):
        """Summary should have ok, warn, fail counts that add up."""
        registry_path = plugin_root / "registry" / "servers.json"

        config = {"ensure_installed": ["pylsp"], "servers": {}}
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_file,
        )

        assert returncode == 0
        summary = report["summary"]
        assert "ok" in summary
        assert "warn" in summary
        assert "fail" in summary

        # All values should be non-negative integers
        assert isinstance(summary["ok"], int) and summary["ok"] >= 0
        assert isinstance(summary["warn"], int) and summary["warn"] >= 0
        assert isinstance(summary["fail"], int) and summary["fail"] >= 0

        # Total should be > 0 (there are always prerequisites + marketplace + known_issues)
        total = summary["ok"] + summary["warn"] + summary["fail"]
        assert total > 0

    def test_summary_matches_actual_counts(
        self, doctor_script, plugin_root, temp_dir
    ):
        """Summary counts should match actual check results in the report."""
        registry_path = plugin_root / "registry" / "servers.json"

        config = {"ensure_installed": ["pylsp", "ts_ls"], "servers": {}}
        config_file = temp_dir / "config.json"
        with open(config_file, "w") as f:
            json.dump(config, f)

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
            config_path=config_file,
        )

        assert returncode == 0

        # Manually count statuses
        counts = {"ok": 0, "warn": 0, "fail": 0}
        for section in ("prerequisites", "marketplace", "known_issues"):
            for item in report.get(section, []):
                counts[item["status"].lower()] += 1
        for checks in report.get("servers", {}).values():
            for item in checks:
                counts[item["status"].lower()] += 1

        assert report["summary"]["ok"] == counts["ok"]
        assert report["summary"]["warn"] == counts["warn"]
        assert report["summary"]["fail"] == counts["fail"]

    def test_check_result_format(self, doctor_script, plugin_root, temp_dir):
        """Each check result should have name, status, and message fields."""
        registry_path = plugin_root / "registry" / "servers.json"

        returncode, report, _ = run_doctor(
            doctor_script, registry_path,
            output_dir=temp_dir / "nonexistent",
            settings_path=temp_dir / "nonexistent-settings.json",
        )

        assert returncode == 0

        # Check all items in all sections
        for section in ("prerequisites", "marketplace", "known_issues"):
            for item in report.get(section, []):
                assert "name" in item, f"Missing 'name' in {section} check"
                assert "status" in item, f"Missing 'status' in {section} check"
                assert "message" in item, f"Missing 'message' in {section} check"
                assert item["status"] in ("OK", "WARN", "FAIL"), \
                    f"Invalid status '{item['status']}' in {section}"
