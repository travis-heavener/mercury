#!/usr/bin/env python3
"""
Update Utility Test Suite

Validates version parsing, process detection, XML configuration reconciliation,
pre-flight syntax verification, and atomic rollback in conf/update.py.
"""

import hashlib
import json
import os
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "conf"))
import update

class TestUpdateUtility(unittest.TestCase):

    def setUp(self):
        # Resolve repository paths
        self.repo_root = Path(__file__).resolve().parent.parent
        self.default_conf_path = self.repo_root / "conf" / "default" / "mercury.conf"
        self.binary_name = "mercury.exe" if sys.platform in ("win32", "cygwin") else "mercury"
        self.binary_path = self.repo_root / os.environ.get("MERCURY_BIN", f"bin/{self.binary_name}")

    # ==================== Version Parsing Tests ====================

    def test_parse_version(self):
        # Verify version tuple conversions
        self.assertEqual(update.parse_version("v0.35.0"), (0, 35, 0))
        self.assertEqual(update.parse_version("Mercury v1.2.3"), (1, 2, 3))
        self.assertEqual(update.parse_version("0.34.1"), (0, 34, 1))
        self.assertEqual(update.parse_version("v2.0.0-rc1"), (2, 0, 0))
        self.assertTrue(update.parse_version("v0.36.0") > update.parse_version("v0.35.0"))
        self.assertTrue(update.parse_version("v0.35.1") > update.parse_version("v0.35.0"))
        self.assertTrue(update.parse_version("v1.0.0") > update.parse_version("v0.35.0"))

    def test_get_current_version(self):
        # Verify reading version from root directory
        version_str = update.get_current_version(self.repo_root)
        self.assertTrue(version_str.startswith("v"))
        self.assertTrue(len(version_str.split(".")) >= 3)

    # ==================== Asset Selection Tests ====================

    def test_select_platform_asset_linux(self):
        assets = [
            {
                "name": "Windows_v0_35_0.zip",
                "browser_download_url": "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Windows_v0_35_0.zip"
            },
            {
                "name": "Linux_v0_35_0.tar.gz",
                "browser_download_url": "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Linux_v0_35_0.tar.gz"
            },
        ]
        url, name = update.select_platform_asset(assets, "v0.35.0", "linux", "x86_64")
        self.assertEqual(name, "Linux_v0_35_0.tar.gz")
        self.assertEqual(url, "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Linux_v0_35_0.tar.gz")

    def test_select_platform_asset_windows(self):
        assets = [
            {
                "name": "Windows_v0_35_0.zip",
                "browser_download_url": "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Windows_v0_35_0.zip"
            },
            {
                "name": "Linux_v0_35_0.tar.gz",
                "browser_download_url": "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Linux_v0_35_0.tar.gz"
            },
        ]
        url, name = update.select_platform_asset(assets, "v0.35.0", "win32", "x86_64")
        self.assertEqual(name, "Windows_v0_35_0.zip")
        self.assertEqual(url, "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Windows_v0_35_0.zip")

    def test_select_platform_asset_with_both_architectures(self):
        tag = "v1.2.3"
        cases = [
            ("linux", "arm64", "glibc", "Linux_arm64_v1_2_3.tar.gz"),
            ("win32", "arm64", "glibc", "Windows_arm64_v1_2_3.zip"),
            ("linux", "x86_64", "glibc", "Linux_v1_2_3.tar.gz"),
            ("win32", "x86_64", "glibc", "Windows_v1_2_3.zip"),
            ("linux", "x86_64", "musl", "Linux_musl_x86_64_v1_2_3.tar.gz"),
            ("linux", "arm64", "musl", "Linux_musl_arm64_v1_2_3.tar.gz"),
        ]
        assets = [{"name": name, "browser_download_url": f"https://example.com/{name}"} for _, _, _, name in cases]
        for platform_name, arch, libc, name in cases:
            with self.subTest(platform=platform_name, arch=arch, libc=libc):
                expected = (f"https://example.com/{name}", name)
                self.assertEqual(update.select_platform_asset(assets, tag, platform_name, arch, libc), expected)
                self.assertEqual(update.construct_direct_asset_url(tag, platform_name, arch, libc)[1], name)
                other_assets = [asset for asset in assets if asset["name"] != name]
                with self.assertRaisesRegex(RuntimeError, "has no archive"):
                    update.select_platform_asset(other_assets, tag, platform_name, arch, libc)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Requires Linux confstr support")
    def test_get_linux_libc(self):
        with patch.object(update.os, "confstr", return_value="glibc 2.35"):
            self.assertEqual(update.get_linux_libc("x86_64"), "glibc")
        with patch.object(update.os, "confstr", side_effect=ValueError), patch.object(update, "Path") as path:
            path.return_value.is_file.return_value = True
            self.assertEqual(update.get_linux_libc("arm64"), "musl")
            path.assert_called_once_with("/lib/ld-musl-aarch64.so.1")
            path.return_value.is_file.return_value = False
            with self.assertRaisesRegex(RuntimeError, "Unable to identify Linux libc"):
                update.get_linux_libc("x86_64")

    def test_download_verifies_checksum_for_selected_target(self):
        tag = "v1.2.3"
        base = f"https://github.com/travis-heavener/mercury/releases/download/{tag}"
        # Put ARM64 first to reproduce the ordering that broke older updaters
        targets = [
            ("linux", "arm64", "glibc", "Linux_arm64_v1_2_3.tar.gz", "linuxHashArm64"),
            ("linux", "x86_64", "glibc", "Linux_v1_2_3.tar.gz", "linuxHash"),
            ("linux", "arm64", "musl", "Linux_musl_arm64_v1_2_3.tar.gz", "linuxMuslHashArm64"),
            ("linux", "x86_64", "musl", "Linux_musl_x86_64_v1_2_3.tar.gz", "linuxMuslHash"),
            ("win32", "arm64", "glibc", "Windows_arm64_v1_2_3.zip", "winHashArm64"),
            ("win32", "x86_64", "glibc", "Windows_v1_2_3.zip", "winHash"),
        ]
        assets = [{"name": name, "browser_download_url": f"{base}/{name}"} for _, _, _, name, _ in targets]
        entry = {"name": tag}
        for _, _, _, name, key in targets:
            entry[key] = hashlib.sha256(name.encode()).hexdigest()

        for platform_name, arch, libc, name, _ in targets:
            for mode in ("api", "direct", "wrong archive"):
                with self.subTest(name=name, mode=mode), tempfile.TemporaryDirectory() as directory:
                    config = Path(directory) / "mercury.conf"
                    config.touch()
                    args = ["update.py", "--root", directory, "--config", str(config), "--version", tag]
                    response = BytesIO(json.dumps([entry]).encode())
                    output = StringIO()
                    with (
                        patch.object(update.sys, "argv", args),
                        patch.object(update.sys, "platform", platform_name),
                        patch.object(update, "is_mercury_running", return_value=False),
                        patch.object(update, "get_current_version", return_value="v1.2.2"),
                        patch.object(update, "get_release_architecture", return_value=arch),
                        patch.object(update, "get_linux_libc", return_value=libc),
                        patch.object(update, "fetch_release_info", return_value={"assets": assets},
                                     side_effect=RuntimeError("API unavailable") if mode == "direct" else None),
                        patch.object(update.urllib.request, "urlopen", return_value=response),
                        patch.object(update, "download_file", side_effect=lambda url, dest: dest.write_bytes(
                            b"wrong archive" if mode == "wrong archive" else url.rsplit("/", 1)[-1].encode()
                        )) as download,
                        patch.object(update, "extract_archive", side_effect=RuntimeError("Stop before installation")) as extract,
                        redirect_stdout(output),
                        self.assertRaises(SystemExit) as raised,
                    ):
                        update.main()
                    self.assertEqual(raised.exception.code, 1)
                    self.assertEqual(download.call_args.args[0], f"{base}/{name}")
                    if mode == "wrong archive":
                        extract.assert_not_called()
                        self.assertIn("digest mismatch", output.getvalue())
                    else:
                        extract.assert_called_once()
                        self.assertIn("Verified SHA-256", output.getvalue())

    def test_musl_update_requires_published_checksum(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "mercury.conf"
            config.touch()
            args = ["update.py", "--root", directory, "--config", str(config), "--version", "v1.2.3"]
            asset = "Linux_musl_arm64_v1_2_3.tar.gz"
            url = f"https://example.com/{asset}"
            release = {"assets": [{"name": asset, "browser_download_url": url}]}
            output = StringIO()
            with (
                patch.object(update.sys, "argv", args),
                patch.object(update.sys, "platform", "linux"),
                patch.object(update, "is_mercury_running", return_value=False),
                patch.object(update, "get_current_version", return_value="v1.2.2"),
                patch.object(update, "get_release_architecture", return_value="arm64"),
                patch.object(update, "get_linux_libc", return_value="musl"),
                patch.object(update, "fetch_release_info", return_value=release),
                patch.object(update, "download_file") as download,
                patch.object(update, "compute_sha256", return_value="a" * 64),
                patch.object(update, "fetch_expected_release_hash", return_value=None) as fetch_hash,
                patch.object(update, "extract_archive") as extract,
                redirect_stdout(output),
                self.assertRaises(SystemExit) as raised,
            ):
                update.main()
            self.assertEqual(raised.exception.code, 1)
            self.assertIn(f"No published SHA-256 digest for {asset}", output.getvalue())
            self.assertEqual(download.call_args.args[0], url)
            fetch_hash.assert_called_once_with("v1.2.3", "linux", "arm64", "musl")
            extract.assert_not_called()

    def test_select_legacy_debian_asset(self):
        name = "Debian_v0_29_2.tar.gz"
        url = f"https://example.com/{name}"
        assets = [{"name": name, "browser_download_url": url}]
        self.assertEqual(update.select_platform_asset(assets, "v0.29.2", "linux", "x86_64"), (url, name))
        with self.assertRaisesRegex(RuntimeError, "has no archive"):
            update.select_platform_asset(assets, "v0.29.2", "linux", "arm64")

    def test_get_release_architecture(self):
        with patch.object(update.sys, "platform", "linux"):
            for machine, arch in [("aarch64", "arm64"), ("ARM64", "arm64"), ("AMD64", "x86_64"), ("x86_64", "x86_64")]:
                with self.subTest(machine=machine), patch.object(update.platform, "machine", return_value=machine):
                    self.assertEqual(update.get_release_architecture(), arch)
            with patch.object(update.platform, "machine", return_value="i686"):
                with self.assertRaisesRegex(RuntimeError, "Unsupported release architecture"):
                    update.get_release_architecture()

    def test_get_release_architecture_windows_emulation(self):
        import ctypes
        from ctypes import wintypes

        def query_machine(process, process_machine, native_machine):
            ctypes.cast(process_machine, ctypes.POINTER(wintypes.USHORT))[0] = 0x8664
            ctypes.cast(native_machine, ctypes.POINTER(wintypes.USHORT))[0] = 0xAA64
            return 1

        kernel32 = Mock()
        kernel32.IsWow64Process2.side_effect = query_machine
        with (
            patch.object(update.sys, "platform", "win32"),
            patch.object(update.platform, "machine", return_value="AMD64"),
            patch.object(ctypes, "WinDLL", return_value=kernel32, create=True)
        ):
            self.assertEqual(update.get_release_architecture(), "arm64")

    def test_compute_sha256(self):
        # Verify SHA-256 calculation on known content
        with tempfile.NamedTemporaryFile(delete=False) as f:
            temp_path = Path(f.name)
            temp_path.write_bytes(b"Mercury Test Content\n")

        try:
            digest = update.compute_sha256(temp_path)
            # Precomputed sha256 for "Mercury Test Content\n"
            expected = hashlib.sha256(b"Mercury Test Content\n").hexdigest()
            self.assertEqual(digest, expected)
        finally:
            temp_path.unlink(missing_ok=True)

    def test_fetch_expected_release_hash_parsing(self):
        # Mock releases.json response from website
        mock_json = (
            '[\n'
            '    {\n'
            '        "name": "v0.35.0",\n'
            '        "linuxHash": "11109bd69ce1e2a685d7290d9e5d10c3dcd5804ebc566f9f06b4eb80b9f192ab",\n'
            '        "winHash": "8cc8355d9866964a1ed9b5ad0f947c190212f412d4506b050217fe1887967312",\n'
            '        "linuxHashArm64": "linux-arm64-hash",\n'
            '        "linuxMuslHash": "linux-musl-hash",\n'
            '        "linuxMuslHashArm64": "linux-musl-arm64-hash",\n'
            '        "winHashArm64": "win-arm64-hash"\n'
            '    },\n'
            '    {\n'
            '        "name": "v0.34.0",\n'
            '        "linuxHash": "legacy-linux-hash"\n'
            '    }\n'
            ']\n'
        )
        class MockResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self):
                return mock_json.encode("utf-8")

        orig_urlopen = update.urllib.request.urlopen
        update.urllib.request.urlopen = lambda req, timeout=10: MockResponse()
        try:
            linux_hash = update.fetch_expected_release_hash("v0.35.0", "linux", "x86_64")
            win_hash = update.fetch_expected_release_hash("v0.35.0", "win32", "x86_64")
            self.assertEqual(linux_hash, "11109bd69ce1e2a685d7290d9e5d10c3dcd5804ebc566f9f06b4eb80b9f192ab")
            self.assertEqual(win_hash, "8cc8355d9866964a1ed9b5ad0f947c190212f412d4506b050217fe1887967312")
            self.assertEqual(update.fetch_expected_release_hash("v0.35.0", "linux", "arm64"), "linux-arm64-hash")
            self.assertEqual(update.fetch_expected_release_hash("v0.35.0", "win32", "arm64"), "win-arm64-hash")
            self.assertEqual(update.fetch_expected_release_hash("v0.35.0", "linux", "x86_64", "musl"), "linux-musl-hash")
            self.assertEqual(update.fetch_expected_release_hash("v0.35.0", "linux", "arm64", "musl"), "linux-musl-arm64-hash")
            self.assertIsNone(update.fetch_expected_release_hash("v0.34.0", "linux", "x86_64", "musl"))
            self.assertIsNone(update.fetch_expected_release_hash("v0.34.0", "linux", "arm64"))
        finally:
            update.urllib.request.urlopen = orig_urlopen

    def test_construct_direct_asset_url(self):
        # Verify direct download URL generation without API
        url_linux, name_linux = update.construct_direct_asset_url("v0.35.0", "linux", "x86_64")
        self.assertEqual(name_linux, "Linux_v0_35_0.tar.gz")
        self.assertEqual(
            url_linux,
            "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Linux_v0_35_0.tar.gz"
        )

        url_win, name_win = update.construct_direct_asset_url("v0.35.0", "win32", "x86_64")
        self.assertEqual(name_win, "Windows_v0_35_0.zip")
        self.assertEqual(
            url_win,
            "https://github.com/travis-heavener/mercury/releases/download/v0.35.0/Windows_v0_35_0.zip"
        )

    def test_fetch_latest_remote_version_parsing(self):
        # Mock remote response matching official /latest format
        class MockResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self):
                return b"Mercury v0.35.0\n"

        orig_urlopen = update.urllib.request.urlopen
        update.urllib.request.urlopen = lambda req, timeout=10: MockResponse()
        try:
            version_str = update.fetch_latest_remote_version()
            self.assertEqual(version_str, "v0.35.0")
        finally:
            update.urllib.request.urlopen = orig_urlopen

    # ==================== XML Reconciliation Tests ====================

    def test_reconcile_config_preserves_customizations(self):
        # Setup temporary mock configuration w/ custom values
        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            user_conf = tmp_dir / "user.conf"
            template_conf = tmp_dir / "template.conf"

            # Create user config w/ custom port and salt
            user_xml = (
                "<Mercury>\n"
                "    <Port> 9090 </Port>\n"
                "    <DocumentRoot> ./custom_public/ </DocumentRoot>\n"
                "    <ClientSecurityIPSalt> custom_salt_xyz </ClientSecurityIPSalt>\n"
                "    <Match pattern=\"^/api/.*$\">\n"
                "        <Header name=\"X-Custom\"> 1 </Header>\n"
                "    </Match>\n"
                "</Mercury>\n"
            )
            user_conf.write_text(user_xml)

            # Create template config w/ default values and extra setting
            template_xml = (
                "<Mercury>\n"
                "    <Port> 80 </Port>\n"
                "    <DocumentRoot> ./public/ </DocumentRoot>\n"
                "    <ClientSecurityIPSalt> default_salt </ClientSecurityIPSalt>\n"
                "    <StartupCheckLatestRelease> true </StartupCheckLatestRelease>\n"
                "    <MaxRequestBody> 268435456 </MaxRequestBody>\n"
                "    <Match pattern=\"^.*$\">\n"
                "        <ShowDirectoryIndexes> on </ShowDirectoryIndexes>\n"
                "    </Match>\n"
                "</Mercury>\n"
            )
            template_conf.write_text(template_xml)

            reconciled_tree, reconciled_text, added_tags = update.reconcile_config(user_conf, template_conf)
            root = reconciled_tree.getroot()

            # Verify user customizations were preserved
            self.assertEqual(root.find("Port").text.strip(), "9090")
            self.assertEqual(root.find("DocumentRoot").text.strip(), "./custom_public/")
            self.assertEqual(root.find("ClientSecurityIPSalt").text.strip(), "custom_salt_xyz")

            # Verify user Match rule was preserved and template Match rule was not copied
            match_nodes = root.findall("Match")
            self.assertEqual(len(match_nodes), 1)
            self.assertEqual(match_nodes[0].attrib.get("pattern"), "^/api/.*$")

            # Verify missing scalar settings were appended
            self.assertIn("StartupCheckLatestRelease", added_tags)
            self.assertIn("MaxRequestBody", added_tags)
            self.assertEqual(root.find("StartupCheckLatestRelease").text.strip(), "true")
            self.assertEqual(root.find("MaxRequestBody").text.strip(), "268435456")

            # Verify existing structure and text were preserved in text
            self.assertIn("\n    <Port> 9090 </Port>\n    <DocumentRoot> ./custom_public/ </DocumentRoot>", reconciled_text)

    def test_reconcile_config_exact_text_when_up_to_date(self):
        # Verify untouched byte-for-byte preservation when no tags are missing
        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            user_conf = tmp_dir / "user.conf"
            template_conf = tmp_dir / "template.conf"

            user_xml = (
                "<Mercury>\n"
                "    <!-- Important custom port -->\n"
                "    <Port> 8080 </Port>\n\n"
                "    <DocumentRoot> ./public/ </DocumentRoot>\n"
                "</Mercury>\n"
            )
            user_conf.write_text(user_xml)
            template_conf.write_text(user_xml)

            _, reconciled_text, added_tags = update.reconcile_config(user_conf, template_conf)
            self.assertEqual(added_tags, [])
            self.assertEqual(reconciled_text, user_xml)

    # ==================== Pre-Flight Validation Tests ====================

    def test_validate_config_with_real_binary(self):
        # Skip if binary has not been compiled yet
        if not self.binary_path.exists():
            self.skipTest("Mercury binary not present in bin/")

        is_ok, msg = update.validate_config(self.binary_path, self.default_conf_path, self.repo_root)
        self.assertTrue(is_ok, f"Validation failed: {msg}")

    def test_validate_config_detects_syntax_errors(self):
        if not self.binary_path.exists():
            self.skipTest("Mercury binary not present in bin/")

        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            bad_conf = tmp_dir / "bad.conf"
            # Unclosed tag syntax error
            bad_conf.write_text("<Mercury><Port>80</Mercury>")

            is_ok, msg = update.validate_config(self.binary_path, bad_conf, self.repo_root)
            self.assertFalse(is_ok)
            self.assertTrue(len(msg) > 0)

    def test_validate_config_rejects_numeric_overflow(self):
        if not self.binary_path.exists():
            self.skipTest("Mercury binary not present in bin/")

        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)

            # Test integer overflow exceeding 32-bit unsigned bounds
            overflow_conf = tmp_dir / "overflow.conf"
            overflow_conf.write_text("<Mercury><MaxRequestBody>4294967296</MaxRequestBody></Mercury>")
            is_ok, msg = update.validate_config(self.binary_path, overflow_conf, self.repo_root)
            self.assertFalse(is_ok)
            self.assertIn("MaxRequestBody", msg)

            # Test 16-bit integer overflow
            backlog_conf = tmp_dir / "backlog.conf"
            backlog_conf.write_text("<Mercury><MaxRequestBacklog>65536</MaxRequestBacklog></Mercury>")
            is_ok, msg = update.validate_config(self.binary_path, backlog_conf, self.repo_root)
            self.assertFalse(is_ok)
            self.assertIn("MaxRequestBacklog", msg)

            # Test trailing non-digit characters
            invalid_str_conf = tmp_dir / "invalid_str.conf"
            invalid_str_conf.write_text("<Mercury><MaxRequestBody>123abc</MaxRequestBody></Mercury>")
            is_ok, msg = update.validate_config(self.binary_path, invalid_str_conf, self.repo_root)
            self.assertFalse(is_ok)
            self.assertIn("MaxRequestBody", msg)

            # Test negative CIDR prefix length wrapping to positive value
            cidr_conf = tmp_dir / "cidr.conf"
            cidr_conf.write_text('<Mercury><Match pattern=".*"><Access mode="allow all"><Deny>127.0.0.1/-18446744073709551615</Deny></Access></Match></Mercury>')
            is_ok, msg = update.validate_config(self.binary_path, cidr_conf, self.repo_root)
            self.assertFalse(is_ok)
            self.assertIn("Deny", msg)

            # Test negative redirect status code wrapping to positive value
            redirect_conf = tmp_dir / "redirect.conf"
            redirect_conf.write_text('<Mercury><Redirect pattern="^/a$" to="/b">-18446744073709551315</Redirect></Mercury>')
            is_ok, msg = update.validate_config(self.binary_path, redirect_conf, self.repo_root)
            self.assertFalse(is_ok)
            self.assertIn("Redirect", msg)

    def test_validate_config_accepts_minimal_and_optional_nodes(self):
        if not self.binary_path.exists():
            self.skipTest("Mercury binary not present in bin/")

        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)

            # Test completely empty root node (all default values)
            empty_conf = tmp_dir / "empty.conf"
            empty_conf.write_text("<Mercury>\n</Mercury>\n")
            is_ok, msg = update.validate_config(self.binary_path, empty_conf, self.repo_root)
            self.assertTrue(is_ok, f"Empty config validation failed: {msg}")

            # Test minimal config with only Port specified
            port_conf = tmp_dir / "port.conf"
            port_conf.write_text("<Mercury>\n    <Port>8080</Port>\n</Mercury>\n")
            is_ok, msg = update.validate_config(self.binary_path, port_conf, self.repo_root)
            self.assertTrue(is_ok, f"Port-only config validation failed: {msg}")

            # Test custom DocumentRoot and KeepAlive toggle
            partial_conf = tmp_dir / "partial.conf"
            partial_conf.write_text("<Mercury>\n    <DocumentRoot>./public/</DocumentRoot>\n    <KeepAlive>off</KeepAlive>\n</Mercury>\n")
            is_ok, msg = update.validate_config(self.binary_path, partial_conf, self.repo_root)
            self.assertTrue(is_ok, f"Partial config validation failed: {msg}")

    # ==================== Full Update & Rollback Tests ====================

    def test_apply_update_and_automatic_rollback(self):
        if not self.binary_path.exists():
            self.skipTest("Mercury binary not present in bin/")

        with tempfile.TemporaryDirectory() as tmp_dir_str:
            root = Path(tmp_dir_str)
            (root / "bin").mkdir()
            (root / "conf").mkdir()
            (root / "conf" / "default").mkdir()
            (root / "logs").mkdir()

            shutil.copytree(self.repo_root / "public", root / "public")
            shutil.copy2(self.binary_path, root / "bin" / self.binary_name)
            shutil.copy2(self.default_conf_path, root / "conf" / "mercury.conf")
            shutil.copy2(self.default_conf_path, root / "conf" / "default" / "mercury.conf")
            shutil.copy2(self.repo_root / "conf" / "default" / "mimes.conf", root / "conf" / "mimes.conf")
            (root / "version.txt").write_text("Mercury v0.35.0\n")
            (root / "version.txt").chmod(0o600)

            orig_conf_bytes = (root / "conf" / "mercury.conf").read_bytes()
            orig_bin_bytes = (root / "bin" / self.binary_name).read_bytes()
            orig_version_text = (root / "version.txt").read_text()
            (root / "conf" / "html").mkdir(parents=True, exist_ok=True)
            (root / "conf" / "html" / "404.html").write_text("Old 404")
            orig_html_text = (root / "conf" / "html" / "404.html").read_text()

            # Construct mock payload
            payload = root / "payload"
            (payload / "bin").mkdir(parents=True)
            (payload / "conf" / "html").mkdir(parents=True)
            shutil.copy2(self.binary_path, payload / "bin" / self.binary_name)
            (payload / "version.txt").write_text("Mercury v0.36.0\n")
            (payload / "version.txt").chmod(0o644)
            (payload / "conf" / "html" / "404.html").write_text("New 404")
            (payload / "conf" / "html" / "500.html").write_text("New 500")

            reconciled_text = (root / "conf" / "mercury.conf").read_text()

            # Force validation failure to trigger rollback
            orig_validate = update.validate_config
            update.validate_config = lambda b, c, r: (False, "Simulated fault for rollback test")

            try:
                with self.assertRaises(RuntimeError):
                    update.apply_update(
                        root,
                        root / "conf" / "mercury.conf",
                        payload,
                        reconciled_text,
                        "v0.36.0",
                        config_modified=True
                    )
            finally:
                update.validate_config = orig_validate

            # Verify files were restored to original state
            self.assertEqual((root / "conf" / "mercury.conf").read_bytes(), orig_conf_bytes)
            self.assertEqual((root / "bin" / self.binary_name).read_bytes(), orig_bin_bytes)
            self.assertEqual((root / "version.txt").read_text(), orig_version_text)
            if sys.platform not in ("win32", "cygwin"):
                self.assertEqual((root / "version.txt").stat().st_mode & 0o777, 0o600)
            self.assertEqual((root / "conf" / "html" / "404.html").read_text(), orig_html_text)
            self.assertFalse((root / "conf" / "html" / "500.html").exists())

            # Verify temporary binary backup was deleted
            binary_backups = list((root / "bin").glob("*.bak.*"))
            self.assertEqual(len(binary_backups), 0)

            # Verify config backup remains available for user
            conf_backups = list((root / "conf").glob("mercury.conf.bak.*"))
            self.assertEqual(len(conf_backups), 1)

    def test_updater_script_is_replaced_and_rolled_back(self):
        for valid in (True, False):
            with self.subTest(valid=valid), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "conf").mkdir()
                config = root / "conf" / "mercury.conf"
                config.write_text("old config")
                script = root / "conf" / "update.py"
                script.write_text("old updater")
                payload = root / "payload"
                (payload / "bin").mkdir(parents=True)
                (payload / "bin" / self.binary_name).write_bytes(b"new binary")
                (payload / "conf").mkdir()
                (payload / "conf" / "update.py").write_text("new updater")

                def validate(*args):
                    self.assertEqual(script.read_text(), "new updater")
                    return valid, "simulated validation failure"

                with patch.object(update, "validate_config", side_effect=validate):
                    if valid:
                        update.apply_update(root, config, payload, "new config", "v1.2.3")
                    else:
                        with self.assertRaisesRegex(RuntimeError, "simulated validation failure"):
                            update.apply_update(root, config, payload, "new config", "v1.2.3")
                self.assertEqual(script.read_text(), "new updater" if valid else "old updater")

    def test_rollback_removes_new_binary_and_preserves_unbacked_asset(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "conf").mkdir()
            conf = root / "conf" / "mercury.conf"
            conf.write_text("old config")
            version = root / "version.txt"
            version.write_text("old version")
            payload = root / "payload"
            (payload / "bin").mkdir(parents=True)
            binary_name = "mercury.exe" if sys.platform in ("win32", "cygwin") else "mercury"
            (payload / "bin" / binary_name).write_text("new binary")
            (payload / "version.txt").write_text("new version")
            original_copy = shutil.copy2

            def fail_backup(src, dst, *args, **kwargs):
                if Path(src) == version and Path(dst).parent.name.startswith("mercury-update-backup-"):
                    raise OSError("simulated backup failure")
                return original_copy(src, dst, *args, **kwargs)

            with patch.object(update.shutil, "copy2", side_effect=fail_backup):
                with self.assertRaisesRegex(OSError, "simulated backup failure"):
                    update.apply_update(root, conf, payload, "new config", "new")
            self.assertEqual(version.read_text(), "old version")
            self.assertEqual(conf.read_text(), "old config")
            self.assertFalse((root / "bin" / binary_name).exists())

    def test_rollback_failure_reports_retained_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "conf").mkdir()
            conf = root / "conf" / "mercury.conf"
            conf.write_text("old config")
            version = root / "version.txt"
            version.write_text("old version")
            payload = root / "payload"
            (payload / "bin").mkdir(parents=True)
            binary_name = "mercury.exe" if sys.platform in ("win32", "cygwin") else "mercury"
            (payload / "bin" / binary_name).write_text("new binary")
            (payload / "version.txt").write_text("new version")
            original_copy = shutil.copy2

            def fail_restore(src, dst, *args, **kwargs):
                if Path(dst) == version and Path(src).parent.name.startswith("mercury-update-backup-"):
                    raise OSError("simulated restore failure")
                return original_copy(src, dst, *args, **kwargs)

            with patch.object(update.shutil, "copy2", side_effect=fail_restore), \
                    patch.object(update, "validate_config", return_value=(False, "simulated validation failure")):
                with self.assertRaisesRegex(RuntimeError, "Rollback incomplete.*simulated restore failure"):
                    update.apply_update(root, conf, payload, "new config", "new")
            backups = list(root.glob("mercury-update-backup-*"))
            self.assertEqual(len(backups), 1)
            self.assertIn(b"old version", [item.read_bytes() for item in backups[0].iterdir()])

if __name__ == "__main__":
    unittest.main()

