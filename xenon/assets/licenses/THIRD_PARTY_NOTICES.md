# Xenon — third-party notices and source index

**Inventory and review record.** The component evidence below originated
with the 0.1.0 build and must be checked against the actual release artifacts.
The original license files remain unmodified. Review current dependencies,
complete applicable notices and source availability before distribution using
https://github.com/oxygen-me/xenon/blob/main/packaging/windows/THIRD_PARTY_REVIEW.md.

## Xenon

The project uses GNU General Public License version 3. Its supplied
LICENSE.md is included as Xenon/GPL-3.0.md. The corresponding Xenon
source, including the build scripts, should be available at the exact tag:
https://github.com/oxygen-me/xenon/tree/v1.1.2

For a later release, update this link to its own exact source tag.
Confirm the tag refers to the exact source used for the binary, including
any local modifications. Make corresponding source available under the
license's terms; maintain source availability for covered components.

## Identified third-party components

| Component | Version / evidence | License or source |
| --- | --- | --- |
| CPython | 3.13.9; native runtime and standard library | Supplied CPython license; https://www.python.org/downloads/release/python-3139/ |
| packaging | 26.4; embedded module | Dual Apache-2.0 or BSD-2-Clause; main LICENSE supplied, its two referenced files still required; https://pypi.org/project/packaging/26.4/ |
| platformdirs | 4.16.0; embedded module | MIT; supplied license |
| truststore | 0.10.5; embedded module | MIT; supplied license |
| typing_extensions | 4.16.0; embedded module | PSF-2.0; supplied license |
| libtorrent | 2.1.3; compiled package extension | BSD-3-Clause; obtain release COPYING/LICENSE and embedded third-party notices; https://github.com/arvidn/libtorrent/releases/tag/v2.1.3 |
| PySide6 / Shiboken6 | 6.12.1; native and Python modules | Open-source terms as applicable; wheel SBOMs included. Sources: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/ |
| Qt | 6.12.1; native Qt modules and plugins | Open-source terms per module, including GPLv3 option for Virtual Keyboard. Sources: https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/ |
| Qt PDF | PySide6_Pdf wheel 6.12.1.140; Qt6Pdf.dll / qpdf.dll | LGPLv3 option and third-party terms. Native source revision in wheel SBOM: qtpdf-3a2e022+HEAD; verify corresponding source from QtWebEngine repository. https://code.qt.io/cgit/qt/qtwebengine.git/ |
| Lucide SVGs (including any Feather-derived icons) | 17 SVGs; exact asset revision not recorded | ISC and applicable MIT attribution. Obtain original license; https://github.com/lucide-icons/lucide |
| PyInstaller + community hooks | 6.22.3 / 2026.11; bootloader and runtime hooks | Supplied license copies, including bootloader exception, provided for reference |
| Microsoft runtime DLLs | VCRUNTIME140, VCRUNTIME140_1, MSVCP140 series | Applicable redistribution terms and source of binaries must be verified; https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files |
| Inno Setup | Installer generator; exact version not recorded in evidence | Review installed compiler license and installer distribution terms; https://jrsoftware.org/inno-setup/ |

Qt module scope observed: Core, GUI, Widgets, Network, OpenGL, QML and
related QML libraries, Quick, SVG, PDF, Virtual Keyboard, image formats,
platform/input/TLS and style plugins, software OpenGL and translations.
The wheel SBOMs are original supplier documents about the wheels, not
a complete SBOM for the subset of files packaged by Xenon. Their listed
commercial license alternatives do not assert that Xenon has purchased a
commercial license. Their CPython compiler/interpreter version entries
describe the wheel build environment, not the bundled CPython 3.13.9.

Native dependency versions reported by the build environment:
OpenSSL 3.0.18, SQLite 3.50.4, Expat 2.7.3 and zlib 1.3.1.
Verify these against the actual DLLs/embedded code and include applicable
notices for them, libffi, bzip2, liblzma and other statically linked code.
The CPython Windows LICENSE supplied here is not a complete inventory of
all separately redistributed library notices.

Qt's actual third-party notice sources:
- https://doc.qt.io/qt-6/licenses-used-in-qt.html
- https://doc.qt.io/qtforpython-6/licenses.html
- https://doc.qt.io/qt-6/qtpdf-licensing.html
- https://doc.qt.io/qt-6/sbom.html

The installed Qt WebEngine wheel had no matching native binary and its
Python modules were absent from the application archive. This does not
remove Qt PDF's PDFium/Chromium-derived code obligations.

Managed FFmpeg, FFprobe and yt-dlp are separately obtained by the
application, not shipped in this manifest. Their respective versions and
licenses belong to those downloads; preserve accompanying notices and
provide links to the actual selected builds and their source information.

This index is informational, not a claim of legal clearance.

## Release authentication dependencies

The updater uses cryptography (Apache-2.0 or BSD-3-Clause), cffi
(MIT), and pycparser (BSD-3-Clause). Original license files from the
installed wheels are collected under this directory when building a bundle.
Review the actual Windows wheels, including their statically linked libraries
and dependency notices, before distribution. Upstream sources:

- https://github.com/pyca/cryptography
- https://github.com/python-cffi/cffi
- https://github.com/eliben/pycparser
