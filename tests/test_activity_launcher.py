import hashlib
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import URLError

import install
from shared import activity


class ActivityLauncherTests(unittest.TestCase):
    def test_uses_configured_clone_and_passes_config_to_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            config = home / ".rustkins-skills" / "config.json"
            config.parent.mkdir(parents=True)
            clone = Path(directory) / "clone avec espaces"
            clone.mkdir()
            (clone / "Cargo.toml").touch()
            (clone / ".git").mkdir()
            config.write_text(json.dumps({"activity_clone": str(clone)}), encoding="utf-8")

            binary = config.parent / "bin" / "rustkins-activity"
            binary.parent.mkdir()
            binary.touch()
            with (
                patch.object(activity, "release_binary", return_value=binary),
                patch.object(activity.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as execute,
            ):
                self.assertEqual(activity.run(["discover"], home), 0)

            execute.assert_called_once_with(
                [str(binary), "--config", str(config), "discover"],
                cwd=clone,
                check=False,
            )

            with patch.object(activity.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as execute:
                self.assertEqual(activity.run(["prepare-create", "--input", "payload.json"], home), 0)
            execute.assert_called_once_with(
                ["cargo", "run", "--quiet", "--locked", "--", "--config", str(config), "prepare-create", "--input",
                 str(Path("payload.json").resolve())],
                cwd=clone,
                check=False,
            )

            with (
                patch.object(activity, "release_binary", return_value=binary),
                patch.object(activity.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as execute,
            ):
                self.assertEqual(activity.run(["prepare-patch", "--input=payload.json"], home), 0)
            execute.assert_called_once_with(
                [str(binary), "--config", str(config), "prepare-patch", f"--input={Path('payload.json').resolve()}"],
                cwd=clone,
                check=False,
            )

    def test_missing_configuration_fails_without_starting_the_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(activity.subprocess, "run") as execute:
                self.assertEqual(activity.run(["discover"], Path(directory)), 1)
                execute.assert_not_called()

    def test_installs_and_reuses_the_verified_release_for_each_platform(self):
        with tempfile.TemporaryDirectory() as directory:
            config_dir = Path(directory)
            for platform, machine in (("linux", "x86_64"), ("win32", "AMD64")):
                with (
                    self.subTest(platform=platform),
                    patch.object(activity.sys, "platform", platform),
                    patch.object(activity.platform, "machine", return_value=machine),
                    patch.object(activity.platform, "libc_ver", return_value=("glibc", "2.34")),
                ):
                    binary = activity.release_binary(config_dir)
                    tag = binary.parent.name
                    archive_path = install.ACTIVITY_RELEASE_ASSETS[tag][0]
                    content = b"test release binary"
                    archive = io.BytesIO()
                    if platform == "win32":
                        with zipfile.ZipFile(archive, "w") as package:
                            package.writestr(binary.name, content)
                    else:
                        with tarfile.open(fileobj=archive, mode="w:gz") as package:
                            member = tarfile.TarInfo(binary.name)
                            member.size = len(content)
                            package.addfile(member, io.BytesIO(content))
                    digest = hashlib.sha256(archive.getvalue()).hexdigest()
                    archive.seek(0)
                    with (
                        patch.dict(install.ACTIVITY_RELEASE_ASSETS, {tag: (archive_path, digest)}),
                        patch.object(install, "urlopen", return_value=archive) as download,
                    ):
                        install.install_activity_release(config_dir)
                        install.install_activity_release(config_dir)
                    download.assert_called_once_with(f"{install.ACTIVITY_RELEASE_URL}/{tag}/{archive_path}", timeout=15)
                    self.assertEqual(binary.read_bytes(), content)
                    self.assertEqual(activity.cli_command(config_dir), [str(binary)])

    def test_linux_with_incompatible_libc_uses_cargo(self):
        with (
            patch.object(activity.sys, "platform", "linux"),
            patch.object(activity.platform, "machine", return_value="x86_64"),
        ):
            for libc in (("glibc", "2.31"), ("musl", "1.2.5")):
                with patch.object(activity.platform, "libc_ver", return_value=libc):
                    self.assertIsNone(activity.release_binary(Path("unused")))

    def test_invalid_archive_is_not_installed_and_network_failure_falls_back(self):
        with tempfile.TemporaryDirectory() as directory:
            config_dir = Path(directory)
            binary = config_dir / "bin" / "pr-9-linux-x86_64" / "rustkins-activity"
            with patch.object(activity, "release_binary", return_value=binary):
                with patch.object(install, "urlopen", return_value=io.BytesIO(b"invalid")):
                    with self.assertRaisesRegex(ValueError, "SHA-256"):
                        install.install_activity_release(config_dir)
                self.assertFalse(binary.exists())
                with patch.object(install, "urlopen", side_effect=URLError("offline")):
                    install.install_activity_release(config_dir)
                self.assertEqual(activity.cli_command(config_dir), ["cargo", "run", "--quiet", "--locked", "--"])
