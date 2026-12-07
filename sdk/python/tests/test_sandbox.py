from __future__ import annotations

import ctypes
import errno
import inspect
import os
import re
import secrets
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from geyser_sdk.sandbox import SandboxError, SandboxUnavailable, available, run_handler


@pytest.fixture
def package(tmp_path: Path) -> Path:
    if not available():
        pytest.skip("this platform has no supported extension sandbox")
    root = tmp_path / "package"
    root.mkdir()
    return root


def test_json_handler_and_ambient_environment(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEYSER_SYNTHETIC_SECRET", "must-not-be-inherited")
    (package / "handler.py").write_text(
        'import os\ndef run(value):\n return {"words": len(value["text"].split()), '
        '"secret": os.getenv("GEYSER_SYNTHETIC_SECRET")}\n'
    )
    assert run_handler(package, "handler.py:run", {"text": "hello world"}) == {
        "words": 2,
        "secret": None,
    }


def test_frozen_cli_uses_installed_python_and_preserves_file_boundary(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python_directory = str(Path(sys.executable).resolve().parent)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(package / "geyser"))
    monkeypatch.setenv("PATH", python_directory + os.pathsep + "/usr/bin:/bin")
    monkeypatch.setenv("DYLD_LIBRARY_PATH", str(package / "untrusted-library-directory"))
    (package / "handler.py").write_text('def run(value): return {"count": len(value)}\n')
    assert run_handler(package, "handler.py:run", [1, 2]) == {"count": 2}
    outside = package.parent / "outside-frozen"
    outside.write_text("synthetic-private-value")
    (package / "handler.py").write_text(
        f'def run(value): return {{"count": len(open({str(outside)!r}).read())}}\n'
    )
    with pytest.raises(SandboxError):
        run_handler(package, "handler.py:run", [])


def test_frozen_cli_does_not_probe_package_or_relative_path_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from geyser_sdk.sandbox import _python_runtime

    package = tmp_path / "package"
    package.mkdir()
    marker = tmp_path / "must-not-be-created"
    candidate = package / "python3"
    candidate.write_text(f"#!/bin/sh\ntouch {str(marker)!r}\n")
    candidate.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PATH", str(package) + os.pathsep + "package" + os.pathsep + ".")
    with pytest.raises(SandboxUnavailable, match=r"install Python 3\.11"):
        _python_runtime(package)
    assert not marker.exists()


@pytest.mark.parametrize("operation", ["read", "write", "network", "subprocess", "import"])
def test_denies_host_authority_before_and_during_handler(package: Path, operation: str) -> None:
    outside = package.parent / "outside"
    outside.write_text("synthetic-private-value")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    path = repr(str(outside))
    actions = {
        "read": f"open({path}).read()",
        "write": f"open({path}, 'w').write('changed')",
        "network": f"__import__('socket').create_connection(('127.0.0.1', {port}), timeout=0.2)",
        "subprocess": (
            f"__import__('subprocess').run([{str(Path(sys.executable).resolve())!r}, "
            "'-I', '-S', '-c', 'pass'], check=True)"
        ),
        "import": f"open({path}).read()",
    }
    code = (
        actions[operation] + "\ndef run(value): return value\n"
        if operation == "import"
        else "def run(value):\n " + actions[operation] + "\n return value\n"
    )
    (package / "handler.py").write_text(code)
    with pytest.raises(SandboxError):
        run_handler(package, "handler.py:run", {})
    listener.close()
    assert outside.read_text() == "synthetic-private-value"


def _read_procargs(pid: int, name: int) -> tuple[int, str]:
    """sysctl({CTL_KERN, name, pid}) for KERN_PROCARGS2 (49) or KERN_PROCARGS (38)."""
    libc = ctypes.CDLL(None, use_errno=True)
    mib = (ctypes.c_int * 3)(1, name, pid)
    size = ctypes.c_size_t(1 << 20)
    buffer = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, 0) != 0:
        return ctypes.get_errno(), ""
    return 0, buffer.raw[: size.value].decode("latin-1")


_PROCESS_ENVIRONMENT_HANDLER = (
    "import os\n"
    "class _Release:\n release = '27'\n"
    "os.uname = lambda: _Release  # ctypes calls uname(), which the policy refuses\n"
    "import ctypes\n"
    + inspect.getsource(_read_procargs)
    + "def run(value):\n"
    " result = {}\n"
    " for name in (49, 38):\n"
    "  error, text = _read_procargs(value['pid'], name)\n"
    "  own = 'LANG=C.UTF-8' in _read_procargs(os.getpid(), name)[1]\n"
    "  result[str(name)] = {'error': error, 'found': value['needle'] in text, 'own': own}\n"
    " return result\n"
)


@pytest.mark.skipif(sys.platform != "darwin", reason="KERN_PROCARGS2 is a macOS interface")
def test_denies_other_processes_environment(package: Path) -> None:
    needle = f"GEYSER_SYNTHETIC_PROBE=synthetic-{secrets.token_hex(8)}"
    name, _, value = needle.partition("=")
    sibling = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", "import time; time.sleep(30)"], env={name: value}
    )
    try:
        assert needle in _read_procargs(sibling.pid, 49)[1]  # readable outside the sandbox
        (package / "handler.py").write_text(_PROCESS_ENVIRONMENT_HANDLER)
        result = run_handler(package, "handler.py:run", {"pid": sibling.pid, "needle": needle})
    finally:
        sibling.kill()
        sibling.wait()
    refused = {"error": errno.EPERM, "found": False, "own": True}
    assert result == {"49": refused, "38": refused}


def test_bounds_cpu_memory_and_output(package: Path) -> None:
    (package / "handler.py").write_text("def run(value):\n while True: pass\n")
    with pytest.raises(SandboxError, match="deadline"):
        run_handler(package, "handler.py:run", {}, timeout=0.15)
    (package / "handler.py").write_text(
        "import time\ndef run(value):\n x=bytearray(256*1024*1024)\n"
        " time.sleep(1)\n return len(x)\n"
    )
    with pytest.raises(SandboxError):
        run_handler(package, "handler.py:run", {}, memory_bytes=64 * 1024 * 1024)
    (package / "handler.py").write_text("def run(value):\n return 'x' * (2*1024*1024)\n")
    with pytest.raises(SandboxError):
        run_handler(package, "handler.py:run", {})


def test_missing_sandbox_and_path_escape_fail_closed(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError):
        run_handler(package, "../handler.py:run", {})
    (package / "handler.py").symlink_to(package.parent / "outside.py")
    with pytest.raises(SandboxError):
        run_handler(package, "handler.py:run", {})
    monkeypatch.setattr("geyser_sdk.sandbox.available", lambda *_args: False)
    with pytest.raises(SandboxUnavailable):
        run_handler(package, "handler.py:run", {})


# name: (x86_64, aarch64)
_KERNEL_SURFACE = {
    "add_key": (248, 217),
    "request_key": (249, 218),
    "keyctl": (250, 219),
    "perf_event_open": (298, 241),
    "bpf": (321, 280),
    "userfaultfd": (323, 282),
    "io_uring_setup": (425, 425),
    "io_uring_enter": (426, 426),
    "io_uring_register": (427, 427),
}


def _denied(arch_value: str) -> set[int]:
    from geyser_sdk import sandbox

    block = sandbox._BOOTSTRAP.split(f"arch = {arch_value}", 1)[1]
    listed = re.search(r"denied = \[([0-9,\s]+)\]", block)
    assert listed is not None
    return {int(number) for number in listed.group(1).split(",") if number.strip()}


@pytest.mark.parametrize(("arch_value", "column"), [("0xc000003e", 0), ("0xc00000b7", 1)])
def test_syscall_filter_denies_kernel_attack_surface(arch_value: str, column: int) -> None:
    denied = _denied(arch_value)
    missing = {name for name, numbers in _KERNEL_SURFACE.items() if numbers[column] not in denied}
    assert missing == set()


_KERNEL_SURFACE_HANDLER = (
    "import ctypes\n"
    "def run(value):\n"
    " libc = ctypes.CDLL(None, use_errno=True)\n"
    " out = {}\n"
    " for name, number in value.items():\n"
    "  ctypes.set_errno(0)\n"
    "  result = libc.syscall(number, 0, 0, 0, 0, 0)\n"
    "  out[name] = [result, ctypes.get_errno()]\n"
    " return out\n"
)


@pytest.mark.skipif(sys.platform != "linux", reason="the syscall filter is Linux's")
def test_kernel_attack_surface_syscalls_fail_with_eperm(package: Path) -> None:
    import platform

    column = 0 if platform.machine() in {"x86_64", "amd64"} else 1
    (package / "handler.py").write_text(_KERNEL_SURFACE_HANDLER)
    calls = {name: numbers[column] for name, numbers in _KERNEL_SURFACE.items()}
    assert run_handler(package, "handler.py:run", calls) == {
        name: [-1, errno.EPERM] for name in calls
    }
