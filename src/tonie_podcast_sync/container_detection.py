"""Best-effort Linux container detection for console wrapping."""

from pathlib import Path


def is_running_in_container() -> bool:
    try:
        init = Path("/proc/1/cgroup").read_text()
        if any(runtime in init for runtime in ("docker", "containerd", "kubepods", "lxc", "podman")):
            return True
        current = Path("/proc/self/cgroup").read_text().strip()
        return current == "0::/" or ("init.scope" not in init and "systemd" not in init)
    except OSError:
        return False
