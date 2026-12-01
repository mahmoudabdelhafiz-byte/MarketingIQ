"""Print shell ``export`` lines for the application's cPanel settings.

cPanel "Setup Python App" settings are not inherited by cron jobs or interactive shells. They are
read from ``SetEnv`` lines in the application's ``.htaccess`` and, where cPanel keeps them only
in its own configuration (CloudLinux), from ``cloudlinux-selector``. Load them before a job::

    eval "$(python -m marketingiq.jobs.print_htaccess_env)"

Only uppercase variable names are exported, and values are shell-quoted.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

_SETENV = re.compile(r"^\s*SetEnv\s+([A-Z][A-Z0-9_]*)\s+(.*?)\s*$")


def export_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        match = _SETENV.match(raw)
        if not match:
            continue
        name, value = match.group(1), match.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        lines.append(f"export {name}={shlex.quote(value)}")
    return lines


def selector_exports(root: Path) -> list[str]:
    """Settings saved in cPanel's Python app configuration (CloudLinux), if available."""

    try:
        raw = subprocess.run(
            ["cloudlinux-selector", "get", "--json", "--interpreter", "python"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=30,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return []
    home = Path(os.environ.get("HOME", "")).resolve()
    try:
        app_root = str(root.resolve().relative_to(home))
    except ValueError:
        app_root = str(root)
    env = None
    for version in (data.get("available_versions") or {}).values():
        for user in ((version or {}).get("users") or {}).values():
            app = ((user or {}).get("applications") or {}).get(app_root)
            if app is not None:
                env = app.get("env_vars") or {}
    return [
        f"export {name}={shlex.quote(str(value))}"
        for name, value in sorted((env or {}).items())
        if re.fullmatch(r"[A-Z][A-Z0-9_]*", name)
    ]


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0] if args else os.environ.get("MARKETINGIQ_PROJECT_ROOT") or Path.cwd())
    path = root / ".htaccess"
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    lines = export_lines(text)
    names = {line.split("=", 1)[0] for line in lines}
    # Settings missing from .htaccess come from cPanel's own configuration.
    lines += [line for line in selector_exports(root) if line.split("=", 1)[0] not in names]
    if not lines:
        print(f"echo 'MarketingIQ: no settings found for {shlex.quote(str(root))}' >&2")
        raise SystemExit(1)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
