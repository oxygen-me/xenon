"""Release-build checks without running PyInstaller or Inno Setup."""
import importlib.util
import json
import os
import struct
import subprocess
import runpy
from types import SimpleNamespace
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests._paths import REPOSITORY_ROOT

SCRIPT = REPOSITORY_ROOT / "packaging" / "windows" / "build_windows.py"
SPEC = importlib.util.spec_from_file_location("xenon_windows_build", SCRIPT)
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


def make_bundle(path):
    files = [
        "xenon.exe",
        "xenon-cli.exe",
        "_internal/xenon/assets/icons/lucide/example.svg",
        "_internal/xenon/assets/splash.png",
        "_internal/PySide6/plugins/platforms/qwindows.dll",
        "_internal/PySide6/Qt6Core.dll",
        "_internal/PySide6/Qt6Widgets.dll",
        "_internal/PySide6/Qt6Svg.dll",
        "_internal/libtorrent.cp313-win_amd64.pyd",
    ]
    for name in files:
        file = path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"synthetic test data")
    return path


def make_metadata(root, version, app_id=build.APP_ID):
    directory = root / "xenon"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "metadata.py").write_text(
        f"APPLICATION_NAME = {build.DISPLAY_NAME!r}\n"
        f"EXECUTABLE_NAME = {build.EXECUTABLE_NAME!r}\n"
        f"CLI_EXECUTABLE_NAME = {build.CLI_EXECUTABLE_NAME!r}\n"
        f"RELEASE_ASSET_PREFIX = {build.RELEASE_ASSET_PREFIX!r}\n"
        f"APPLICATION_ID = {app_id!r}\n"
        f"VERSION = {version!r}\n",
        encoding="utf-8",
    )


class TestWindowsBuild(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "output"
        for name in ("update_signer_pin", "update_release_key"):
            patcher = patch.object(build, name, return_value="")
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_release_version(self):
        make_metadata(self.root, "0.1.0")
        self.assertEqual(build.release_info(self.root), ("0.1.0", "0.1.0.0"))

    def test_prerelease_version(self):
        make_metadata(self.root, "1.2.3rc1")
        self.assertEqual(build.release_info(self.root), ("1.2.3rc1", "1.2.3.0"))

    def test_invalid_version(self):
        make_metadata(self.root, "not-a-version")
        with self.assertRaises(build.BuildError):
            build.release_info(self.root)

    def test_invalid_windows_version(self):
        make_metadata(self.root, "65536.0")
        with self.assertRaises(build.BuildError):
            build.release_info(self.root)

    def test_wrong_identity(self):
        make_metadata(self.root, "0.1.0", "other-app")
        with self.assertRaises(build.BuildError):
            build.release_info(self.root)

    def test_deployment_identity_cannot_follow_display_name(self):
        make_metadata(self.root, "0.1.0")
        metadata = self.root / "xenon" / "metadata.py"
        original = metadata.read_text()
        for field in ("EXECUTABLE_NAME", "CLI_EXECUTABLE_NAME", "RELEASE_ASSET_PREFIX"):
            with self.subTest(field=field), self.assertRaises(build.BuildError):
                metadata.write_text(original + f"\n{field} = 'Xenon'\n")
                build.release_info(self.root)

    def test_release_asset_prefix_independent_of_executable(self):
        make_metadata(self.root, "1.1.2")
        self.assertEqual(build.release_info(self.root), ("1.1.2", "1.1.2.0"))
        self.assertEqual(build.RELEASE_ASSET_PREFIX, "xenon")
        self.assertEqual(build.EXECUTABLE_NAME, "xenon")
        metadata = self.root / "xenon" / "metadata.py"
        metadata.write_text(metadata.read_text() + "\nRELEASE_ASSET_PREFIX = 'xenon-122'\n")
        with self.assertRaises(build.BuildError):
            build.release_info(self.root)

    def test_verify_complete_bundle(self):
        bundle = make_bundle(self.root / "bundle")
        build.verify_bundle(bundle)

    def test_missing_cli_executable_refuses_bundle(self):
        bundle = make_bundle(self.root / "bundle")
        (bundle / "xenon-cli.exe").unlink()
        with self.assertRaisesRegex(build.BuildError, "CLI executable"):
            build.verify_bundle(bundle)

    def test_spec_builds_both_entry_points_into_one_shared_collection(self):
        # Execute the spec with recorded build targets, without building
        # native PyInstaller binaries or depending on installed wheel files.
        license_file = self.root / "LICENSE"
        license_file.write_text("synthetic license", encoding="utf-8")
        def distribution(name):
            return SimpleNamespace(
                files=[] if name == "libtorrent" else [Path(name + ".dist-info/licenses/LICENSE")],
                locate_file=lambda record: license_file,
            )
        def analyzed(*args, **kwargs):
            return SimpleNamespace(pure=object(), scripts=object(), binaries=object(), datas=object())
        analysis = Mock(side_effect=analyzed)
        pyz = Mock(side_effect=lambda *args: object())
        exe = Mock(side_effect=lambda *args, **kwargs: object())
        collect = Mock()
        with patch("importlib.metadata.distribution", side_effect=distribution):
            result = runpy.run_path(str(build.WINDOWS / "xenon.spec"), init_globals={
                "SPECPATH": str(build.WINDOWS), "Analysis": analysis, "PYZ": pyz,
                "EXE": exe, "COLLECT": collect,
            })
        self.assertEqual(analysis.call_count, 2)
        self.assertEqual(analysis.call_args_list[0].args[0], [str(build.ROOT / "xenon" / "__main__.py")])
        self.assertEqual(analysis.call_args_list[1].args[0], [str(build.ROOT / "xenon" / "cli" / "__main__.py")])
        self.assertIn("truststore._windows", analysis.call_args_list[1].kwargs["hiddenimports"])
        self.assertEqual(pyz.call_count, 2)
        self.assertEqual(exe.call_count, 2)
        for call, name, console in zip(exe.call_args_list, ("xenon", "xenon-cli"), (False, True)):
            self.assertEqual(call.kwargs["name"], name)
            self.assertIs(call.kwargs["console"], console)
            self.assertTrue(call.kwargs["exclude_binaries"])
            self.assertFalse(call.kwargs["bootloader_ignore_signals"])
            self.assertEqual(call.kwargs["contents_directory"], "_internal")
        collect.assert_called_once()
        self.assertEqual(collect.call_args.args, (
            result["exe"], result["cli_exe"], result["a"].binaries, result["a"].datas,
            result["cli"].binaries, result["cli"].datas,
        ))
        self.assertEqual(collect.call_args.kwargs["name"], "xenon")

    def test_splash_artwork_is_included_in_spec_and_required_in_bundle(self):
        spec = (build.WINDOWS / "xenon.spec").read_text(encoding="utf-8")
        self.assertIn('(str(SPLASH), "xenon/assets")', spec)
        bundle = make_bundle(self.root / "bundle")
        (bundle / "_internal/xenon/assets/splash.png").unlink()
        with self.assertRaisesRegex(build.BuildError, "startup artwork"):
            build.verify_bundle(bundle)

    def test_legacy_only_executable_is_refused(self):
        bundle = make_bundle(self.root / "bundle")
        (bundle / "xenon.exe").rename(bundle / "xenon-122.exe")
        with self.assertRaisesRegex(build.BuildError, "canonical Xenon executable"):
            build.verify_bundle(bundle)

    def test_duplicate_legacy_executable_is_refused(self):
        bundle = make_bundle(self.root / "bundle")
        (bundle / "XENON-122.EXE").write_bytes(b"obsolete")
        with self.assertRaisesRegex(build.BuildError, "Legacy executable present"):
            build.verify_bundle(bundle)

    def test_spec_uses_metadata_for_executable_and_collection_names(self):
        spec = (build.WINDOWS / "xenon.spec").read_text(encoding="utf-8")
        self.assertIn('["EXECUTABLE_NAME"]', spec)
        self.assertEqual(spec.count("name=executable_name,"), 2)
        self.assertNotIn('name="xenon-122"', spec)

    def test_libtorrent_compiled_package_init(self):
        bundle = make_bundle(self.root / "bundle")
        native = bundle / "_internal/libtorrent.cp313-win_amd64.pyd"
        package = bundle / "_internal/libtorrent"
        package.mkdir()
        native.rename(package / "__init__.cp313-win_amd64.pyd")
        build.verify_bundle(bundle)

    def test_unrelated_native_extension_does_not_count(self):
        bundle = make_bundle(self.root / "bundle")
        native = bundle / "_internal/libtorrent.cp313-win_amd64.pyd"
        native.rename(native.with_name("not-libtorrent.pyd"))
        with self.assertRaisesRegex(build.BuildError, "libtorrent"):
            build.verify_bundle(bundle)

    def test_missing_assets(self):
        bundle = make_bundle(self.root / "bundle")
        (bundle / "_internal/xenon/assets/icons/lucide/example.svg").unlink()
        with self.assertRaisesRegex(build.BuildError, "SVG icons"):
            build.verify_bundle(bundle)

    def test_missing_qt_plugin(self):
        bundle = make_bundle(self.root / "bundle")
        (bundle / "_internal/PySide6/plugins/platforms/qwindows.dll").unlink()
        with self.assertRaisesRegex(build.BuildError, "qwindows.dll"):
            build.verify_bundle(bundle)

    def test_missing_libtorrent(self):
        bundle = make_bundle(self.root / "bundle")
        (bundle / "_internal/libtorrent.cp313-win_amd64.pyd").unlink()
        with self.assertRaisesRegex(build.BuildError, "libtorrent"):
            build.verify_bundle(bundle)

    def create_manifest(self):
        bundle = make_bundle(self.output / "bundle" / build.EXECUTABLE_NAME)
        manifest = {
            "version": "0.1.0",
            "app_id": build.APP_ID,
            "display_name": build.DISPLAY_NAME,
            "executable_name": build.EXECUTABLE_NAME,
            "cli_executable_name": build.CLI_EXECUTABLE_NAME,
            "architecture": "win-x64",
            "sha256": build.bundle_hashes(bundle),
        }
        (self.output / "bundle-manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        return bundle

    def test_verified_bundle(self):
        bundle = self.create_manifest()
        self.assertEqual(build.verified_bundle(self.output, "0.1.0"), bundle)

    def test_legacy_bundle_without_current_brand_requires_rebuild(self):
        self.create_manifest()
        path = self.output / "bundle-manifest.json"
        record = json.loads(path.read_text())
        for old in (None, "xenon-122"):
            with self.subTest(old=old), self.assertRaisesRegex(build.BuildError, "display name"):
                if old is None:
                    record.pop("display_name", None)
                else:
                    record["display_name"] = old
                path.write_text(json.dumps(record))
                build.verified_bundle(self.output, "0.1.0")

    def test_legacy_bundle_manifest_requires_rebuild(self):
        self.create_manifest()
        path = self.output / "bundle-manifest.json"
        record = json.loads(path.read_text())
        for old in (None, "xenon-122"):
            with self.subTest(old=old), self.assertRaisesRegex(build.BuildError, "executable identity"):
                if old is None:
                    record.pop("executable_name", None)
                else:
                    record["executable_name"] = old
                path.write_text(json.dumps(record))
                build.verified_bundle(self.output, "0.1.0")

    def test_bundle_manifest_requires_console_identity(self):
        self.create_manifest()
        path = self.output / "bundle-manifest.json"
        record = json.loads(path.read_text())
        record.pop("cli_executable_name")
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(build.BuildError, "CLI executable identity"):
            build.verified_bundle(self.output, "0.1.0")

    def test_modified_cli_bundle(self):
        bundle = self.create_manifest()
        (bundle / "xenon-cli.exe").write_bytes(b"changed")
        with self.assertRaisesRegex(build.BuildError, "files changed"):
            build.verified_bundle(self.output, "0.1.0")

    def test_version_mismatch(self):
        self.create_manifest()
        with self.assertRaisesRegex(build.BuildError, "identity/version"):
            build.verified_bundle(self.output, "0.2.0")

    def test_modified_bundle(self):
        bundle = self.create_manifest()
        (bundle / "xenon.exe").write_bytes(b"changed")
        with self.assertRaisesRegex(build.BuildError, "files changed"):
            build.verified_bundle(self.output, "0.1.0")

    def test_unexpected_bundle_file(self):
        bundle = self.create_manifest()
        (bundle / "extra.txt").write_text("unexpected")
        with self.assertRaisesRegex(build.BuildError, "files changed"):
            build.verified_bundle(self.output, "0.1.0")

    def test_existing_bundle_not_overwritten(self):
        self.create_manifest()
        with patch.object(build.subprocess, "run") as run:
            with self.assertRaisesRegex(build.BuildError, "already exists"):
                build.build_bundle(self.output, "0.1.0")
            run.assert_not_called()

    def test_bundle_stage_writes_manifest(self):
        def fake_run(command, **kwargs):
            self.assertIn("PyInstaller", command)
            self.assertEqual(kwargs["cwd"], build.ROOT)
            self.assertTrue(kwargs["check"])
            make_bundle(self.output / "bundle" / build.EXECUTABLE_NAME)

        with patch.object(build, "distribution_version", return_value="6.22.3"):
            with patch.object(build.subprocess, "run", side_effect=fake_run), \
                    patch.object(build, "smoke_test_cli") as smoke:
                build.build_bundle(self.output, "0.1.0")
                smoke.assert_called_once_with(self.output / "bundle" / "xenon", "0.1.0")
        self.assertEqual(
            build.verified_bundle(self.output, "0.1.0"),
            self.output / "bundle" / build.EXECUTABLE_NAME,
        )

    def test_finalize_existing_completed_bundle(self):
        bundle = make_bundle(self.output / "bundle" / build.EXECUTABLE_NAME)
        native = bundle / "_internal/libtorrent.cp313-win_amd64.pyd"
        package = bundle / "_internal/libtorrent"
        package.mkdir()
        native.rename(package / "__init__.cp313-win_amd64.pyd")
        with patch.object(build, "distribution_version", return_value="6.22.3"):
            with patch.object(build.subprocess, "run") as run, patch.object(build, "smoke_test_cli") as smoke:
                build.finalize_bundle(self.output, "0.1.0")
                run.assert_not_called()
                smoke.assert_called_once_with(bundle, "0.1.0")
        self.assertEqual(build.verified_bundle(self.output, "0.1.0"), bundle)

    def test_console_smoke_tests_output_and_exit_codes(self):
        bundle = make_bundle(self.root / "bundle")
        results = [
            subprocess.CompletedProcess([], 0, stdout="Xenon 2.0.0\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="usage: xenon-cli inspect convert download inspect-url download-media", stderr=""),
            subprocess.CompletedProcess([], 2, stdout="", stderr="xenon-cli: error: invalid choice"),
            subprocess.CompletedProcess([], 2, stdout="", stderr="Error: Expected a file"),
            subprocess.CompletedProcess([], 2, stdout="", stderr="Error: A valid HTTP or HTTPS file URL is required."),
        ]
        with patch.object(build.subprocess, "run", side_effect=results) as run:
            build.smoke_test_cli(bundle, "2.0.0")
        self.assertEqual(run.call_count, 5)
        for call, arguments in zip(run.call_args_list, (
            ["--version"], ["--help"], ["__invalid_command__"], ["inspect", ".", "--json"],
            ["download-media", "not-a-url", "-o", "smoke.mp4", "--json"],
        )):
            self.assertEqual(call.args[0], [str(bundle / "xenon-cli.exe"), *arguments])
            self.assertEqual(call.kwargs["cwd"], bundle)
            self.assertTrue(call.kwargs["capture_output"])
            self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(call.kwargs["timeout"], 60)

    def test_console_smoke_test_fails_on_wrong_version_or_silent_windowed_exe(self):
        bundle = make_bundle(self.root / "bundle")
        for stdout in ("Xenon 1.0.0", ""):
            with self.subTest(stdout=stdout), patch.object(build.subprocess, "run", return_value=
                    subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")):
                with self.assertRaisesRegex(build.BuildError, "Unexpected output"):
                    build.smoke_test_cli(bundle, "2.0.0")

    def test_console_smoke_test_fails_on_timeout(self):
        bundle = make_bundle(self.root / "bundle")
        with patch.object(build.subprocess, "run", side_effect=subprocess.TimeoutExpired("xenon-cli", 60)):
            with self.assertRaisesRegex(build.BuildError, "did not exit"):
                build.smoke_test_cli(bundle, "2.0.0")

    def test_failed_console_smoke_never_creates_manifest(self):
        make_bundle(self.output / "bundle" / "xenon")
        with patch.object(build, "smoke_test_cli", side_effect=build.BuildError("Broken console")):
            with self.assertRaisesRegex(build.BuildError, "Broken console"):
                build.finalize_bundle(self.output, "2.0.0")
        self.assertFalse((self.output / "bundle-manifest.json").exists())

    def test_finalize_refuses_existing_manifest(self):
        self.create_manifest()
        original = (self.output / "bundle-manifest.json").read_bytes()
        with self.assertRaisesRegex(build.BuildError, "already exists"):
            build.finalize_bundle(self.output, "0.1.0")
        self.assertEqual((self.output / "bundle-manifest.json").read_bytes(), original)

    def test_finalize_rejects_incomplete_bundle(self):
        bundle = make_bundle(self.output / "bundle" / build.EXECUTABLE_NAME)
        (bundle / "_internal/libtorrent.cp313-win_amd64.pyd").unlink()
        with self.assertRaisesRegex(build.BuildError, "libtorrent"):
            build.finalize_bundle(self.output, "0.1.0")
        self.assertFalse((self.output / "bundle-manifest.json").exists())

    def test_explicit_compiler(self):
        compiler = self.root / "ISCC.exe"
        compiler.touch()
        self.assertEqual(build.find_iscc(compiler), compiler)
        with self.assertRaises(build.BuildError):
            build.find_iscc(self.root / "missing.exe")

    def test_compiler_discovery(self):
        compiler = self.root / "Inno Setup 7" / "ISCC.exe"
        compiler.parent.mkdir()
        compiler.touch()
        with patch.dict(os.environ, {"ProgramFiles": str(self.root)}, clear=True):
            self.assertEqual(build.find_iscc(), compiler)

    def test_installer_artwork(self):
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        artwork = build.WINDOWS / "artwork"
        for directive, name in (
            ("WizardImageFile", "wizard-banner.png"),
            ("WizardSmallImageFile", "wizard-mark.png"),
        ):
            with self.subTest(name=name):
                self.assertIn(f"{directive}=artwork\\{name}", setup)
                self.assertIn(f"{directive}DynamicDark=artwork\\{name}", setup)
                data = (artwork / name).read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(data[12:16], b"IHDR")
                width, height = struct.unpack(">II", data[16:24])
                if name == "wizard-banner.png":
                    self.assertGreaterEqual(width, 202)
                    self.assertAlmostEqual(width / height, 164 / 314, delta=0.003)
                else:
                    self.assertGreaterEqual(width, 58)
                    self.assertEqual(width, height)

    def test_installer_includes_console_without_extra_registration(self):
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        self.assertIn(r'Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs', setup)
        for section in ("Icons", "Run", "Registry"):
            entries = setup.split(f"[{section}]", 1)[1].split("\n[", 1)[0]
            self.assertNotIn("xenon-cli", entries)
            self.assertNotIn("Environment", entries)

    def test_installer_flow_contract(self):
        # Static release guard; the Pascal script and the wizard need native tests.
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        self.assertIn("OutputBaseFilename={#ReleaseAssetPrefix}-{#AppVersion}-win-x64-setup", setup)
        self.assertIn("DisableDirPage=no", setup)
        self.assertIn("DisableReadyPage=no", setup)
        self.assertIn("UsePreviousAppDir=yes", setup)
        self.assertIn("PrivilegesRequired=admin", setup)
        self.assertIn("AppId=me.oxygen.xenon-122", setup)
        start_task = next(line for line in setup.splitlines()
                          if line.startswith('Name: "startmenuicon";'))
        desktop_task = next(line for line in setup.splitlines()
                            if line.startswith('Name: "desktopicon";'))
        self.assertNotIn("unchecked", start_task)
        self.assertIn("unchecked", desktop_task)
        self.assertIn('Tasks: startmenuicon', setup)
        self.assertIn('Tasks: desktopicon', setup)
        self.assertIn('me.oxygen.xenon-122_is1', setup)
        self.assertIn('RegQueryStringValue(HKLM64', setup)
        self.assertIn("FileExists(AddBackslash(PreviousInstallDir) + LegacyExecutableName)", setup)
        self.assertIn("FileExists(AddBackslash(PreviousInstallDir) + CurrentExecutableName)", setup)
        self.assertIn('WizardForm.DirEdit.Text := TargetInstallDir', setup)
        self.assertIn("PreserveShortcut('startmenuicon', CurrentStartLink, LegacyStartLink)", setup)
        self.assertIn("PreserveShortcut('desktopicon', CurrentDesktopLink, LegacyDesktopLink)", setup)
        skip = setup.split("function ShouldSkipPage(", 1)[1].split("end;", 1)[0]
        for page in ("wpWelcome", "wpSelectDir", "wpSelectTasks"):
            self.assertIn(page, skip)
        for page in ("wpReady", "wpPreparing", "wpInstalling", "wpFinished"):
            self.assertNotIn(page, skip)
        self.assertIn("Result := ExistingInstallation and", skip)

    def test_new_installer_paths_and_stable_association_identity(self):
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        self.assertIn(r"DefaultDirName={autopf}\Xenon", setup)
        self.assertIn("DefaultGroupName=Xenon", setup)
        self.assertIn(r"UninstallDisplayIcon={app}\{#AppExecutableName}.exe", setup)
        self.assertNotIn(r"{app}\xenon-122.exe", setup)
        self.assertIn(r'Name: "{autoprograms}\Xenon"', setup)
        self.assertIn(r'Name: "{autodesktop}\Xenon"', setup)
        for handler in ("me.oxygen.Xenon122.Torrent", "me.oxygen.Xenon122.Magnet"):
            self.assertIn(handler, setup)
            for key in ("DefaultIcon", r"shell\open\command"):
                line = next(line for line in setup.splitlines() if handler + "\\" + key in line)
                self.assertIn(r"{app}\{#AppExecutableName}.exe", line)
        self.assertIn(r"Software\oxygen-me\xenon-122\Capabilities", setup)
        self.assertIn('AppId=me.oxygen.xenon-122', setup)

    def test_installer_migration_detects_layout_and_preserves_custom_location(self):
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        initialize = setup.split("function InitializeSetup: Boolean;", 1)[1].split(
            "function ShortcutState", 1)[0]
        self.assertIn("RegKeyExists(HKLM64, UninstallKey)", initialize)
        self.assertIn("LegacyPresent and not CurrentPresent", initialize)
        self.assertIn("TargetInstallDir := PreviousInstallDir", initialize)
        self.assertIn("if SamePath(PreviousInstallDir, LegacyDefaultDir) then", initialize)
        self.assertIn("TargetInstallDir := CanonicalDefaultDir", initialize)
        self.assertIn("not IsEmptyTarget(TargetInstallDir)", initialize)
        self.assertIn("not SafeTree(PreviousInstallDir)", initialize)
        self.assertIn("incomplete or unsafe", initialize)
        self.assertIn("missing or ambiguous", initialize)
        self.assertNotIn("AppVersion", initialize)
        self.assertNotIn("DisplayVersion", initialize)
        self.assertIn("ReparseAttribute = $400", setup)
        self.assertIn("Attributes and ReparseAttribute", setup)

    def test_installer_keeps_original_uninstall_ownership_and_retry_record(self):
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        self.assertIn("UninstallFilesDir={code:GetUninstallFilesDir}", setup)
        self.assertIn("UninstallLogMode=append", setup)
        self.assertIn("Result := UninstallOwnerDir", setup)
        self.assertIn("UninstallOwnerDir := ExtractFileDir(PreviousUninstaller)", setup)
        self.assertIn("ValueName: \"PendingLegacyUninstaller\"", setup)
        self.assertIn("SamePath(PendingUninstaller, PreviousUninstaller)", setup)
        self.assertIn("SamePath(RegisteredUninstaller, PreviousUninstaller)", setup)
        self.assertNotIn("[InstallDelete]", setup)
        self.assertNotIn("DelTree(", setup)
        self.assertNotIn("Exec(PreviousUninstaller", setup)

    def test_installer_retires_legacy_only_after_verified_commit(self):
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        prepare = setup.split("function PrepareToInstall(", 1)[1].split(
            "function ShouldSkipPage", 1)[0]
        self.assertIn("TFileStream.Create(LegacyExePath, ExclusiveReadWrite)", prepare)
        self.assertIn("including other Windows sessions", prepare)
        self.assertNotIn("DeleteFile(", prepare)
        self.assertIn("GetSHA256OfFile(Path)", setup)
        self.assertIn("VerifyInstalledBundle", setup)
        cleanup = setup.split("procedure CurStepChanged(", 1)[1].split(
            "function CanLaunchInstalledApp", 1)[0]
        self.assertLess(cleanup.index("ssPostInstall"), cleanup.index("VerifyCommittedInstallation"))
        self.assertLess(cleanup.index("VerifyCommittedInstallation"), cleanup.index("DeleteFile(LegacyExePath)"))
        self.assertLess(cleanup.index("DeleteFile(LegacyExePath)"), cleanup.index("RegDeleteValue"))
        self.assertIn("MigrationIncomplete := True", cleanup)
        self.assertIn("Check: CanLaunchInstalledApp", setup)
        self.assertIn("procedure DeinitializeSetup", setup)
        self.assertIn("ReleaseLegacyLock", setup.split("procedure DeinitializeSetup", 1)[1])

    def test_installer_preserves_only_matching_shortcuts(self):
        setup = (build.WINDOWS / "xenon.iss").read_text(encoding="utf-8")
        self.assertIn("Link.TargetPath", setup)
        self.assertIn("Link.Arguments", setup)
        self.assertIn("ShortcutMatches(ExpandConstant(OldLink), LegacyExePath)", setup)
        self.assertIn("ShortcutAvailable(ExpandConstant(CurrentStartLink))", setup)
        self.assertIn("ShortcutAvailable(ExpandConstant(CurrentDesktopLink))", setup)
        self.assertIn("if State = 1 then", setup)
        self.assertNotIn("Link.Save", setup)

    def test_installer_stage_uses_verified_bundle(self):
        bundle = self.create_manifest()
        compiler = self.root / "ISCC.exe"
        compiler.touch()
        installer = self.output / "installer" / "xenon-0.1.0-win-x64-setup.exe"

        def fake_run(command, **kwargs):
            self.assertEqual(command[0], str(compiler))
            self.assertIn("--define=AppDisplayName=Xenon", command)
            self.assertIn("--define=AppExecutableName=xenon", command)
            self.assertIn("--define=AppVersion=0.1.0", command)
            self.assertIn("--define=ReleaseAssetPrefix=xenon", command)
            self.assertIn("--define=FileVersion=0.1.0.0", command)
            self.assertIn("--define=BundleDir=" + str(bundle), command)
            self.assertTrue(kwargs["check"])
            prefix = "--define=BundleVerificationFile="
            inventory = Path(next(arg[len(prefix):] for arg in command if arg.startswith(prefix)))
            expected = build.bundle_hashes(bundle)
            actual = {}
            for line in inventory.read_text(encoding="utf-8").splitlines():
                digest, name = line.split("|", 1)
                actual[name] = digest
            self.assertEqual(actual, expected)
            self.assertIn("xenon-cli.exe", actual)
            self.assertEqual(list(actual), sorted(expected))
            self.inventory_path = inventory
            installer.touch()

        with patch.object(build.subprocess, "run", side_effect=fake_run):
            build.build_installer(self.output, "0.1.0", "0.1.0.0", compiler)
        self.assertTrue(installer.is_file())
        self.assertFalse(self.inventory_path.exists())

    def test_installer_rejects_changed_bundle(self):
        bundle = self.create_manifest()
        (bundle / "extra.txt").write_text("changed")
        with patch.object(build.subprocess, "run") as run:
            with self.assertRaisesRegex(build.BuildError, "files changed"):
                build.build_installer(self.output, "0.1.0", "0.1.0.0")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
