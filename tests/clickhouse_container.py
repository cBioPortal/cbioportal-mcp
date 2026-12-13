"""Throwaway ClickHouse containers for tests that need a real server.

Each container carries the pytest process id as a label and gets a detached
watcher that removes it once that process is gone, so a pytest that is killed
(SIGKILL, OOM, a tool timeout) does not leave a ClickHouse server running.
``reap_orphans`` removes containers whose pytest process no longer exists, for
the case where the watcher died too.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
from collections.abc import Iterator

LABEL = "cbioportal-mcp.test"
PID_LABEL = f"{LABEL}.pid"


class ContainerStartError(RuntimeError):
    pass


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _remove(name: str) -> None:
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def _watch(name: str, pid: int) -> None:
    subprocess.Popen(
        [
            "sh",
            "-c",
            'while kill -0 "$1" 2>/dev/null; do sleep 5; done; docker rm -f "$2" >/dev/null 2>&1',
            "clickhouse-container-watch",
            str(pid),
            name,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


@contextlib.contextmanager
def clickhouse_container(name: str, image: str) -> Iterator[int]:
    """Run ``image`` as ``name`` and yield its HTTP port on 127.0.0.1.

    The container is removed on exit, and by the watcher if this process dies.
    Raises ContainerStartError when ``docker run`` fails.
    """
    pid = os.getpid()
    run = subprocess.run(
        [
            "docker", "run", "-d", "--rm", "--name", name,
            "--label", f"{LABEL}=1", "--label", f"{PID_LABEL}={pid}",
            "-p", "127.0.0.1::8123",
            "-e", "CLICKHOUSE_USER=admin", "-e", "CLICKHOUSE_PASSWORD=admin",
            "-e", "CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1",
            image,
        ],
        capture_output=True,
        text=True,
    )  # fmt: skip
    if run.returncode:
        raise ContainerStartError(f"could not start {image}: {run.stderr.strip()[:1000]}")
    try:
        _watch(name, pid)
        port_line = subprocess.run(
            ["docker", "port", name, "8123/tcp"], capture_output=True, text=True, check=True
        ).stdout.splitlines()[0]
        yield int(port_line.rsplit(":", 1)[1])
    finally:
        _remove(name)


def reap_orphans(*, include_own: bool = False) -> list[str]:
    """Remove test containers whose pytest process has exited; return their names.

    With ``include_own``, also remove the ones this process started.
    """
    try:
        listed = subprocess.run(
            [
                "docker", "ps", "-a", "--filter", f"label={LABEL}",
                "--format", f'{{{{.Names}}}}\t{{{{.Label "{PID_LABEL}"}}}}',
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return []
    if listed.returncode:
        return []
    removed = []
    for line in listed.stdout.splitlines():
        name, _, pid_text = line.partition("\t")
        try:
            pid = int(pid_text)
        except ValueError:
            pid = None
        own = pid == os.getpid()
        if (own and include_own) or (not own and (pid is None or not _pid_alive(pid))):
            _remove(name)
            removed.append(name)
    return removed
