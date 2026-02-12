#!/usr/bin/env python3
"""
Diagnose LSP configuration for Claude Code.

Runs tiered checks on prerequisites, marketplace structure, per-server
health, and known issues. Outputs human-readable or JSON diagnostics.

Usage:
    python3 diagnose-lsp.py \
        --registry <registry.json> \
        [--config <config.json>] \
        [--scope user|project|local]
"""

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_json(path: Path) -> dict:
    """Load JSON file."""
    with open(path) as f:
        return json.load(f)


def run_cmd(cmd: list[str], timeout: int = 10) -> tuple[int, str, str]:
    """Run a command with timeout. Returns (returncode, stdout, stderr)."""
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except FileNotFoundError:
        return 127, "", f"Command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return -1, "", f"Timed out after {timeout}s"


def check_result(name: str, status: str, message: str, suggestion: str = "") -> dict:
    """Build a single check result dict."""
    entry: dict[str, str] = {"name": name, "status": status, "message": message}
    if suggestion:
        entry["suggestion"] = suggestion
    return entry


# ---------------------------------------------------------------------------
# Tier 1 – Prerequisites
# ---------------------------------------------------------------------------

def check_lua_interpreter() -> dict:
    """Check that lua or luajit is available."""
    for interpreter in ("lua", "luajit"):
        rc, out, _ = run_cmd(["which", interpreter])
        if rc == 0:
            return check_result(
                "Lua interpreter", "OK",
                f"Found {interpreter} at {out}"
            )
    return check_result(
        "Lua interpreter", "FAIL",
        "Neither lua nor luajit found in PATH",
        "Install Lua: brew install lua  (or)  apt install lua5.4"
    )


def check_python_version() -> dict:
    """Check Python >= 3.8."""
    major, minor = sys.version_info[:2]
    if (major, minor) >= (3, 8):
        return check_result(
            "Python version", "OK",
            f"Python {major}.{minor} (>= 3.8)"
        )
    return check_result(
        "Python version", "FAIL",
        f"Python {major}.{minor} is below minimum 3.8",
        "Upgrade Python to 3.8 or later"
    )


def check_config_exists(config_path: Path | None, scope: str) -> dict:
    """Check that the user's lsp-config.lua file exists."""
    if config_path and config_path.exists():
        return check_result("Config file", "OK", f"Found {config_path}")

    # Auto-detect
    candidates = []
    if scope in ("project", "local"):
        candidates.append(Path.cwd() / ".claude" / "lsp-config.lua")
    candidates.append(Path.home() / ".claude" / "lsp-config.lua")

    for c in candidates:
        if c.exists():
            return check_result("Config file", "OK", f"Auto-detected {c}")

    searched = ", ".join(str(c) for c in candidates)
    return check_result(
        "Config file", "FAIL",
        f"No lsp-config.lua found (searched: {searched})",
        "Create ~/.claude/lsp-config.lua with your server list"
    )


def check_config_syntax(config_path: Path | None, lua_parser: Path | None, scope: str) -> dict:
    """Run the Lua parser on the config file and return parsed JSON."""
    # Resolve config path
    resolved = config_path
    if not resolved or not resolved.exists():
        candidates = []
        if scope in ("project", "local"):
            candidates.append(Path.cwd() / ".claude" / "lsp-config.lua")
        candidates.append(Path.home() / ".claude" / "lsp-config.lua")
        for c in candidates:
            if c.exists():
                resolved = c
                break

    if not resolved or not resolved.exists():
        return check_result(
            "Config syntax", "FAIL",
            "Config file not found; cannot check syntax"
        )

    # Resolve Lua parser
    if not lua_parser:
        lua_parser = Path(__file__).parent / "parse-lua-config.lua"
    if not lua_parser.exists():
        return check_result(
            "Config syntax", "FAIL",
            f"Lua parser not found at {lua_parser}",
            "Ensure parse-lua-config.lua is in the scripts/ directory"
        )

    rc, out, err = run_cmd(["lua", str(lua_parser), str(resolved)])
    if rc != 0:
        return check_result(
            "Config syntax", "FAIL",
            f"Parse error: {err}",
            "Fix Lua syntax in your lsp-config.lua"
        )

    # Validate JSON output
    try:
        json.loads(out)
    except json.JSONDecodeError as e:
        return check_result(
            "Config syntax", "FAIL",
            f"Parser produced invalid JSON: {e}"
        )

    return check_result("Config syntax", "OK", "Config parsed successfully")


def run_prerequisites(config_path: Path | None, lua_parser: Path | None, scope: str) -> list[dict]:
    """Run all prerequisite checks."""
    return [
        check_lua_interpreter(),
        check_python_version(),
        check_config_exists(config_path, scope),
        check_config_syntax(config_path, lua_parser, scope),
    ]


# ---------------------------------------------------------------------------
# Tier 2 – Marketplace
# ---------------------------------------------------------------------------

def check_marketplace_exists(marketplace_dir: Path) -> dict:
    if marketplace_dir.is_dir():
        return check_result(
            "Marketplace directory", "OK",
            f"Found {marketplace_dir}"
        )
    return check_result(
        "Marketplace directory", "FAIL",
        f"Directory not found: {marketplace_dir}",
        "Run /lspctl:sync to generate the marketplace"
    )


def check_marketplace_json(marketplace_dir: Path) -> dict:
    mp_path = marketplace_dir / ".claude-plugin" / "marketplace.json"
    if not mp_path.exists():
        return check_result(
            "marketplace.json", "FAIL",
            f"Missing: {mp_path}",
            "Run /lspctl:sync to regenerate"
        )
    try:
        data = load_json(mp_path)
    except json.JSONDecodeError as e:
        return check_result(
            "marketplace.json", "FAIL",
            f"Invalid JSON: {e}"
        )

    required = ("name", "plugins")
    missing = [k for k in required if k not in data]
    if missing:
        return check_result(
            "marketplace.json", "WARN",
            f"Missing fields: {', '.join(missing)}"
        )
    return check_result(
        "marketplace.json", "OK",
        f"Valid with {len(data.get('plugins', []))} plugins"
    )


def check_plugin_directories(marketplace_dir: Path, registry: dict) -> dict:
    mp_path = marketplace_dir / ".claude-plugin" / "marketplace.json"
    if not mp_path.exists():
        return check_result(
            "Plugin directories", "FAIL",
            "marketplace.json missing; cannot verify plugins"
        )
    try:
        data = load_json(mp_path)
    except json.JSONDecodeError:
        return check_result(
            "Plugin directories", "FAIL",
            "Cannot parse marketplace.json"
        )

    problems = []
    plugins = data.get("plugins", [])
    for plugin in plugins:
        name = plugin.get("name", "unknown")
        plugin_dir = marketplace_dir / "plugins" / name
        pj = plugin_dir / ".claude-plugin" / "plugin.json"
        lj = plugin_dir / ".lsp.json"
        if not pj.exists():
            problems.append(f"{name}: missing plugin.json")
        if not lj.exists():
            problems.append(f"{name}: missing .lsp.json")

    if problems:
        return check_result(
            "Plugin directories", "WARN",
            f"{len(problems)} issue(s): " + "; ".join(problems[:5]),
            "Run /lspctl:sync to regenerate"
        )
    return check_result(
        "Plugin directories", "OK",
        f"All {len(plugins)} plugin(s) have plugin.json and .lsp.json"
    )


def check_marketplace_registered(settings_path: Path) -> dict:
    if not settings_path.exists():
        return check_result(
            "Marketplace registration", "WARN",
            f"Settings file not found: {settings_path}",
            "Run /lspctl:sync to register the marketplace"
        )
    try:
        settings = load_json(settings_path)
    except json.JSONDecodeError:
        return check_result(
            "Marketplace registration", "FAIL",
            f"Cannot parse {settings_path}"
        )

    mkts = settings.get("extraKnownMarketplaces", {})
    if "generated-lsp" in mkts:
        return check_result(
            "Marketplace registration", "OK",
            "generated-lsp registered in settings.json"
        )
    return check_result(
        "Marketplace registration", "FAIL",
        "generated-lsp not found in extraKnownMarketplaces",
        "Run /lspctl:sync to register the marketplace"
    )


def run_marketplace_checks(marketplace_dir: Path, settings_path: Path, registry: dict) -> list[dict]:
    return [
        check_marketplace_exists(marketplace_dir),
        check_marketplace_json(marketplace_dir),
        check_plugin_directories(marketplace_dir, registry),
        check_marketplace_registered(settings_path),
    ]


# ---------------------------------------------------------------------------
# Tier 3 – Per-Server
# ---------------------------------------------------------------------------

def check_binary(command: str) -> dict:
    rc, out, _ = run_cmd(["which", command])
    if rc == 0:
        return check_result("Binary in PATH", "OK", f"{command} -> {out}")
    return check_result(
        "Binary in PATH", "FAIL",
        f"{command} not found in PATH"
    )


def check_binary_responds(command: str, args: list[str]) -> dict:
    rc, out, err = run_cmd([command, "--version"], timeout=5)
    if rc == 0:
        version = out.split("\n")[0][:80] if out else "(no output)"
        return check_result(
            "Binary responds", "OK",
            f"--version: {version}"
        )
    if rc == 127:
        return check_result(
            "Binary responds", "FAIL",
            "Binary not found"
        )
    # Some servers don't support --version but still run; treat as WARN
    return check_result(
        "Binary responds", "WARN",
        f"--version exited {rc}: {(err or out)[:120]}"
    )


def check_server_health(
    name: str, entry: dict, marketplace_dir: Path
) -> list[dict]:
    """Run binary + config alignment checks for a single server."""
    results = []
    command = entry["command"]

    results.append(check_binary(command))
    results.append(check_binary_responds(command, entry.get("args", [])))

    # Check if the generated plugin exists and its .lsp.json aligns
    plugin_name = entry["pluginName"]
    lsp_path = marketplace_dir / "plugins" / plugin_name / ".lsp.json"
    if lsp_path.exists():
        try:
            lsp_data = load_json(lsp_path)
            # Verify command matches
            for lang_key, lang_cfg in lsp_data.items():
                if lang_cfg.get("command") != command:
                    results.append(check_result(
                        "Config alignment", "WARN",
                        f".lsp.json command '{lang_cfg.get('command')}' != registry '{command}'",
                        "Run /lspctl:sync to regenerate"
                    ))
                else:
                    results.append(check_result(
                        "Config alignment", "OK",
                        f".lsp.json matches registry for {lang_key}"
                    ))
        except json.JSONDecodeError:
            results.append(check_result(
                "Config alignment", "FAIL",
                f"Cannot parse {lsp_path}"
            ))
    else:
        results.append(check_result(
            "Plugin generated", "WARN",
            f"No generated plugin found for {plugin_name}",
            "Run /lspctl:sync to generate"
        ))

    return results


def run_server_checks(
    config: dict | None, registry: dict, marketplace_dir: Path
) -> dict[str, list[dict]]:
    """Run per-server checks. Returns {server_name: [results]}."""
    servers: dict[str, list[dict]] = {}
    if not config:
        return servers

    for server_name in config.get("ensure_installed", []):
        if server_name not in registry:
            servers[server_name] = [check_result(
                "Registry lookup", "FAIL",
                f"'{server_name}' not found in registry"
            )]
            continue
        entry = registry[server_name]
        servers[server_name] = check_server_health(server_name, entry, marketplace_dir)

    return servers


# ---------------------------------------------------------------------------
# Tier 4 – Known Issues
# ---------------------------------------------------------------------------

def run_known_issues(config: dict | None, registry: dict) -> list[dict]:
    results = []

    # Claude Code timing bug
    results.append(check_result(
        "Claude Code #15521", "WARN",
        "Claude Code has a known timing bug where LSP servers may not "
        "start on first load. Reloading the session usually fixes this.",
        "If LSP features don't work, reload Claude Code"
    ))

    if not config:
        return results

    # Detect multiple servers for the same language
    lang_servers: dict[str, list[str]] = defaultdict(list)
    for server_name in config.get("ensure_installed", []):
        entry = registry.get(server_name)
        if entry:
            lang_servers[entry["language"]].append(server_name)

    for lang, names in lang_servers.items():
        if len(names) > 1:
            results.append(check_result(
                f"Duplicate language: {lang}", "WARN",
                f"Multiple servers for {lang}: {', '.join(names)}. "
                f"Only one will be active per file extension.",
                f"Consider keeping only one {lang} server"
            ))

    # Deduplicate install suggestions for shared packages
    install_packages: dict[str, list[str]] = defaultdict(list)
    for server_name in config.get("ensure_installed", []):
        entry = registry.get(server_name)
        if not entry:
            continue
        for method, cmd in entry.get("installCommands", {}).items():
            install_packages[cmd].append(server_name)

    for cmd, names in install_packages.items():
        if len(names) > 1:
            results.append(check_result(
                "Shared install package", "WARN",
                f"'{cmd}' installs binaries for multiple servers: {', '.join(names)}. "
                f"Uninstalling the package will affect all of them."
            ))

    return results


# ---------------------------------------------------------------------------
# Summary and Output
# ---------------------------------------------------------------------------

def compute_summary(report: dict) -> dict[str, int]:
    counts: dict[str, int] = {"ok": 0, "warn": 0, "fail": 0}
    for section in ("prerequisites", "marketplace", "known_issues"):
        for item in report.get(section, []):
            counts[item["status"].lower()] += 1
    for checks in report.get("servers", {}).values():
        for item in checks:
            counts[item["status"].lower()] += 1
    return counts


def print_section(title: str, items: list[dict]) -> None:
    print(f"\n  {title}")
    for item in items:
        status = item["status"]
        marker = {"OK": "[OK]", "WARN": "[WARN]", "FAIL": "[FAIL]"}.get(status, "[??]")
        print(f"    {marker:8s} {item['name']}: {item['message']}")
        if item.get("suggestion"):
            print(f"             -> {item['suggestion']}")


def print_report(report: dict) -> None:
    print("=== lspctl Doctor Report ===")

    print_section("Prerequisites", report["prerequisites"])
    print_section("Marketplace", report["marketplace"])

    servers = report.get("servers", {})
    if servers:
        print(f"\n  Servers ({len(servers)})")
        for name, checks in servers.items():
            entry = report.get("_registry", {}).get(name, {})
            desc = entry.get("description", name)
            print(f"\n    --- {name} ({desc}) ---")
            for item in checks:
                status = item["status"]
                marker = {"OK": "[OK]", "WARN": "[WARN]", "FAIL": "[FAIL]"}.get(status, "[??]")
                print(f"      {marker:8s} {item['name']}: {item['message']}")
                if item.get("suggestion"):
                    print(f"               -> {item['suggestion']}")

    print_section("Known Issues", report["known_issues"])

    summary = report["summary"]
    total = summary["ok"] + summary["warn"] + summary["fail"]
    print(f"\n  Summary: {total} checks — "
          f"{summary['ok']} OK, {summary['warn']} warnings, {summary['fail']} failures")

    if summary["fail"] > 0:
        print("\n  Fix FAIL items above and re-run /lspctl:doctor")
    elif summary["warn"] > 0:
        print("\n  All critical checks passed. Review warnings above.")
    else:
        print("\n  All checks passed!")


# ---------------------------------------------------------------------------
# Path resolution
# ---------------------------------------------------------------------------

def get_scope_paths(scope: str) -> tuple[Path, Path]:
    """Get marketplace output and settings paths based on scope."""
    home = Path.home()
    cwd = Path.cwd()
    if scope == "user":
        output = home / ".claude" / "generated-lsp-marketplace"
        settings = home / ".claude" / "settings.json"
    elif scope == "project":
        output = cwd / ".claude" / "generated-lsp-marketplace"
        settings = cwd / ".claude" / "settings.json"
    elif scope == "local":
        output = cwd / ".claude" / "generated-lsp-marketplace"
        settings = cwd / ".claude" / "settings.local.json"
    else:
        raise ValueError(f"Unknown scope: {scope}")
    return output, settings


def resolve_config(config_arg: Path | None, scope: str) -> dict | None:
    """Try to load parsed config JSON; return None if unavailable."""
    if config_arg and config_arg.exists():
        try:
            return load_json(config_arg)
        except json.JSONDecodeError:
            return None

    # Try running the Lua parser directly
    lua_config = None
    candidates = []
    if scope in ("project", "local"):
        candidates.append(Path.cwd() / ".claude" / "lsp-config.lua")
    candidates.append(Path.home() / ".claude" / "lsp-config.lua")

    for c in candidates:
        if c.exists():
            lua_config = c
            break

    if not lua_config:
        return None

    parser_script = Path(__file__).parent / "parse-lua-config.lua"
    if not parser_script.exists():
        return None

    rc, out, _ = run_cmd(["lua", str(parser_script), str(lua_config)])
    if rc != 0:
        return None

    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Diagnose LSP configuration for Claude Code"
    )
    parser.add_argument(
        "--registry", type=Path, required=True,
        help="Path to server registry JSON"
    )
    parser.add_argument(
        "--config", type=Path, default=None,
        help="Path to parsed config JSON (auto-detected if omitted)"
    )
    parser.add_argument(
        "--lua-parser", type=Path, default=None,
        help="Path to parse-lua-config.lua"
    )
    parser.add_argument(
        "--scope", choices=["user", "project", "local"], default="user",
        help="Scope for marketplace and settings paths (default: user)"
    )
    parser.add_argument(
        "--output", type=Path, default=None,
        help="Marketplace directory (overrides --scope)"
    )
    parser.add_argument(
        "--settings", type=Path, default=None,
        help="Path to settings.json (overrides --scope)"
    )
    parser.add_argument(
        "--json-output", action="store_true",
        help="Output results as JSON"
    )

    args = parser.parse_args()

    # Resolve paths
    scope_output, scope_settings = get_scope_paths(args.scope)
    marketplace_dir = args.output or scope_output
    settings_path = args.settings or scope_settings

    # Load registry
    registry = load_json(args.registry)

    # Try loading config
    config = resolve_config(args.config, args.scope)

    # Run all tiers
    report: dict[str, Any] = {}
    report["prerequisites"] = run_prerequisites(args.config, args.lua_parser, args.scope)
    report["marketplace"] = run_marketplace_checks(marketplace_dir, settings_path, registry)
    report["servers"] = run_server_checks(config, registry, marketplace_dir)
    report["known_issues"] = run_known_issues(config, registry)
    report["summary"] = compute_summary(report)

    if args.json_output:
        print(json.dumps(report, indent=2))
    else:
        # Stash registry for human-readable descriptions (not in JSON output)
        report["_registry"] = registry
        print_report(report)


if __name__ == "__main__":
    main()
