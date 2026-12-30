"""Read-only system readings."""
from __future__ import annotations

import platform
import sys

import psutil


def gpus() -> list[dict]:
    try:
        import pynvml as nv

        nv.nvmlInit()
    except Exception:  # no NVIDIA driver
        return []
    try:
        out = []
        for i in range(nv.nvmlDeviceGetCount()):
            h = nv.nvmlDeviceGetHandleByIndex(i)
            m = nv.nvmlDeviceGetMemoryInfo(h)
            name = nv.nvmlDeviceGetName(h)
            out.append({"name": name.decode() if isinstance(name, bytes) else name, "memory_total": m.total, "memory_used": m.used,
                        "load": nv.nvmlDeviceGetUtilizationRates(h).gpu})
        return out
    except Exception:
        return []
    finally:
        nv.nvmlShutdown()


def snapshot(interval: float = 0.3) -> dict:
    vm = psutil.virtual_memory()
    disks = []
    for p in psutil.disk_partitions(all=False):
        if "cdrom" in p.opts or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        if u.total > 1e9 and not any(d["total"] == u.total and d["free"] == u.free for d in disks):
            disks.append({"name": p.mountpoint, "total": u.total, "used": u.used, "free": u.free})
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    me = psutil.Process()
    return {"os": f"{platform.system()} {platform.release()}", "python": sys.version.split()[0], "cpu": psutil.cpu_percent(interval=interval),
            "cores": psutil.cpu_count(), "ram_total": vm.total, "ram_used": vm.total - vm.available, "disks": disks, "gpus": gpus(),
            "battery": {"percent": round(bat.percent), "charging": bool(bat.power_plugged)} if bat else None, "jarvis_ram": me.memory_info().rss}
