"""Build LocalTC.app for Macs with Apple Silicon, and the disk image it's downloaded as: the committed source (git HEAD),
a Python of its own and every package, so it needs nothing installed and downloads nothing to start. Runs on a Mac with
Xcode's command line tools and uv.

    python3 tools/build_mac_app.py            # dist/LocalTC.app, dist/LocalTC-X.Y.Z.dmg, and for the updater
                                              #   dist/LocalTC-X.Y.Z-mac.zip with its SHA256SUMS-mac
    python3 tools/build_mac_app.py --app-only # dist/LocalTC.app alone
    python3 tools/build_mac_app.py --sign "Developer ID Application: NAME (TEAM)" --notarize PROFILE

Without --sign it's signed for this Mac only ("ad hoc"): it opens here, another Mac warns that it can't be checked, and
macOS asks for the microphone and the keys again after each new build. With a Developer ID (an Apple Developer account)
it doesn't, once notarized. PROFILE is a name given to Apple's login in the Keychain (nothing is kept here):

    xcrun notarytool store-credentials PROFILE

Downloads are kept in build/mac-cache between builds.
"""

import argparse
import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / "installer" / "mac"
CACHE = ROOT / "build" / "mac-cache"
PYTHON = "3.12"
MACOS = "14.0"  # the oldest macOS it opens on (as install/install.sh asks)
BUNDLE_ID = "tech.localtc.app"
MACHO = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}  # a 64-bit Mach-O, or several in one file
# In Python's library and never used by LocalTC: its tests, Tk, IDLE, pip and what only building C needs.
UNUSED = ("bin/[!p]*", "bin/pip*", "bin/pydoc*", "bin/python*-config", "include", "share", "lib/pkgconfig", "lib/tcl*",
          "lib/tk*", "lib/itcl*", "lib/thread*", "lib/libtcl*", "lib/libtk*", "lib/Tix*", "lib/python3.12/test",
          "lib/python3.12/idlelib", "lib/python3.12/tkinter", "lib/python3.12/turtledemo", "lib/python3.12/ensurepip",
          "lib/python3.12/config-*", "lib/python3.12/lib-dynload/_tkinter*", "lib/python3.12/lib-dynload/_test*",
          "lib/python3.12/site-packages/pip", "lib/python3.12/site-packages/pip-*")


def run(*args: object, **more) -> subprocess.CompletedProcess:
    return subprocess.run([str(a) for a in args], check=True, **more)


def version() -> str:
    return re.search(r'__version__ = "([^"]+)"', (ROOT / "src/localtc/__init__.py").read_text(encoding="utf-8")).group(1)


def uv() -> str:
    found = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    return found if Path(found).is_file() else sys.exit("uv not found: brew install uv")


def machos(folder: Path) -> list[Path]:
    """Every program and library in a folder, the deepest first (the order they're signed in)."""
    found = []
    for path in folder.rglob("*"):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as f:
                if f.read(4) in MACHO:
                    found.append(path)
    return sorted(found, key=lambda p: -len(p.parts))


def python(into: Path) -> Path:
    """The carried Python (python-build-standalone, which runs from wherever it's put), without what LocalTC never uses."""
    run(uv(), "python", "install", PYTHON, "--install-dir", CACHE / "python", "--no-bin", "--quiet")
    found = [p for p in (CACHE / "python").glob(f"cpython-{PYTHON}.*-macos-aarch64-none") if not p.is_symlink()]
    newest = max(found, key=lambda p: [int(n) for n in re.findall(r"\d+", p.name.split("-")[1])])
    shutil.copytree(newest, into, symlinks=True)
    for pattern in UNUSED:
        for path in into.glob(pattern):
            shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    library = into / "lib" / f"libpython{PYTHON}.dylib"
    run("install_name_tool", "-id", f"@rpath/{library.name}", library, stderr=subprocess.DEVNULL)  # (signed again below)
    return into


def packages(carried: Path) -> Path:
    """Every package LocalTC needs on a Mac, for the oldest macOS it opens on, in the carried Python."""
    site = carried / "lib" / f"python{PYTHON}" / "site-packages"
    env = {**os.environ, "MACOSX_DEPLOYMENT_TARGET": MACOS}
    common = ["--python-platform", "aarch64-apple-darwin", "--python-version", PYTHON, "--quiet"]
    pinned = CACHE / "requirements.txt"
    run(uv(), "pip", "compile", ROOT / "pyproject.toml", *common, "--no-header", "--no-annotate", "-o", pinned, env=env)
    run(uv(), "pip", "install", "--target", site, *common, "--no-deps", "--link-mode", "copy", "-r", pinned, env=env)
    shutil.rmtree(site / "bin", ignore_errors=True)
    (site / "localtc.pth").write_text("../../../../app/src\n", encoding="utf-8")
    return site


def source(into: Path, work: Path) -> Path:
    """The committed source LocalTC runs from, as a release has it."""
    archive = work / "source.zip"
    run("git", "archive", "--format=zip", "-o", archive, "HEAD", "src", "config", "pyproject.toml", "CHANGELOG.md",
        "LICENSE", cwd=ROOT)
    with zipfile.ZipFile(archive) as z:
        z.extractall(into)
    return into


def info(v: str) -> dict:
    numeric = re.match(r"\d+\.\d+\.\d+", v).group(0)
    return {
        "CFBundleName": "LocalTC", "CFBundleDisplayName": "LocalTC", "CFBundleExecutable": "LocalTC",
        "CFBundleIdentifier": BUNDLE_ID, "CFBundleIconFile": "LocalTC", "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleShortVersionString": numeric, "CFBundleVersion": numeric,
        "LocalTCVersion": v,  # (with a pre-release's suffix, which Apple's two can't have)
        "LSMinimumSystemVersion": MACOS, "LSApplicationCategoryType": "public.app-category.simulation-games",
        "LSArchitecturePriority": ["arm64"], "NSHighResolutionCapable": True, "NSPrincipalClass": "NSApplication",
        "NSMicrophoneUsageDescription": "LocalTC listens to your radio calls while you hold push-to-talk. "
                                        "Your voice is recognised on this Mac.",
        "NSLocalNetworkUsageDescription": "LocalTC talks to X-Plane, and to its companion app on your phone or tablet.",
        "NSBonjourServices": ["_localtc._tcp"],
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    }


def launcher(app: Path, carried: Path) -> Path:
    exe = app / "Contents" / "MacOS" / "LocalTC"
    headers = next((CACHE / "python").glob(f"cpython-{PYTHON}.*-macos-aarch64-none/include/python{PYTHON}"))
    run("clang", "-arch", "arm64", f"-mmacosx-version-min={MACOS}", "-O2", "-Wall", "-Werror", f"-I{headers}",
        MAC / "launcher.c", carried / "lib" / f"libpython{PYTHON}.dylib", "-framework", "CoreFoundation",
        "-Wl,-rpath,@executable_path/../Resources/python/lib", "-o", exe)
    return exe


def check_macos(app: Path) -> None:
    """Nothing carried may need a newer macOS than the app says it does, or lack the code for Apple Silicon."""
    wanted = tuple(int(n) for n in MACOS.split("."))
    for path in machos(app):
        said = subprocess.run(["otool", "-arch", "arm64", "-l", str(path)], capture_output=True, text=True)
        if said.returncode != 0:
            sys.exit(f"{path.relative_to(app)} isn't for Apple Silicon")
        for found in re.findall(r"^\s*minos (\d+)\.(\d+)", said.stdout, re.M):
            if tuple(int(n) for n in found) > wanted:
                sys.exit(f"{path.relative_to(app)} needs macOS {'.'.join(found)}: LocalTC opens from {MACOS}")


def sign(app: Path, identity: str) -> None:
    """Every library, then the programs with what they're allowed, then the app as a whole."""
    base = ["codesign", "--force", "--sign", identity, "--options", "runtime"]
    base += ["--timestamp"] if identity != "-" else ["--timestamp=none"]
    allowed = ["--entitlements", MAC / "entitlements.plist"]
    interpreter = app / "Contents/Resources/python/bin" / f"python{PYTHON}"
    libraries = [p for p in machos(app / "Contents" / "Resources") if p != interpreter]
    for i in range(0, len(libraries), 50):
        run(*base, *libraries[i:i + 50], stderr=subprocess.DEVNULL)
    run(*base, *allowed, interpreter, stderr=subprocess.DEVNULL)
    run(*base, *allowed, app, stderr=subprocess.DEVNULL)
    run("codesign", "--verify", "--deep", "--strict", app)


def build(app: Path, identity: str) -> Path:
    v = version()
    with tempfile.TemporaryDirectory() as tmp:  # (in an iCloud folder, macOS marks the files and they can't be signed)
        work = Path(tmp)
        made = work / "LocalTC.app"
        resources = made / "Contents" / "Resources"
        resources.mkdir(parents=True)
        (made / "Contents" / "MacOS").mkdir()
        (made / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info(v)))
        shutil.copy2(ROOT / "install" / "localtc.icns", resources / "LocalTC.icns")
        carried = python(resources / "python")
        packages(carried)
        source(resources / "app", work)
        launcher(made, carried)
        # Compiled now, and not checked against the source when it runs: nothing is written into the app later.
        run(carried / "bin" / f"python{PYTHON}", "-I", "-m", "compileall", "-q", "-j", "0", "--invalidation-mode",
            "unchecked-hash", "-s", str(resources), resources, stdout=subprocess.DEVNULL)
        run("xattr", "-cr", made)
        check_macos(made)
        sign(made, identity)
        said = subprocess.run([str(made / "Contents/MacOS/LocalTC"), "--version"], capture_output=True, text=True,
                              env={"HOME": str(work / "home"), "PATH": "/usr/bin:/bin"}, timeout=120)
        if said.stdout.strip() != f"localtc {v}":
            sys.exit(f"The app doesn't run: {said.stdout}{said.stderr}")
        app.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(app, ignore_errors=True)
        run("ditto", made, app)
    return app


def archive(app: Path, out: Path) -> Path:
    out.unlink(missing_ok=True)
    run("ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, out)
    return out


def notarize(app: Path, profile: str) -> None:
    """Apple's check, and its answer put in the app, so it opens without the internet too."""
    with tempfile.TemporaryDirectory() as tmp:
        run("xcrun", "notarytool", "submit", archive(app, Path(tmp) / "LocalTC.zip"), "--keychain-profile", profile, "--wait")
    run("xcrun", "stapler", "staple", app)
    run("spctl", "--assess", "--type", "execute", app)


def disk_image(app: Path, out: Path, identity: str) -> Path:
    """LocalTC beside the Applications folder it's dragged to."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "LocalTC"
        folder.mkdir()
        run("ditto", app, folder / "LocalTC.app")
        (folder / "Applications").symlink_to("/Applications")
        run("hdiutil", "create", "-quiet", "-ov", "-volname", "LocalTC", "-srcfolder", folder, "-fs", "APFS", "-format",
            "ULMO", out)
    if identity != "-":
        run("codesign", "--sign", identity, "--timestamp", out)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app-only", action="store_true", help="LocalTC.app alone, no disk image or update")
    parser.add_argument("--out", type=Path, default=ROOT / "dist", metavar="FOLDER", help="where they go (dist)")
    parser.add_argument("--sign", default="-", metavar="IDENTITY", help="a Developer ID in the Keychain")
    parser.add_argument("--notarize", default="", metavar="PROFILE", help="notarytool's keychain profile (with --sign)")
    args = parser.parse_args()
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        sys.exit("LocalTC.app is built on a Mac with Apple Silicon")
    if args.notarize and args.sign == "-":
        parser.error("--notarize needs --sign: Apple only checks what a Developer ID has signed")
    dist, v = args.out.resolve(), version()
    if subprocess.run(["pgrep", "-f", f"{dist}/LocalTC.app/"], capture_output=True).returncode == 0:
        sys.exit(f"LocalTC is running from {dist}: quit it first, or build into another folder with --out")
    app = build(dist / "LocalTC.app", args.sign)
    if args.notarize:
        notarize(app, args.notarize)
    made = [app]
    if not args.app_only:
        with ThreadPoolExecutor() as pool:  # (each packs the whole app, for most of a minute)
            image = pool.submit(disk_image, app, dist / f"LocalTC-{v}.dmg", args.sign)
            zipped = pool.submit(archive, app, dist / f"LocalTC-{v}-mac.zip")
        made += [image.result(), update := zipped.result()]
        (dist / "SHA256SUMS-mac").write_text(
            f"{hashlib.sha256(update.read_bytes()).hexdigest()}  {update.name}\n", encoding="utf-8")
        made.append(dist / "SHA256SUMS-mac")
    for path in made:
        size = sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink()) if path.is_dir() else path.stat().st_size
        print(f"{path} ({size / 2**20:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
