"""Build a native macOS Likhari.app bundle for launching without a terminal.

Usage:
    uv run python scripts/build_macos_app.py              # builds dist/Likhari.app
    uv run python scripts/build_macos_app.py --install    # also copies to /Applications/Likhari.app
"""

from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = PROJECT_ROOT / "dist"
APP_NAME = "Likhari.app"
BUNDLE_ID = "com.likhari.dictation"


_LAUNCHER_C = r"""
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <mach-o/dyld.h>
#include <libgen.h>

int main(int argc, char **argv) {
    char exe_path[4096];
    uint32_t size = sizeof(exe_path);
    if (_NSGetExecutablePath(exe_path, &size) != 0) {
        fprintf(stderr, "Failed to resolve executable path\n");
        return 1;
    }

    char real_exe[4096];
    if (realpath(exe_path, real_exe) == NULL) {
        strncpy(real_exe, exe_path, sizeof(real_exe) - 1);
        real_exe[sizeof(real_exe) - 1] = '\0';
    }

    /* .../Likhari.app/Contents/MacOS/Likhari -> .../Likhari.app */
    char *macos_dir = dirname(real_exe);
    char *contents_dir = dirname(macos_dir);
    char *app_dir = dirname(contents_dir);
    setenv("LIKHARI_APP_BUNDLE", app_dir, 1);

    const char *project_root = "%s";
    const char *python_bin = "%s";

    if (chdir(project_root) != 0) {
        perror("chdir");
        return 1;
    }

    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    PyStatus status = PyConfig_SetBytesString(&config, &config.program_name, python_bin);
    if (PyStatus_Exception(status)) {
        PyConfig_Clear(&config);
        return 1;
    }

    /* Build argv: [python_bin, "-m", "likhari.main", argv[1:]...] */
    int new_argc = 3 + (argc > 1 ? argc - 1 : 0);
    char **new_argv = (char **)calloc((size_t)(new_argc + 1), sizeof(char *));
    if (!new_argv) {
        PyConfig_Clear(&config);
        return 1;
    }
    new_argv[0] = (char *)python_bin;
    new_argv[1] = (char *)"-m";
    new_argv[2] = (char *)"likhari.main";
    for (int i = 1; i < argc; i++) {
        new_argv[2 + i] = argv[i];
    }
    new_argv[new_argc] = NULL;

    status = PyConfig_SetBytesArgv(&config, new_argc, new_argv);
    if (PyStatus_Exception(status)) {
        PyConfig_Clear(&config);
        free(new_argv);
        return 1;
    }

    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        free(new_argv);
        return 1;
    }

    int rc = Py_RunMain();
    free(new_argv);
    return rc;
}
"""


def _render_icon_png(size: int) -> Image.Image:
    """Render a clean rounded-square microphone icon at the requested size."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(1, int(size * 0.06))
    radius = int(size * 0.22)
    # Dark slate rounded background
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(24, 24, 27, 255),
        outline=(63, 63, 70, 255),
        width=max(1, size // 64),
    )

    cx = size // 2
    # Microphone capsule
    cap_w = int(size * 0.24)
    cap_h = int(size * 0.38)
    cap_top = int(size * 0.20)
    cap_r = cap_w // 2
    draw.rounded_rectangle(
        [cx - cap_w // 2, cap_top, cx + cap_w // 2, cap_top + cap_h],
        radius=cap_r,
        fill=(244, 244, 245, 255),
    )

    # U-shaped cradle arc
    stroke = max(2, int(size * 0.055))
    arc_w = int(size * 0.42)
    arc_top = int(size * 0.30)
    arc_bot = int(size * 0.66)
    draw.arc(
        [cx - arc_w // 2, arc_top, cx + arc_w // 2, arc_bot],
        start=0,
        end=180,
        fill=(59, 130, 246, 255),
        width=stroke,
    )

    # Stand stem + base
    stem_top = arc_bot - stroke // 2
    stem_bot = int(size * 0.78)
    draw.line([(cx, stem_top), (cx, stem_bot)], fill=(59, 130, 246, 255), width=stroke)
    base_w = int(size * 0.26)
    draw.line(
        [(cx - base_w // 2, stem_bot), (cx + base_w // 2, stem_bot)],
        fill=(59, 130, 246, 255),
        width=stroke,
    )

    return img


def _build_icns(icns_path: Path) -> None:
    """Create a multi-resolution .icns file using iconutil."""
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Likhari.iconset"
        iconset.mkdir()
        specs = [
            ("icon_16x16.png", 16),
            ("icon_16x16@2x.png", 32),
            ("icon_32x32.png", 32),
            ("icon_32x32@2x.png", 64),
            ("icon_128x128.png", 128),
            ("icon_128x128@2x.png", 256),
            ("icon_256x256.png", 256),
            ("icon_256x256@2x.png", 512),
            ("icon_512x512.png", 512),
            ("icon_512x512@2x.png", 1024),
        ]
        for filename, px in specs:
            _render_icon_png(px).save(iconset / filename, format="PNG")
        subprocess.run(
            ["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
            check=True,
        )


def _c_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def build_app(
    out_dir: Path = DEFAULT_OUT_DIR,
    project_root: Path = PROJECT_ROOT,
    python_bin: Path | None = None,
    dock_icon: bool = False,
) -> Path:
    """Build Likhari.app inside ``out_dir`` and return its Path."""
    if python_bin is None:
        python_bin = project_root / ".venv" / "bin" / "python"
    if not python_bin.exists():
        raise FileNotFoundError(f"Python interpreter not found at {python_bin}")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    app_path = out_dir / APP_NAME
    if app_path.exists():
        shutil.rmtree(app_path)

    contents = app_path / "Contents"
    macos_dir = contents / "MacOS"
    resources_dir = contents / "Resources"
    macos_dir.mkdir(parents=True)
    resources_dir.mkdir(parents=True)

    # 1. Info.plist
    plist_data = {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleDisplayName": "Likhari",
        "CFBundleExecutable": "Likhari",
        "CFBundleIconFile": "Likhari",
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": "Likhari",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "0.1.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "12.0",
        "LSUIElement": not dock_icon,
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": (
            "Likhari needs microphone access to transcribe your speech."
        ),
        "NSAppleEventsUsageDescription": (
            "Likhari needs permission to paste transcribed text at your cursor."
        ),
    }
    with (contents / "Info.plist").open("wb") as f:
        plistlib.dump(plist_data, f)

    # 2. Icon
    _build_icns(resources_dir / "Likhari.icns")

    # 3. Compiled Mach-O launcher
    exe_path = macos_dir / "Likhari"
    c_src = _LAUNCHER_C % (
        _c_escape(str(project_root)),
        _c_escape(str(python_bin)),
    )
    with tempfile.NamedTemporaryFile("w", suffix=".c", delete=False) as tf:
        tf.write(c_src)
        c_path = tf.name
    try:
        base_prefix = Path(python_bin.resolve().parent.parent)
        py_inc = base_prefix / "include" / "python3.12"
        py_lib = base_prefix / "lib"

        clt_clang = Path("/Library/Developer/CommandLineTools/usr/bin/clang")
        clang_bin = str(clt_clang) if clt_clang.exists() else "/usr/bin/clang"
        clang_cmd = [clang_bin, "-O2"]
        clt_sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk")
        if clt_clang.exists() and clt_sdk.exists():
            clang_cmd += ["-isysroot", str(clt_sdk)]
        clang_cmd += [
            f"-I{py_inc}",
            f"-L{py_lib}",
            f"-Wl,-rpath,{py_lib}",
            "-lpython3.12",
            "-o",
            str(exe_path),
            c_path,
        ]
        subprocess.run(clang_cmd, check=True)
    finally:
        os.unlink(c_path)
    os.chmod(exe_path, 0o755)

    # 4. Ad-hoc sign so macOS TCC tracks permissions consistently
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(app_path)],
        check=True,
    )
    return app_path


def install_to_applications(app_path: Path, dest_dir: Path = Path("/Applications")) -> Path:
    dest = dest_dir / APP_NAME
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(app_path, dest, symlinks=True)
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(dest)],
        check=True,
    )
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build macOS Likhari.app bundle.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Output directory for Likhari.app (default: dist/).",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="Also copy Likhari.app to /Applications/Likhari.app.",
    )
    parser.add_argument(
        "--dock",
        action="store_true",
        help="Show Likhari in the Dock (default: menu-bar-only LSUIElement=true).",
    )
    args = parser.parse_args()

    app_path = build_app(out_dir=args.out_dir, dock_icon=args.dock)
    print(f"Built {app_path}")
    if args.install:
        installed = install_to_applications(app_path)
        print(f"Installed to {installed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
