# Third-party distribution review

The application uses GNU GPL v3 as stated by the maintainer. This review guide
is not a substitute for the license texts or corresponding source. Preserve the
repository's actual LICENSE file and its terms (including whether any later
versions are permitted).

## Inventory the actual build

In the Windows release virtual environment, from the repository root:

```powershell
python -m pip freeze
$version = '1.2.0' # Use the actual candidate version.
Get-Content dist/windows/$version/bundle-manifest.json
Get-ChildItem dist/windows/$version/bundle/xenon -Recurse -File |
    Where-Object { $_.Name -match 'license|licence|notice|copying|copyright' } |
    Select-Object FullName
```

Use the same custom output directory if applicable. The environment list
includes build/test-only packages which may not be distributed. The bundle
manifest also does not enumerate every Python module embedded inside archives.
Review the PyInstaller analysis and the bundled files together. Record exact
versions and upstream source locations. Obtain the applicable notice/license
files from the exact wheels, runtimes and upstream versions, including their
embedded third-party components. Do not assume a license is present because
a package has license metadata.

## Components to review

| Component | Review against actual release |
| --- | --- |
| CPython and included runtime libraries | Python distribution LICENSE and bundled third-party licenses; version from bundle-manifest.json |
| Qt / PySide6 / Shiboken6 | Qt module licenses, Qt and Qt for Python third-party notices, exact corresponding source and applicable GPL/LGPL distribution requirements |
| Qt Multimedia backend | Inspect the actual bundled multimedia plugins and native codec libraries (including shared FFmpeg libraries if collected), exact versions, applicable license notices and corresponding source. These may differ from separately managed FFmpeg/FFprobe executables. |
| libtorrent | BSD license text, copyright notices, included native dependencies |
| platformdirs, packaging, truststore and any packaged Python dependencies | Installed distribution licenses and notices, including transitive dependencies that are actually bundled |
| PyInstaller | Bootloader/license notice and applicable terms, exact installed version |
| Inno Setup | Compiler and generated installer redistribution terms for the version used |
| Lucide icons and any other artwork | Actual asset license files and required copyright attributions |
| Native libraries and other collected DLLs | Exact upstream license and redistribution terms |
| Managed FFmpeg, FFprobe and yt-dlp | Separate downloads rather than bundled executables; review the particular builds/providers and ensure their notices and source information are available as applicable |

Official starting points:

- Python: https://docs.python.org/3/license.html
- Qt for Python: https://doc.qt.io/qtforpython-6/licenses.html
- Qt third-party components: https://doc.qt.io/qt-6/licenses-used-in-qt.html
- libtorrent: https://www.libtorrent.org/
- PyInstaller: https://pyinstaller.org/en/stable/license.html
- Inno Setup: https://jrsoftware.org/isinfo.php
- Lucide: https://lucide.dev/license
- FFmpeg: https://ffmpeg.org/legal.html
- yt-dlp: https://github.com/yt-dlp/yt-dlp
- GNU GPL v3: https://www.gnu.org/licenses/gpl-3.0.html (especially section 6)

## Before publishing

Prepare the actual third-party notices and license copies, not just this
checklist. Distribute them with the release and ensure recipients can obtain
the corresponding source required for the binaries you distribute, including
required build scripts. For Xenon itself, link to the exact release tag
rather than just the moving default branch. For covered dependencies, review
the exact source/version and the applicable license's source-availability
requirements. Verify all referenced material is accessible; retain a copy
where necessary. If including notices in the installed application, add them
to the packaged assets before building, then build and validate a fresh bundle
and installer. Upload the reviewed notice/source materials alongside the
installer as appropriate. Do not label this review guide as a completed
third-party notice or compliance sign-off.
