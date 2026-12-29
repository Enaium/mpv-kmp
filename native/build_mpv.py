#!/usr/bin/env python3
#
# Builds a self-contained static libmpv (mpv + FFmpeg + libass + libplacebo and
# their static dependencies) for one target, merging every archive into a
# single libmpv.a. The JNI bridge links that archive into its one shared
# library, and Kotlin/Native cinterop embeds the same archive in the klib.
#
# Dependencies are downloaded from pinned release tarballs into
# build/static-mpv/cache and extracted into build/static-mpv/sources. Every
# target gets its own prefix/build tree under build/static-mpv/targets/<target>.
#
# Requirements on PATH: meson, ninja, pkg-config, make, python3 (with jinja2;
# the script bootstraps a local venv if jinja2 is missing), and a host C/C++
# toolchain. Android targets require an Android NDK (ANDROID_NDK_HOME,
# ANDROID_NDK_ROOT, or the SDK's default ndk/ location). Cross targets require
# the matching cross compiler.

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CACHE = ROOT / "build" / "static-mpv" / "cache"
DEFAULT_SOURCES = ROOT / "build" / "static-mpv" / "sources"
DEFAULT_OUTPUT_ROOT = ROOT / "build" / "static-mpv" / "targets"
ANDROID_API = 24


@dataclass(frozen=True)
class Source:
    filename: str
    url: str
    sha256: str


SOURCES = {
    "ffmpeg": Source(
        "ffmpeg-9.0.2.tar.xz",
        "https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz",
        "8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e",
    ),
    "libplacebo": Source(
        "libplacebo-7.387.0.tar.gz",
        "https://github.com/haasn/libplacebo/archive/refs/tags/v7.387.0.tar.gz",
        "f9e62d3774a9c4cfd198ec3abaa88294aaade2e31c04d5ab02bcf4abc98b1df5",
    ),
    "libass": Source(
        "libass-0.17.5.tar.xz",
        "https://github.com/libass/libass/releases/download/0.17.5/libass-0.17.5.tar.xz",
        "2dca25c0e0c837ddf00b52011b3f82cac1e4ddd3ad018227806b0c2288864acc",
    ),
    "freetype": Source(
        "freetype-2.15.0.tar.gz",
        "https://github.com/freetype/freetype/archive/refs/tags/VER-2-15-0.tar.gz",
        "87c7f1f8699b91e89f773f7dcfa505b044e1dae67f62a55d4e29c3afdcac4fb8",
    ),
    "fribidi": Source(
        "fribidi-1.0.18.tar.xz",
        "https://github.com/fribidi/fribidi/releases/download/v1.0.18/fribidi-1.0.18.tar.xz",
        "1de5e8073d035388b71d0b2d452b1da1f8caeea8a7702997b401fe1b6250727f",
    ),
    "harfbuzz": Source(
        "harfbuzz-15.1.0.tar.xz",
        "https://github.com/harfbuzz/harfbuzz/releases/download/15.1.0/harfbuzz-15.1.0.tar.xz",
        "0fc7c565443a5f4be7da65ac5ee5bd737d9b158dc908708b7689a0a5796b0c8d",
    ),
    "expat": Source(
        "expat-2.7.3.tar.gz",
        "https://github.com/libexpat/libexpat/releases/download/R_2_7_3/expat-2.7.3.tar.gz",
        "821ac9710d2c073eaf13e1b1895a9c9aa66c1157a99635c639fbff65cdbdd732",
    ),
    "fontconfig": Source(
        "fontconfig-2.15.0.tar.gz",
        "https://gitlab.freedesktop.org/fontconfig/fontconfig/-/archive/2.15.0/fontconfig-2.15.0.tar.gz",
        "cdebb4b805d33e9bdefcc0ef9743db638d2acb21139bbe1a6a85878d4c3e8c9e",
    ),
    "alsa": Source(
        "alsa-lib-1.2.14.tar.bz2",
        "https://www.alsa-project.org/files/pub/lib/alsa-lib-1.2.14.tar.bz2",
        "be9c88a0b3604367dd74167a2b754a35e142f670292ae47a2fdef27a2ee97a32",
    ),
    "vulkan_headers": Source(
        "vulkan-headers-1.4.309.tar.gz",
        "https://github.com/KhronosGroup/Vulkan-Headers/archive/refs/tags/v1.4.309.tar.gz",
        "437925ada160d86ed763d29dcb9318c1bb0d024d7deaf77bc7c170b8eb6b6f10",
    ),
    "fast_float": Source(
        "fast_float-8.1.0.tar.gz",
        "https://github.com/fastfloat/fast_float/archive/refs/tags/v8.1.0.tar.gz",
        "4bfabb5979716995090ce68dce83f88f99629bc17ae280eae79311c5340143e1",
    ),
}


@dataclass(frozen=True)
class Target:
    name: str
    system: str  # darwin, linux, windows, android
    cpu_family: str
    ffmpeg_arch: str
    abi: str | None = None
    triple: str | None = None
    android_prefix: str | None = None
    ffmpeg_cpu: str | None = None


TARGETS = {
    "macosArm64": Target("macosArm64", "darwin", "aarch64", "arm64"),
    "macosX64": Target("macosX64", "darwin", "x86_64", "x86_64"),
    "linuxX64": Target("linuxX64", "linux", "x86_64", "x86_64"),
    "linuxArm64": Target("linuxArm64", "linux", "aarch64", "aarch64"),
    "mingwX64": Target("mingwX64", "windows", "x86_64", "x86_64"),
    "androidNativeArm64": Target(
        "androidNativeArm64", "android", "aarch64", "aarch64",
        abi="arm64-v8a", triple="aarch64-linux-android",
        android_prefix="aarch64-linux-android", ffmpeg_cpu="armv8-a",
    ),
    "androidNativeArm32": Target(
        "androidNativeArm32", "android", "arm", "arm",
        abi="armeabi-v7a", triple="arm-linux-androideabi",
        android_prefix="armv7a-linux-androideabi", ffmpeg_cpu="armv7-a",
    ),
    "androidNativeX64": Target(
        "androidNativeX64", "android", "x86_64", "x86_64",
        abi="x86_64", triple="x86_64-linux-android",
        android_prefix="x86_64-linux-android",
    ),
    "androidNativeX86": Target(
        "androidNativeX86", "android", "x86", "x86",
        abi="x86", triple="i686-linux-android",
        android_prefix="i686-linux-android",
    ),
}

TARGET_ORDER = list(TARGETS)


def die(message: str) -> "NoReturn":
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def normalize_arch(value: str) -> str:
    value = value.lower()
    if value in ("arm64", "aarch64"):
        return "aarch64"
    if value in ("x86_64", "amd64", "x64"):
        return "x86_64"
    return value


def host_system() -> str:
    name = platform.system()
    if name == "Darwin":
        return "darwin"
    if name == "Linux":
        return "linux"
    if name == "Windows" or name.startswith("MINGW") or name.startswith("MSYS"):
        return "windows"
    return name.lower()


def host_arch() -> str:
    return normalize_arch(platform.machine() or "x86_64")


def host_is_arm() -> bool:
    return host_arch() == "aarch64"


def find_executable(name: str, extra_dirs: Iterable[Path] = ()) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for directory in extra_dirs:
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def path_env() -> str:
    dirs: list[str] = []
    if host_system() == "darwin":
        dirs += ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"]
    elif host_system() == "windows":
        dirs += [r"C:\msys64\mingw64\bin", r"C:\msys64\usr\bin"]
    dirs += [str(Path.home() / ".local" / "bin")]
    dirs += os.environ.get("PATH", "").split(os.pathsep)
    existing: list[str] = []
    for directory in dirs:
        if directory and directory not in existing and Path(directory).is_dir():
            existing.append(directory)
    return os.pathsep.join(existing)


def find_ndk() -> Path | None:
    env_values = [
        os.environ.get("ANDROID_NDK_HOME"),
        os.environ.get("ANDROID_NDK_ROOT"),
        os.environ.get("ANDROID_NDK"),
    ]
    for value in env_values:
        if value:
            path = Path(value)
            if (path / "build" / "cmake" / "android.toolchain.cmake").is_file():
                return path
    sdk_candidates = [
        os.environ.get("ANDROID_HOME"),
        os.environ.get("ANDROID_SDK_ROOT"),
    ]
    local_properties = ROOT / "local.properties"
    if local_properties.is_file():
        for line in local_properties.read_text().splitlines():
            line = line.strip()
            if line.startswith("sdk.dir="):
                sdk_candidates.append(line.split("=", 1)[1].strip())
    sdk_candidates += [
        str(Path.home() / "Library" / "Android" / "sdk"),
        str(Path.home() / "Android" / "Sdk"),
    ]
    for sdk in sdk_candidates:
        if not sdk:
            continue
        ndk_parent = Path(sdk) / "ndk"
        if not ndk_parent.is_dir():
            continue
        candidates = sorted(
            [p for p in ndk_parent.iterdir() if p.is_dir()],
            key=lambda p: p.name,
        )
        if not candidates:
            continue
        pinned = ndk_parent / "27.0.12077973"
        return pinned if pinned.is_dir() else candidates[-1]
    return None


def android_host_tag() -> str:
    system = host_system()
    if system == "darwin":
        return "darwin-x86_64"
    if system == "linux":
        return "linux-x86_64"
    if system == "windows":
        return "windows-x86_64"
    die(f"Unsupported host for Android builds: {system}")


def android_toolchain(target: Target) -> tuple[str, str, str, str, str, str]:
    ndk = find_ndk()
    if ndk is None:
        die("Android NDK was not found; set ANDROID_NDK_HOME or install an NDK")
    bin_dir = ndk / "toolchains" / "llvm" / "prebuilt" / android_host_tag() / "bin"
    if not bin_dir.is_dir():
        die(f"Android NDK toolchain directory missing: {bin_dir}")
    assert target.android_prefix is not None
    cc = bin_dir / f"{target.android_prefix}{ANDROID_API}-clang"
    cxx = bin_dir / f"{target.android_prefix}{ANDROID_API}-clang++"
    ar = bin_dir / "llvm-ar"
    ranlib = bin_dir / "llvm-ranlib"
    strip = bin_dir / "llvm-strip"
    nm = bin_dir / "llvm-nm"
    for tool in (cc, cxx, ar, ranlib, strip, nm):
        if not tool.is_file():
            die(f"Android NDK tool missing: {tool}")
    return tuple(str(p) for p in (cc, cxx, ar, ranlib, strip, nm))  # type: ignore[return-value]


def resolve_cross_tools(target: Target) -> dict[str, str] | None:
    """Returns compiler/tool paths for a cross build, or None for a native build."""
    system = host_system()
    arch = host_arch()
    if target.system == "android":
        cc, cxx, ar, ranlib, strip, nm = android_toolchain(target)
        return {
            "cc": cc, "cxx": cxx, "ar": ar, "ranlib": ranlib,
            "strip": strip, "nm": nm,
            "triple": target.triple or "aarch64-linux-android",
        }
    if target.system == "darwin":
        if system != "darwin":
            return None
        if target.cpu_family == arch:
            return None
        clang = find_executable("clang", [Path("/usr/bin")])
        clangxx = find_executable("clang++", [Path("/usr/bin")])
        if not clang or not clangxx:
            return None
        return {
            "cc": clang, "cxx": clangxx,
            "ar": find_executable("ar") or "ar",
            "ranlib": find_executable("ranlib") or "ranlib",
            "strip": find_executable("strip") or "strip",
            "nm": find_executable("nm") or "nm",
            "arch_flags": f"-arch {'arm64' if target.cpu_family == 'aarch64' else 'x86_64'}",
            "cross": True,
        }
    if target.system == "linux":
        if system != "linux":
            return None
        if arch == target.cpu_family:
            return None
        prefix = "x86_64-linux-gnu-" if target.cpu_family == "x86_64" else "aarch64-linux-gnu-"
        tools = {}
        for name, suffix in (
            ("cc", "gcc"), ("cxx", "g++"), ("ar", "ar"),
            ("ranlib", "ranlib"), ("strip", "strip"), ("nm", "nm"),
        ):
            path = find_executable(prefix + suffix)
            if not path:
                return None
            tools[name] = path
        tools["cross"] = True
        tools["triple"] = prefix[:-1]
        return tools
    if target.system == "windows":
        if system == "windows":
            tools = {}
            for name, suffix in (
                ("cc", "gcc"), ("cxx", "g++"), ("ar", "ar"),
                ("ranlib", "ranlib"), ("strip", "strip"), ("nm", "nm"),
                ("windres", "windres"), ("dlltool", "dlltool"),
            ):
                path = find_executable(suffix)
                if not path:
                    if name in ("windres", "dlltool"):
                        continue
                    return None
                tools[name] = path
            tools["cross"] = True
            tools["triple"] = "x86_64-w64-mingw32"
            return tools
        prefix = "x86_64-w64-mingw32-"
        tools = {}
        for name, suffix in (
            ("cc", "gcc"), ("cxx", "g++"), ("ar", "ar"),
            ("ranlib", "ranlib"), ("strip", "strip"), ("nm", "nm"),
            ("windres", "windres"), ("dlltool", "dlltool"),
        ):
            path = find_executable(prefix + suffix)
            if not path:
                if name in ("windres", "dlltool"):
                    continue
                return None
            tools[name] = path
        tools["cross"] = True
        tools["triple"] = "x86_64-w64-mingw32"
        return tools
    return None


def is_buildable(target: Target) -> bool:
    system = host_system()
    arch = host_arch()
    if target.system == "darwin":
        return system == "darwin"
    if target.system == "linux":
        return system == "linux" and (arch == target.cpu_family or resolve_cross_tools(target) is not None)
    if target.system == "windows":
        if system == "windows":
            return resolve_cross_tools(target) is not None
        return resolve_cross_tools(target) is not None
    if target.system == "android":
        if find_ndk() is None:
            return False
        try:
            android_toolchain(target)
        except SystemExit:
            return False
        return True
    return False


# ---------------------------------------------------------------------------
# Process helpers
# ---------------------------------------------------------------------------


class BuildContext:
    def __init__(self, target: Target, cache: Path, sources: Path, work: Path, jobs: int):
        self.target = target
        self.cache = cache
        self.sources = sources
        self.work = work
        self.jobs = jobs
        self.prefix = work / "prefix"
        self.build_root = work / "build"
        self.log_root = work / "logs"
        self.tools = resolve_cross_tools(target)
        self.cross_file: Path | None = None
        self.jinja_paths: list[str] = []
        self.base_env = self._make_env()

    def _make_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["PATH"] = path_env()
        env["PKG_CONFIG_LIBDIR"] = str(self.prefix / "lib" / "pkgconfig")
        env["PKG_CONFIG_PATH"] = ""
        # Keep pkg-config from falling back to host package directories.
        env.pop("PKG_CONFIG_ALLOW_SYSTEM_CFLAGS", None)
        env.pop("PKG_CONFIG_ALLOW_SYSTEM_LIBS", None)
        env["LC_ALL"] = "C"
        env["LANG"] = "C"
        if self.target.system == "darwin":
            # Match Kotlin/Native's macOS deployment target so the embedded
            # archives do not trigger "built for newer macOS" linker warnings.
            env["MACOSX_DEPLOYMENT_TARGET"] = "12.0"
        if self.jinja_paths:
            current = env.get("PYTHONPATH", "")
            parts = [p for p in self.jinja_paths if p]
            if current:
                parts.append(current)
            env["PYTHONPATH"] = os.pathsep.join(parts)
        return env

    def refresh_env(self) -> None:
        self.base_env = self._make_env()

    def log_file(self, name: str) -> Path:
        self.log_root.mkdir(parents=True, exist_ok=True)
        return self.log_root / f"{name}.log"

    def run(
        self,
        cmd: Sequence[str],
        *,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        name: str,
        check: bool = True,
    ) -> int:
        log_path = self.log_file(name)
        merged_env = dict(self.base_env)
        if env:
            merged_env.update(env)
        with open(log_path, "wb") as log:
            log.write(("$ " + " ".join(str(c) for c in cmd) + "\n").encode())
            log.flush()
            process = subprocess.run(
                [str(c) for c in cmd],
                cwd=str(cwd) if cwd else None,
                env=merged_env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        if process.returncode != 0:
            tail = log_path.read_text(errors="replace").splitlines()[-80:]
            message = (
                f"command failed (exit {process.returncode}): {' '.join(str(c) for c in cmd)}\n"
                f"--- {log_path} (last lines) ---\n" + "\n".join(tail)
            )
            if check:
                raise RuntimeError(message)
            print(message, file=sys.stderr)
        return process.returncode

    def run_shell_script(self, script: Path, args: Sequence[str], *, cwd: Path, name: str,
                         env: dict[str, str] | None = None) -> None:
        if host_system() == "windows":
            bash = find_executable("bash", [Path(r"C:\msys64\usr\bin")])
            if not bash:
                die("MSYS2 bash is required to run autotools/FFmpeg configure on Windows")
            normalized = [str(a).replace("\\", "/") for a in args]
            cmd = [bash, script.as_posix(), *normalized]
        else:
            cmd = ["sh", str(script), *[str(a) for a in args]]
        self.run(cmd, cwd=cwd, env=env, name=name)


def ensure_sources(cache: Path, sources: Path, keys: Iterable[str] | None = None) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    sources.mkdir(parents=True, exist_ok=True)
    for key in keys or SOURCES.keys():
        spec = SOURCES[key]
        dest = sources / key
        marker = dest / ".mpv-kmp-extracted"
        if marker.is_file() and marker.read_text().strip() == spec.sha256:
            continue
        lock = sources / f".{key}.lock"
        acquired = False
        for _ in range(600):
            try:
                os.mkdir(lock)
                acquired = True
                break
            except FileExistsError:
                time.sleep(0.5)
        if not acquired:
            die(f"timed out waiting for source lock: {lock}")
        try:
            if marker.is_file() and marker.read_text().strip() == spec.sha256:
                continue
            archive = cache / spec.filename
            if not archive.is_file() or sha256_file(archive) != spec.sha256:
                download(spec, archive)
            if dest.exists():
                shutil.rmtree(dest)
            print(f"[{key}] extracting {spec.filename}", flush=True)
            extract_stripped(archive, dest)
            marker.write_text(spec.sha256 + "\n")
        finally:
            try:
                os.rmdir(lock)
            except OSError:
                pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(spec: Source, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    print(f"downloading {spec.url}", flush=True)
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(spec.url, headers={"User-Agent": "mpv-kmp-build/1"})
            with urllib.request.urlopen(request, timeout=120) as response, open(partial, "wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
            actual = sha256_file(partial)
            if actual != spec.sha256:
                raise RuntimeError(
                    f"checksum mismatch for {spec.url}: expected {spec.sha256}, got {actual}",
                )
            os.replace(partial, target)
            return
        except Exception as exc:  # noqa: BLE001 - retry any download failure
            last_error = exc
            partial.unlink(missing_ok=True)
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    die(f"failed to download {spec.url}: {last_error}")


def extract_stripped(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            parts = [p for p in member.name.split("/") if p and p != "."]
            if len(parts) <= 1:
                continue
            rel = Path(*parts[1:])
            if ".." in rel.parts:
                continue
            target = dest / rel
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tf.extractfile(member)
                if source is None:
                    continue
                with open(target, "wb") as out:
                    shutil.copyfileobj(source, out)
                try:
                    os.chmod(target, member.mode & 0o777)
                except OSError:
                    pass
                # Preserve release tarball timestamps so generated autotools
                # files stay newer than configure.ac/Makefile.am as shipped.
                try:
                    os.utime(target, (member.mtime, member.mtime))
                except OSError:
                    pass
            elif member.issym():
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    if target.is_symlink() or target.exists():
                        target.unlink()
                    os.symlink(member.linkname, target)
                except OSError:
                    pass
            elif member.islnk():
                link_parts = [p for p in member.linkname.split("/") if p and p != "."]
                if len(link_parts) > 1:
                    link = dest / Path(*link_parts[1:])
                    if link.is_file():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(link, target)
    if not any(dest.iterdir()):
        die(f"archive {archive} did not contain a top-level source directory")


# ---------------------------------------------------------------------------
# Jinja2 bootstrap (libplacebo's shader generator requires it)
# ---------------------------------------------------------------------------


def ensure_jinja2(ctx: BuildContext) -> None:
    try:
        subprocess.run(
            [sys.executable, "-c", "import jinja2"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    except subprocess.CalledProcessError:
        pass
    # Share one venv across all targets so a four-ABI Android build does not
    # download/install jinja2 four times.
    venv = ctx.sources.parent / "python-venv"
    site_packages = venv / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    if not site_packages.is_dir():
        lock = ctx.sources.parent / ".python-venv.lock"
        acquired = False
        for _ in range(600):
            try:
                os.mkdir(lock)
                acquired = True
                break
            except FileExistsError:
                time.sleep(0.5)
        if not acquired:
            die(f"timed out waiting for python venv lock: {lock}")
        try:
            if not site_packages.is_dir():
                print("[python] installing jinja2 into build venv", flush=True)
                if not (venv / "bin" / "python").exists() and not (venv / "Scripts" / "python.exe").exists():
                    ctx.run(
                        [sys.executable, "-m", "venv", str(venv)],
                        name="python-venv",
                    )
                pip = venv / "bin" / "pip"
                if host_system() == "windows":
                    pip = venv / "Scripts" / "pip.exe"
                ctx.run(
                    [str(pip), "install", "--disable-pip-version-check", "-q", "jinja2"],
                    name="python-jinja2",
                )
        finally:
            try:
                os.rmdir(lock)
            except OSError:
                pass
    ctx.jinja_paths = [str(site_packages)]
    ctx.refresh_env()


# ---------------------------------------------------------------------------
# Toolchain / Meson helpers
# ---------------------------------------------------------------------------


def meson_executable() -> str:
    meson = find_executable("meson")
    if meson:
        return meson
    die("meson not found on PATH (install meson and ninja)")


def make_cross_file(ctx: BuildContext) -> Path | None:
    tools = ctx.tools
    if tools is None:
        return None
    target = ctx.target
    cross = ctx.work / "crossfile.txt"
    c = tools["cc"]
    cpp = tools["cxx"]
    if target.system == "darwin" and "arch_flags" in tools:
        flags = tools["arch_flags"].split()
        c = [c] + flags
        cpp = [cpp] + flags
    lines = [
        "[built-in options]",
        "buildtype = 'release'",
        "default_library = 'static'",
    ]
    if target.system == "windows":
        # Kotlin/Native links against an older MinGW CRT whose msvcrt-style
        # vsnprintf returns -1 on truncation. Use MinGW's own stdio wrappers
        # (provided by the older libmingwex) for C99 behavior.
        lines += [
            "c_args = ['-D__USE_MINGW_ANSI_STDIO=1']",
            "cpp_args = ['-D__USE_MINGW_ANSI_STDIO=1']",
        ]
    lines += [
        "[binaries]",
    ]

    def quote(value):
        if isinstance(value, list):
            return "[" + ", ".join("'" + str(v).replace("\\", "/") + "'" for v in value) + "]"
        return "'" + str(value).replace("\\", "/") + "'"

    lines += [
        f"c = {quote(c)}",
        f"cpp = {quote(cpp)}",
        f"ar = {quote(tools['ar'])}",
        f"strip = {quote(tools['strip'])}",
        f"pkgconfig = 'pkg-config'",
        f"pkg-config = 'pkg-config'",
        "ranlib = " + quote(tools.get("ranlib", tools["ar"])),
    ]
    if target.system == "darwin":
        lines.append(f"objc = {quote(c)}")
    if "windres" in tools:
        lines.append(f"windres = {quote(tools['windres'])}")
    if "dlltool" in tools:
        lines.append(f"dlltool = {quote(tools['dlltool'])}")
    lines += [
        "[host_machine]",
        f"system = '{target.system}'",
        f"cpu_family = '{target.cpu_family}'",
        f"cpu = '{target.cpu_family}'",
        "endian = 'little'",
    ]
    cross.write_text("\n".join(lines) + "\n")
    return cross


def meson_setup_and_build(
    ctx: BuildContext,
    name: str,
    source_dir: Path,
    options: Sequence[str],
    *,
    extra_env: dict[str, str] | None = None,
    stage_install: bool = False,
) -> None:
    build_dir = ctx.build_root / name
    marker = build_dir / ".mpv-kmp-installed"
    if marker.is_file():
        return
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)
    cmd: list[str] = [
        meson_executable(), "setup", str(build_dir), str(source_dir),
        f"--prefix={ctx.prefix}",
        "--libdir=lib",
        "--buildtype=release",
        "--default-library=static",
        "--wrap-mode=nodownload",
    ]
    if ctx.cross_file is not None:
        cmd += [f"--cross-file={ctx.cross_file}"]
    cmd += list(options)
    print(f"[{ctx.target.name}] meson setup {name}", flush=True)
    ctx.run(cmd, env=extra_env, name=f"{name}-configure")
    print(f"[{ctx.target.name}] build {name}", flush=True)
    ctx.run(
        [meson_executable(), "compile", "-C", str(build_dir), f"-j{ctx.jobs}"],
        env=extra_env,
        name=f"{name}-build",
    )
    install_env = dict(extra_env or {})
    stage = None
    if stage_install:
        stage = build_dir / "stage"
        if stage.exists():
            shutil.rmtree(stage)
        install_env["DESTDIR"] = str(stage)
    ctx.run(
        [meson_executable(), "install", "-C", str(build_dir), "--no-rebuild"],
        env=install_env or None,
        name=f"{name}-install",
    )
    if stage is not None:
        staged_prefix = stage / ctx.prefix.relative_to(ctx.prefix.anchor)
        if not staged_prefix.is_dir():
            die(f"{name} install did not produce {staged_prefix}")
        shutil.copytree(staged_prefix, ctx.prefix, dirs_exist_ok=True)
    marker.write_text("ok\n")


def run_make_install(ctx: BuildContext, name: str, build_dir: Path, *, env: dict[str, str] | None = None) -> None:
    print(f"[{ctx.target.name}] build {name}", flush=True)
    ctx.run(["make", f"-j{ctx.jobs}"], cwd=build_dir, env=env, name=f"{name}-build")
    ctx.run(["make", "install"], cwd=build_dir, env=env, name=f"{name}-install")


# ---------------------------------------------------------------------------
# Dependency builds
# ---------------------------------------------------------------------------


def build_meson_dep(
    ctx: BuildContext,
    name: str,
    source: Path,
    options: Sequence[str],
    *,
    stage_install: bool = False,
) -> None:
    meson_setup_and_build(ctx, name, source, options, stage_install=stage_install)


def build_expat(ctx: BuildContext, source: Path) -> None:
    build_dir = ctx.build_root / "expat"
    marker = build_dir / ".mpv-kmp-installed"
    if marker.is_file():
        return
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)
    configure = source / "configure"
    args = [
        f"--prefix={ctx.prefix}",
        "--enable-static",
        "--disable-shared",
        "--with-pic",
        "--without-docbook",
        "--without-xmlwf",
        "--without-examples",
        "--without-tests",
    ]
    env = dict(ctx.base_env)
    tools = ctx.tools
    if tools is not None:
        env.update({
            "CC": tools["cc"],
            "CXX": tools["cxx"],
            "AR": tools["ar"],
            "RANLIB": tools.get("ranlib", tools["ar"]),
            "STRIP": tools["strip"],
        })
        if tools.get("triple"):
            args += [f"--host={tools['triple']}"]
    ctx.run_shell_script(configure, args, cwd=build_dir, name="expat-configure", env=env)
    run_make_install(ctx, "expat", build_dir, env=env)
    marker.write_text("ok\n")


def build_fontconfig(ctx: BuildContext, source: Path) -> None:
    options = [
        "-Ddoc=disabled", "-Ddoc-txt=disabled", "-Ddoc-man=disabled",
        "-Ddoc-html=disabled", "-Ddoc-pdf=disabled", "-Dnls=disabled",
        "-Dtests=disabled", "-Dtools=disabled",
        "-Dcache-build=disabled", "-Diconv=disabled",
    ]
    if ctx.target.system == "linux":
        # Match the standard Linux fontconfig layout at application runtime
        # instead of baking the build prefix into the static library.
        options += [
            "-Dbaseconfig-dir=/etc/fonts",
            "-Dconfig-dir=/etc/fonts/conf.d",
            "-Dtemplate-dir=/usr/share/fontconfig/conf.avail",
            "-Dcache-dir=/var/cache/fontconfig",
        ]
    build_meson_dep(
        ctx, "fontconfig", source, options,
        stage_install=ctx.target.system == "linux",
    )


def build_alsa(ctx: BuildContext, source: Path) -> None:
    build_dir = ctx.build_root / "alsa"
    marker = build_dir / ".mpv-kmp-installed"
    if marker.is_file():
        return
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)
    configure = source / "configure"
    args = [
        f"--prefix={ctx.prefix}",
        "--enable-static",
        "--disable-shared",
        "--disable-ucm",
        "--disable-topology",
        "--disable-python",
        "--disable-rawmidi",
        "--disable-hwdep",
        "--disable-seq",
        "--disable-aload",
        "--with-configdir=/usr/share/alsa",
    ]
    env = dict(ctx.base_env)
    tools = ctx.tools
    if tools is not None:
        env.update({
            "CC": tools["cc"],
            "CXX": tools["cxx"],
            "AR": tools["ar"],
            "RANLIB": tools.get("ranlib", tools["ar"]),
            "STRIP": tools["strip"],
        })
        if tools.get("triple"):
            args += [f"--host={tools['triple']}"]
    # ALSA rejects --with-pic for static-only builds, but the archive is linked
    # into the JNI shared library, so compile its objects as PIC explicitly.
    env["CFLAGS"] = (env.get("CFLAGS", "") + " -O2 -fPIC").strip()
    ctx.run_shell_script(configure, args, cwd=build_dir, name="alsa-configure", env=env)
    print(f"[{ctx.target.name}] build alsa", flush=True)
    ctx.run(["make", f"-j{ctx.jobs}"], cwd=build_dir, env=env, name="alsa-build")
    # --with-configdir=/usr/share/alsa bakes the runtime config path into the
    # static archive; stage the install so ALSA's own config files do not try
    # to write to /usr/share/alsa on the build host.
    stage = build_dir / "stage"
    if stage.exists():
        shutil.rmtree(stage)
    install_env = dict(env)
    install_env["DESTDIR"] = str(stage)
    print(f"[{ctx.target.name}] install alsa", flush=True)
    ctx.run(["make", "install"], cwd=build_dir, env=install_env, name="alsa-install")
    staged_prefix = stage / ctx.prefix.relative_to(ctx.prefix.anchor)
    if not staged_prefix.is_dir():
        die(f"ALSA install did not produce {staged_prefix}")
    shutil.copytree(staged_prefix, ctx.prefix, dirs_exist_ok=True)
    marker.write_text("ok\n")


def build_ffmpeg(ctx: BuildContext, source: Path) -> None:
    build_dir = ctx.build_root / "ffmpeg"
    marker = build_dir / ".mpv-kmp-installed"
    if marker.is_file():
        return
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)
    target = ctx.target
    tools = ctx.tools
    args = [
        f"--prefix={ctx.prefix}",
        "--disable-shared",
        "--enable-static",
        "--enable-pic",
        "--disable-programs",
        "--disable-doc",
        "--disable-debug",
        "--disable-autodetect",
        "--disable-asm",
        "--disable-avdevice",
        "--disable-zlib",
        "--disable-bzlib",
        "--disable-lzma",
        "--disable-iconv",
        "--disable-videotoolbox",
        "--disable-audiotoolbox",
        "--disable-vaapi",
        "--disable-vdpau",
        "--disable-cuda-llvm",
        "--disable-cuvid",
        "--disable-nvenc",
        "--disable-nvdec",
        "--disable-amf",
        "--disable-d3d11va",
        "--disable-dxva2",
        "--disable-vulkan",
        "--disable-opencl",
        "--disable-mediacodec",
        "--disable-jni",
        "--disable-schannel",
        "--disable-securetransport",
        "--disable-sdl2",
        "--disable-xlib",
        "--disable-libxcb",
    ]
    # FFmpeg defaults to LGPL; do not enable GPL codecs/components.
    env = dict(ctx.base_env)
    native_ff_arch = {
        "aarch64": "arm64",
        "x86_64": "x86_64",
    }
    if target.system == "darwin":
        ff_arch = "arm64" if target.cpu_family == "aarch64" else "x86_64"
        args += [
            "--target-os=darwin",
            f"--arch={ff_arch}",
            "--cc=clang",
            "--cxx=clang++",
        ]
        if target.cpu_family != host_arch() or host_system() != "darwin":
            args += [
                "--enable-cross-compile",
                f"--extra-cflags=-arch {ff_arch}",
                f"--extra-ldflags=-arch {ff_arch}",
                "--host-cc=clang",
            ]
            if target.cpu_family == "x86_64":
                # clang targeting x86_64 also needs the host tools to match.
                pass
    elif target.system == "linux":
        args += [
            "--target-os=linux",
            f"--arch={target.ffmpeg_arch}",
        ]
        cross = tools is not None
        if cross:
            prefix = "aarch64-linux-gnu-" if target.cpu_family == "aarch64" else "x86_64-linux-gnu-"
            args += [
                "--enable-cross-compile",
                f"--cross-prefix={prefix}",
                f"--cc={tools['cc']}",
                f"--cxx={tools['cxx']}",
            ]
        else:
            args += ["--cc=gcc", "--cxx=g++"]
        flags = "-fPIC -fno-tree-vectorize"
        if target.cpu_family == "aarch64":
            flags += " -mno-outline-atomics"
        args += [f"--extra-cflags={flags}"]
    elif target.system == "windows":
        args += [
            "--target-os=mingw32",
            "--arch=x86_64",
        ]
        if host_system() == "windows":
            args += ["--cc=gcc", "--cxx=g++"]
        else:
            assert tools is not None
            args += [
                "--enable-cross-compile",
                "--cross-prefix=x86_64-w64-mingw32-",
                f"--cc={tools['cc']}",
                f"--cxx={tools['cxx']}",
            ]
        args += [
            "--disable-iconv",
            f"--extra-cflags=-D__USE_MINGW_ANSI_STDIO=1",
            f"--extra-cxxflags=-D__USE_MINGW_ANSI_STDIO=1",
        ]
    elif target.system == "android":
        assert tools is not None
        ff_arch = target.ffmpeg_arch
        args += [
            "--enable-cross-compile",
            "--target-os=android",
            f"--arch={ff_arch}",
            f"--cc={tools['cc']}",
            f"--cxx={tools['cxx']}",
            f"--ar={tools['ar']}",
            f"--ranlib={tools['ranlib']}",
            f"--strip={tools['strip']}",
            f"--nm={tools['nm']}",
        ]
        if target.cpu_family == "arm":
            args += [f"--cpu={target.ffmpeg_cpu or 'armv7-a'}"]
        cflags = "-fPIC -fno-tree-vectorize"
        if target.cpu_family in ("arm", "aarch64"):
            cflags += " -mno-outline-atomics"
        args += [f"--extra-cflags={cflags}"]
        env.update({
            "CC": tools["cc"],
            "CXX": tools["cxx"],
            "AR": tools["ar"],
            "RANLIB": tools["ranlib"],
            "STRIP": tools["strip"],
            "NM": tools["nm"],
        })
    else:
        die(f"unsupported FFmpeg target: {target.system}")
    configure = source / "configure"
    ctx.run_shell_script(configure, args, cwd=build_dir, name="ffmpeg-configure", env=env)
    run_make_install(ctx, "ffmpeg", build_dir, env=env)
    marker.write_text("ok\n")


def build_libass(ctx: BuildContext, source: Path) -> None:
    target = ctx.target
    options = [
        "-Dtest=disabled", "-Dcompare=disabled", "-Dprofile=disabled",
        "-Dfuzz=disabled", "-Dcheckasm=disabled", "-Dlibunibreak=disabled",
        "-Dasm=disabled",
    ]
    if target.system == "darwin":
        options += ["-Dcoretext=enabled", "-Ddirectwrite=disabled", "-Dfontconfig=disabled"]
    elif target.system == "windows":
        options += ["-Dcoretext=disabled", "-Ddirectwrite=enabled", "-Dfontconfig=disabled"]
    else:
        options += ["-Dcoretext=disabled", "-Ddirectwrite=disabled", "-Dfontconfig=enabled"]
    build_meson_dep(ctx, "libass", source, options)


def build_libplacebo(ctx: BuildContext, source: Path) -> None:
    vulkan_headers = (ctx.sources / "vulkan_headers" / "include").as_posix()
    fast_float = (ctx.sources / "fast_float" / "include").as_posix()
    c_include = f"-I{vulkan_headers}"
    cpp_include = f"-I{vulkan_headers} -I{fast_float}"
    build_meson_dep(
        ctx, "libplacebo", source,
        [
            "-Dvulkan=disabled", "-Dopengl=disabled", "-Dd3d11=disabled",
            "-Dshaderc=disabled", "-Dglslang=disabled", "-Dlcms=disabled",
            "-Ddovi=disabled", "-Dlibdovi=disabled", "-Dxxhash=disabled",
            "-Dunwind=disabled", "-Ddemos=false", "-Dtests=false",
            "-Dvk-proc-addr=disabled",
            f"-Dc_args={c_include}",
            f"-Dcpp_args={cpp_include}",
        ],
    )


def mpv_options(ctx: BuildContext) -> list[str]:
    target = ctx.target
    options = [
        "-Dlibmpv=true", "-Dcplayer=false", "-Dtests=false", "-Dbuild-date=false",
        # LGPL 2.1+ configuration; GPL-only features stay disabled below.
        "-Dgpl=false",
        "-Dcdda=disabled", "-Dcplugins=disabled", "-Ddvbin=disabled",
        "-Ddvda=disabled", "-Ddvdnav=disabled", "-Diconv=disabled",
        "-Djavascript=disabled", "-Djpeg=disabled", "-Dlcms2=disabled",
        "-Dlibarchive=disabled", "-Dlibavdevice=disabled", "-Dlibbluray=disabled",
        "-Dlibcurl=disabled", "-Dlua=disabled", "-Drubberband=disabled",
        "-Dsdl2-gamepad=disabled", "-Dsubrandr=disabled", "-Duchardet=disabled",
        "-Dvapoursynth=disabled", "-Dx11-clipboard=disabled", "-Dzimg=disabled",
        "-Dzlib=disabled", "-Djack=disabled", "-Dopenal=disabled",
        "-Doss-audio=disabled", "-Dpipewire=disabled", "-Dpulse=disabled",
        "-Dsdl2-audio=disabled", "-Dsndio=disabled", "-Damf=disabled",
        "-Dcaca=disabled", "-Dd3d11=disabled", "-Ddirect3d=disabled",
        "-Ddmabuf-wayland=disabled", "-Ddrm=disabled", "-Degl=disabled",
        "-Degl-android=disabled", "-Degl-angle=disabled", "-Degl-angle-lib=disabled",
        "-Degl-angle-win32=disabled", "-Degl-drm=disabled", "-Degl-wayland=disabled",
        "-Degl-x11=disabled", "-Dgbm=disabled", "-Dgl=disabled",
        "-Dgl-cocoa=disabled", "-Dgl-dxinterop=disabled", "-Dgl-win32=disabled",
        "-Dgl-x11=disabled", "-Dsdl2-video=disabled", "-Dshaderc=disabled",
        "-Dsixel=disabled", "-Dspirv-cross=disabled", "-Dplain-gl=disabled",
        "-Dvdpau=disabled", "-Dvdpau-gl-x11=disabled", "-Dvaapi=disabled",
        "-Dvaapi-drm=disabled", "-Dvaapi-wayland=disabled", "-Dvaapi-x11=disabled",
        "-Dvaapi-win32=disabled", "-Dvulkan=disabled", "-Dwayland=disabled",
        "-Dx11=disabled", "-Dxv=disabled", "-Dandroid-media-ndk=disabled",
        "-Dcuda-hwaccel=disabled", "-Dcuda-interop=disabled",
        "-Dd3d-hwaccel=disabled", "-Dd3d9-hwaccel=disabled",
        "-Dgl-dxinterop-d3d9=disabled", "-Dios-gl=disabled",
        "-Dvideotoolbox-gl=disabled", "-Dvideotoolbox-pl=disabled",
        "-Dmacos-cocoa-cb=disabled", "-Dmacos-media-player=disabled",
        "-Dmacos-touchbar=disabled", "-Dswift-build=disabled",
        "-Dwin32-smtc=disabled", "-Dhtml-build=disabled",
        "-Dmanpage-build=disabled", "-Dpdf-build=disabled",
        "-Dcocoa=disabled",
    ]
    if target.system == "darwin":
        options += [
            "-Dcoreaudio=enabled", "-Daudiounit=disabled", "-Davfoundation=disabled",
            "-Dalsa=disabled", "-Dwasapi=disabled", "-Daudiotrack=disabled",
            "-Daaudio=disabled", "-Dopensles=disabled",
        ]
    elif target.system == "linux":
        options += [
            "-Dcoreaudio=disabled", "-Daudiounit=disabled", "-Davfoundation=disabled",
            "-Dalsa=enabled", "-Dwasapi=disabled", "-Daudiotrack=disabled",
            "-Daaudio=disabled", "-Dopensles=disabled",
        ]
    elif target.system == "windows":
        options += [
            "-Dcoreaudio=disabled", "-Daudiounit=disabled", "-Davfoundation=disabled",
            "-Dalsa=disabled", "-Dwasapi=enabled", "-Daudiotrack=disabled",
            "-Daaudio=disabled", "-Dopensles=disabled",
        ]
    else:
        options += [
            "-Dcoreaudio=disabled", "-Daudiounit=disabled", "-Davfoundation=disabled",
            "-Dalsa=disabled", "-Dwasapi=disabled", "-Daudiotrack=enabled",
            "-Daaudio=disabled", "-Dopensles=enabled",
        ]
    return options


def build_mpv(ctx: BuildContext) -> None:
    meson_setup_and_build(ctx, "mpv", ROOT / "mpv", mpv_options(ctx))


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------


def build_linux_compat(ctx: BuildContext) -> Path | None:
    if ctx.target.system != "linux":
        return None
    source = ROOT / "native" / "linux_compat.c"
    obj = ctx.build_root / "linux_compat.o"
    archive = ctx.build_root / "linux_compat.a"
    cc = ((ctx.tools or {}).get("cc") or find_executable("gcc")
          or find_executable("cc") or "cc")
    ar = (ctx.tools or {}).get("ar") or find_executable("ar") or "ar"
    ctx.run(
        [cc, "-c", "-std=gnu11", "-fPIC", "-fvisibility=hidden", str(source), "-o", str(obj)],
        name="linux-compat",
    )
    if archive.exists():
        archive.unlink()
    ctx.run([ar, "rcs", str(archive), str(obj)], name="linux-compat-archive")
    return archive


def compile_mac_compat(ctx: BuildContext) -> Path | None:
    if ctx.target.system != "darwin":
        return None
    source = ROOT / "native" / "mac_compat.c"
    obj = ctx.build_root / "mac_compat.o"
    cc = (ctx.tools or {}).get("cc") or find_executable("clang") or "clang"
    cmd = [cc, "-c", "-fPIC", str(source), "-o", str(obj),
           f"-I{ROOT / 'mpv'}", f"-I{ctx.prefix / 'include'}"]
    if ctx.target.cpu_family != host_arch():
        # Keep the object in the target slice when clang targets a single arch.
        cmd[1:1] = ["-arch", "arm64" if ctx.target.cpu_family == "aarch64" else "x86_64"]
    print(f"[{ctx.target.name}] compile mac compat", flush=True)
    ctx.run(cmd, name="mac-compat")
    return obj


def merge_archives(ctx: BuildContext, output: Path) -> None:
    libs = [
        ctx.prefix / "lib" / "libmpv.a",
        ctx.prefix / "lib" / "libass.a",
        ctx.prefix / "lib" / "libavcodec.a",
        ctx.prefix / "lib" / "libavfilter.a",
        ctx.prefix / "lib" / "libavformat.a",
        ctx.prefix / "lib" / "libavutil.a",
        ctx.prefix / "lib" / "libswresample.a",
        ctx.prefix / "lib" / "libswscale.a",
        ctx.prefix / "lib" / "libplacebo.a",
        ctx.prefix / "lib" / "libfreetype.a",
        ctx.prefix / "lib" / "libfribidi.a",
        ctx.prefix / "lib" / "libharfbuzz.a",
    ]
    target = ctx.target
    if target.system in ("linux", "android"):
        libs += [ctx.prefix / "lib" / "libfontconfig.a", ctx.prefix / "lib" / "libexpat.a"]
    if target.system == "linux":
        libs += [ctx.prefix / "lib" / "libasound.a"]
        linux_compat = build_linux_compat(ctx)
        if linux_compat is not None:
            libs += [linux_compat]
    for lib in libs:
        if not lib.is_file():
            die(f"missing static archive for {target.name}: {lib}")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()
    print(f"[{target.name}] merging {len(libs)} archives into {output}", flush=True)
    if target.system == "darwin":
        mac_compat = compile_mac_compat(ctx)
        inputs = ([str(mac_compat)] if mac_compat else []) + [str(lib) for lib in libs]
        ctx.run(["/usr/bin/libtool", "-static", "-o", str(output), *inputs], name="merge-archives")
        return
    ar = (ctx.tools or {}).get("ar") or find_executable("ar") or "ar"
    mri = ctx.build_root / "merge.mri"
    lines = [f"create {output.as_posix()}"]
    for lib in libs:
        lines.append(f"addlib {lib.as_posix()}")
    lines += ["save", "end", ""]
    mri.write_text("\n".join(lines))
    log_path = ctx.log_file("merge-archives")
    env = dict(ctx.base_env)
    with open(log_path, "wb") as log:
        process = subprocess.run(
            [ar, "-M"],
            cwd=str(ctx.build_root),
            env=env,
            input=mri.read_bytes(),
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    if process.returncode != 0 or not output.is_file():
        tail = log_path.read_text(errors="replace").splitlines()[-60:]
        die(f"ar -M failed for {target.name}:\n" + "\n".join(tail))
    ranlib = (ctx.tools or {}).get("ranlib") or find_executable("ranlib")
    if ranlib:
        ctx.run([ranlib, str(output)], name="ranlib")


def stage_mingw_libstdcxx_charconv(ctx: BuildContext, source: Path, destination: Path) -> None:
    """Stages only MinGW libstdc++'s floating-point charconv objects.

    Kotlin/Native's MinGW runtime already links its own older libstdc++.
    Embedding the full newer archive resolves core C++ runtime symbols from
    the newer library while the K/N runtime was built against the old one,
    which makes the K/N GC spin on its first collection. libplacebo only needs
    the newer floating-point to_chars/from_chars, so embed just those objects
    and leave the rest to K/N's sysroot. The two objects define only charconv
    entry points and do not overlap any symbol in K/N's GCC 9 libstdc++.
    """
    ar = (ctx.tools or {}).get("ar") or find_executable("ar") or "ar"
    members = ("floating_from_chars.o", "floating_to_chars.o")
    work = ctx.build_root / "libstdcxx-charconv"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    listing = subprocess.run(
        [ar, "t", str(source)],
        cwd=str(work),
        env=ctx.base_env,
        capture_output=True,
        text=True,
    )
    if listing.returncode != 0:
        die(f"ar t failed for {source}: {listing.stderr.strip()}")
    available = set(listing.stdout.splitlines())
    missing = [member for member in members if member not in available]
    if missing:
        die(f"{source} is missing expected charconv objects: {', '.join(missing)}")
    ctx.run([ar, "x", str(source), *members], cwd=work, name="extract-mingw-charconv")
    if destination.exists():
        destination.unlink()
    ctx.run([ar, "rcs", str(destination), *members], cwd=work, name="stage-mingw-charconv")


def stage_mingw_compat(ctx: BuildContext, output_dir: Path) -> None:
    """Stages Windows CRT shims required by MinGW-built FFmpeg objects."""
    source = ROOT / "native" / "mingw_compat.c"
    obj = ctx.build_root / "mingw_compat.o"
    archive = output_dir / "libmingw_compat_runtime.a"
    cc = (ctx.tools or {}).get("cc") or find_executable("gcc") or "gcc"
    ar = (ctx.tools or {}).get("ar") or find_executable("ar") or "ar"
    ctx.run(
        [cc, "-c", "-O2", "-D__USE_MINGW_ANSI_STDIO=1", str(source), "-o", str(obj)],
        name="mingw-compat",
    )
    if archive.exists():
        archive.unlink()
    ctx.run([ar, "rcs", str(archive), str(obj)], name="mingw-compat-archive")
    print(f"[{ctx.target.name}] staged MinGW CRT compatibility shim: {archive.name}", flush=True)


def stage_cpp_runtime(ctx: BuildContext, output_dir: Path) -> None:
    """Stages the C++ runtime that the embedded C++ dependencies need.

    Kotlin/Native does not ship a libstdc++ matching the host/cross GCC that
    compiled HarfBuzz and libplacebo. Copy the matching static runtime next to
    libmpv.a and embed it into the klib with cinterop; for MinGW only the
    floating-point charconv subset is staged to preserve K/N's C++ runtime.
    macOS and Android use their system/NDK libc++ and need no extra archive.
    """
    target = ctx.target
    if target.system not in ("linux", "windows"):
        return
    cxx = (ctx.tools or {}).get("cxx")
    if not cxx:
        cxx = find_executable("g++") or find_executable("c++") or "g++"

    def tool_library(name: str) -> Path | None:
        try:
            result = subprocess.run(
                [cxx, f"-print-file-name={name}"],
                env=ctx.base_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        value = result.stdout.strip()
        if not value or value == name:
            return None
        path = Path(value)
        return path if path.is_file() else None

    wanted: list[tuple[str, str, bool]] = []
    if target.system == "linux":
        wanted.append(("libstdc++.a", "libstdc++_runtime.a", True))
    if target.system == "linux" and target.cpu_family == "aarch64":
        # GCC compiles aarch64 code with outline atomics by default; the
        # helpers live in libgcc.a, which K/N's older Linux sysroot lacks.
        wanted.append(("libgcc.a", "libgcc_runtime.a", True))
    if target.system == "windows":
        libstdcxx = tool_library("libstdc++.a")
        if libstdcxx is None:
            die(f"could not locate libstdc++.a via {cxx} for {target.name}")
        stage_mingw_libstdcxx_charconv(ctx, libstdcxx, output_dir / "libstdc++_runtime.a")
        print(f"[{target.name}] staged MinGW libstdc++ charconv runtime: libstdc++_runtime.a", flush=True)
        stage_mingw_compat(ctx, output_dir)
        wanted += [
            ("libgcc_eh.a", "libgcc_eh_runtime.a", True),
            ("libgcc.a", "libgcc_runtime.a", True),
            # K/N already links its own winpthread runtime; embedding another
            # copy causes duplicate pthread symbols in the final link.
            # K/N's bundled MinGW-w64 sysroot predates these Windows SDK
            # import libraries (used by mpv's win32 desktop support).
            ("libshcore.a", "libshcore_runtime.a", True),
            ("libpathcch.a", "libpathcch_runtime.a", True),
        ]
    for query, staged_name, required in wanted:
        source = tool_library(query)
        if source is None:
            if required:
                die(f"could not locate {query} via {cxx} for {target.name}")
            continue
        destination = output_dir / staged_name
        if destination.exists():
            destination.unlink()
        shutil.copy2(source, destination)
        print(f"[{target.name}] staged C++ runtime: {staged_name}", flush=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def prepare_target(ctx: BuildContext) -> None:
    ctx.work.mkdir(parents=True, exist_ok=True)
    ctx.prefix.mkdir(parents=True, exist_ok=True)
    ctx.build_root.mkdir(parents=True, exist_ok=True)
    ensure_jinja2(ctx)
    ctx.cross_file = make_cross_file(ctx)
    # Keep an up-to-date environment view for configure scripts.
    ctx.refresh_env()
    # Ensure pkg-config can see system-independent prefix packages only.
    src = ctx.sources

    build_meson_dep(
        ctx, "freetype", src / "freetype",
        [
            "-Dbrotli=disabled", "-Dbzip2=disabled", "-Dharfbuzz=disabled",
            "-Dpng=disabled", "-Dtests=disabled", "-Dzlib=disabled",
            "-Dmmap=enabled", "-Dhvf=disabled",
        ],
    )
    build_meson_dep(
        ctx, "fribidi", src / "fribidi",
        ["-Ddocs=false", "-Dbin=false", "-Dtests=false"],
    )
    build_meson_dep(
        ctx, "harfbuzz", src / "harfbuzz",
        [
            "-Dtests=disabled", "-Ddocs=disabled", "-Dglib=disabled",
            "-Dgobject=disabled", "-Dcairo=disabled", "-Dicu=disabled",
            "-Dfreetype=disabled", "-Dcoretext=disabled",
            "-Ddirectwrite=disabled", "-Draster=disabled",
            "-Dvector=disabled", "-Dgpu=disabled", "-Dsubset=disabled",
            "-Dutilities=disabled", "-Dintrospection=disabled",
            "-Dbenchmark=disabled",
        ],
    )
    if ctx.target.system in ("linux", "android"):
        build_expat(ctx, src / "expat")
        build_fontconfig(ctx, src / "fontconfig")
    build_libass(ctx, src / "libass")
    build_libplacebo(ctx, src / "libplacebo")
    build_ffmpeg(ctx, src / "ffmpeg")
    if ctx.target.system == "linux":
        build_alsa(ctx, src / "alsa")
    build_mpv(ctx)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build static libmpv for a Kotlin/Native target")
    parser.add_argument("--target", choices=TARGET_ORDER)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--sources-dir", type=Path, default=DEFAULT_SOURCES)
    parser.add_argument("--prepare-sources", action="store_true")
    parser.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 1))
    args = parser.parse_args()

    cache = args.cache_dir.resolve()
    sources = args.sources_dir.resolve()
    if args.prepare_sources:
        ensure_sources(cache, sources)
        return
    if not args.target:
        parser.error("--target is required unless --prepare-sources is used")
    target = TARGETS[args.target]
    if not is_buildable(target):
        die(
            f"{target.name} cannot be built on {host_system()}/{host_arch()}. "
            "Provide the matching toolchain/cross compiler and NDK if needed.",
        )
    work = (args.work_dir or (DEFAULT_OUTPUT_ROOT / "_work" / target.name)).resolve()
    output_dir = (args.output_dir or (DEFAULT_OUTPUT_ROOT / target.name)).resolve()
    ensure_sources(cache, sources)
    ctx = BuildContext(target, cache, sources, work, max(1, args.jobs))
    prepare_target(ctx)
    output = output_dir / "libmpv.a"
    merge_archives(ctx, output)
    if not output.is_file():
        die(f"static libmpv was not produced: {output}")
    stage_cpp_runtime(ctx, output_dir)
    print(f"[{target.name}] static libmpv ready: {output} ({output.stat().st_size // (1024 * 1024)} MiB)", flush=True)


if __name__ == "__main__":
    main()
