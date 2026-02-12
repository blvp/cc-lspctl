---
description: Run diagnostics on LSP configuration, marketplace, and server health
allowed-tools: [Bash, Read]
---

# lspctl: Doctor

Run comprehensive diagnostics on the LSP setup to identify configuration issues, missing binaries, and marketplace problems.

## Process

1. **Run diagnostics script**:
   ```bash
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/diagnose-lsp.py \
     --registry ${CLAUDE_PLUGIN_ROOT}/registry/servers.json \
     --scope user
   ```

   If the user specifies a scope (project or local), adjust `--scope` accordingly.

2. **Parse the output** and present results to the user organized by tier:

   - **Prerequisites**: Lua interpreter, Python version, config file, config syntax
   - **Marketplace**: Directory exists, marketplace.json valid, plugin directories, registration in settings
   - **Servers**: For each configured server — binary in PATH, binary responds, config alignment
   - **Known Issues**: Timing bugs, duplicate language mappings, shared install packages

3. **For each FAIL item**: Show the failure message and the suggested fix prominently.

4. **For each WARN item**: Show the warning and suggestion as informational.

5. **After displaying results**, provide actionable next steps:
   - If prerequisites fail: suggest installing missing tools
   - If marketplace issues: suggest running `/lspctl:sync`
   - If server binaries missing: suggest `/lspctl:install <server>`
   - If all checks pass: confirm the setup is healthy

## JSON Output Mode

For programmatic use, pass `--json-output` to get structured JSON:
```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/diagnose-lsp.py \
  --registry ${CLAUDE_PLUGIN_ROOT}/registry/servers.json \
  --scope user \
  --json-output
```

## Example Output

```
=== lspctl Doctor Report ===

  Prerequisites
    [OK]     Lua interpreter: Found lua at /opt/homebrew/bin/lua
    [OK]     Python version: Python 3.12 (>= 3.8)
    [OK]     Config file: Auto-detected ~/.claude/lsp-config.lua
    [OK]     Config syntax: Config parsed successfully

  Marketplace
    [OK]     Marketplace directory: Found ~/.claude/generated-lsp-marketplace
    [OK]     marketplace.json: Valid with 3 plugins
    [OK]     Plugin directories: All 3 plugin(s) have plugin.json and .lsp.json
    [OK]     Marketplace registration: generated-lsp registered in settings.json

  Servers (2)
    --- pylsp (Python LSP Server) ---
      [OK]     Binary in PATH: pylsp -> /usr/local/bin/pylsp
      [OK]     Binary responds: --version: pylsp v1.14.0
      [OK]     Config alignment: .lsp.json matches registry for python

    --- ts_ls (TypeScript Language Server) ---
      [FAIL]   Binary in PATH: typescript-language-server not found in PATH
               -> npm install -g typescript typescript-language-server

  Known Issues
    [WARN]   Claude Code #15521: Known timing bug on first load

  Summary: 14 checks — 12 OK, 1 warnings, 1 failures
```

## Notes

- Run `/lspctl:doctor` after `/lspctl:sync` to verify the setup
- Diagnostics do not modify any files; this is a read-only operation
- Use `--scope project` or `--scope local` if LSP config is project-level
