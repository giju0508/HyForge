from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


APP_NAME = "HyForge"
CONTENTS_DIR = "_internal"
PYTHON_DLL = "python314.dll"
ROCKETCEA_VERSION_FILE = Path("rocketcea") / "_version.py"


def run(cmd: list[str], cwd: Path) -> None:
    print("+ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def remove_tree(path: Path, repo_root: Path) -> None:
    resolved = path.resolve()
    root = repo_root.resolve()
    if resolved == root or root not in resolved.parents:
        raise RuntimeError(f"Refusing to remove path outside repo: {resolved}")
    if path.exists():
        print(f"Removing {path}", flush=True)
        shutil.rmtree(path)


def zip_folder(source_dir: Path, zip_path: Path, root_name: str) -> None:
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(source_dir.rglob("*")):
            if path.is_dir():
                continue
            archive_name = Path(root_name) / path.relative_to(source_dir)
            zf.write(path, archive_name.as_posix())


def assert_exists(path: Path, label: str) -> None:
    if not path.exists():
        raise RuntimeError(f"Missing {label}: {path}")


def validate_dist(dist_app: Path) -> None:
    exe_path = dist_app / f"{APP_NAME}.exe"
    internal_dir = dist_app / CONTENTS_DIR
    python_dll = internal_dir / PYTHON_DLL
    rocketcea_version = internal_dir / ROCKETCEA_VERSION_FILE
    nested_internal = internal_dir / CONTENTS_DIR
    misplaced_exe = internal_dir / f"{APP_NAME}.exe"

    assert_exists(exe_path, "application executable")
    assert_exists(python_dll, "Python runtime DLL")
    assert_exists(rocketcea_version, "RocketCEA runtime version file")

    if nested_internal.exists():
        raise RuntimeError(f"Invalid nested runtime directory: {nested_internal}")
    if misplaced_exe.exists():
        raise RuntimeError(f"Executable must not be inside {CONTENTS_DIR}: {misplaced_exe}")


def validate_zip(zip_path: Path) -> None:
    expected_exe = f"{APP_NAME}/{APP_NAME}.exe"
    expected_dll = f"{APP_NAME}/{CONTENTS_DIR}/{PYTHON_DLL}"
    expected_rocketcea_version = f"{APP_NAME}/{CONTENTS_DIR}/rocketcea/_version.py"
    forbidden_nested = f"{APP_NAME}/{CONTENTS_DIR}/{CONTENTS_DIR}/"
    forbidden_exe = f"{APP_NAME}/{CONTENTS_DIR}/{APP_NAME}.exe"

    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())

    if expected_exe not in names:
        raise RuntimeError(f"ZIP is missing {expected_exe}")
    if expected_dll not in names:
        raise RuntimeError(f"ZIP is missing {expected_dll}")
    if expected_rocketcea_version not in names:
        raise RuntimeError(f"ZIP is missing {expected_rocketcea_version}")
    if any(name.startswith(forbidden_nested) for name in names):
        raise RuntimeError(f"ZIP contains nested {CONTENTS_DIR}: {forbidden_nested}")
    if forbidden_exe in names:
        raise RuntimeError(f"ZIP contains misplaced executable: {forbidden_exe}")


def get_version(module_name: str) -> str:
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "show", module_name],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError:
        return "unknown"

    for line in result.stdout.splitlines():
        if line.startswith("Version:"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and validate a Windows HyForge release.")
    parser.add_argument(
        "--skip-upgrade",
        action="store_true",
        help="Do not upgrade PyInstaller packages before building.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    build_dir = repo_root / "build"
    dist_dir = repo_root / "dist"
    dist_app = dist_dir / APP_NAME
    zip_path = dist_dir / f"{APP_NAME}_windows.zip"

    if sys.version_info < (3, 14):
        raise RuntimeError("Python 3.14 or newer is required for this release build.")

    if not args.skip_upgrade:
        run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "-U",
                "pyinstaller",
                "pyinstaller-hooks-contrib",
            ],
            repo_root,
        )

    pyinstaller_version = get_version("pyinstaller")
    hooks_version = get_version("pyinstaller-hooks-contrib")
    print(f"PyInstaller: {pyinstaller_version}", flush=True)
    print(f"pyinstaller-hooks-contrib: {hooks_version}", flush=True)

    remove_tree(build_dir, repo_root)
    remove_tree(dist_dir, repo_root)

    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "Hyforge.spec",
        ],
        repo_root,
    )

    validate_dist(dist_app)
    zip_folder(dist_app, zip_path, APP_NAME)
    validate_zip(zip_path)

    print("Build validation passed.", flush=True)
    print(f"EXE: {dist_app / (APP_NAME + '.exe')}", flush=True)
    print(f"ZIP: {zip_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
