#!/usr/bin/env python3
"""Run the configured RustkinsActivity clone without exposing local paths to the agent."""

import json
import platform
import subprocess
import sys
from pathlib import Path


RELEASE_PR = 9


def release_binary(config_dir):
    if platform.machine().lower() not in ("x86_64", "amd64"):
        return None
    if sys.platform == "linux":
        libc, version = platform.libc_ver()
        version_parts = version.split(".")
        if libc == "glibc" and all(part.isdecimal() for part in version_parts):
            if tuple(map(int, version_parts)) >= (2, 34):
                return config_dir / "bin" / f"pr-{RELEASE_PR}-linux-x86_64" / "rustkins-activity"
    if sys.platform == "win32":
        return config_dir / "bin" / f"pr-{RELEASE_PR}-windows-x86_64" / "rustkins-activity.exe"
    return None


def cli_command(config_dir):
    binary = release_binary(config_dir)
    if binary is not None and binary.is_file():
        return [str(binary)]
    return ["cargo", "run", "--quiet", "--locked", "--"]


def run(arguments, home=None):
    config_file = (home or Path.home()) / ".rustkins-skills" / "config.json"
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
        clone_value = config.get("activity_clone") if isinstance(config, dict) else None
        if not isinstance(clone_value, str) or not clone_value:
            raise ValueError("activity_clone absent de la configuration")
        clone = Path(clone_value).expanduser().resolve(strict=True)
        if not (clone / "Cargo.toml").is_file() or not (clone / ".git").exists():
            raise ValueError("activity_clone n'est pas un clone RustkinsActivity")
        forwarded = list(arguments)
        for index, argument in enumerate(arguments):
            if argument == "--input" and index + 1 < len(forwarded):
                forwarded[index + 1] = str(Path(forwarded[index + 1]).expanduser().resolve())
            elif argument.startswith("--input=") and argument != "--input=":
                path = Path(argument.partition("=")[2]).expanduser().resolve()
                forwarded[index] = f"--input={path}"
        return subprocess.run(
            [*cli_command(config_file.parent), "--config", str(config_file), *forwarded],
            cwd=clone,
            check=False,
        ).returncode
    except (OSError, ValueError) as error:
        print(f"RustkinsActivity : configuration ou lancement impossible : {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
