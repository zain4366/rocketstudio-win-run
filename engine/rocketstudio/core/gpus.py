"""SET-07 (T25): the graphics cards of this computer, for the GPU page of Settings. Read from the system, nothing is run and nothing asked for."""

from __future__ import annotations

import os
from pathlib import Path

CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
VENDORS = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel", "0x1414": "Microsoft (software)", "0x1af4": "Virtual machine", "0x15ad": "VMware"}


def _windows() -> list[dict]:
    import winreg
    out = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLASS) as root:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            if not sub.isdigit():
                continue
            try:
                with winreg.OpenKey(root, sub) as k:
                    def get(name: str):
                        try:
                            return winreg.QueryValueEx(k, name)[0]
                        except OSError:
                            return None
                    title, mem = get("DriverDesc"), get("HardwareInformation.qwMemorySize")
                    if title and get("MatchingDeviceId"):
                        out.append({"name": str(title), "vendor": str(get("ProviderName") or ""), "driver": str(get("DriverVersion") or ""), "memory_bytes": int(mem) if isinstance(mem, int) and mem > 0 else None})
            except OSError:
                continue
    return out


def _linux(root: Path = Path("/sys/class/drm")) -> list[dict]:
    out = []
    for d in sorted(root.glob("card[0-9]*")):
        if "-" in d.name:
            continue
        try:
            ven, dev = ((d / "device" / f).read_text().strip().lower() for f in ("vendor", "device"))
        except OSError:
            continue
        try:
            mem = int((d / "device" / "mem_info_vram_total").read_text())
        except (OSError, ValueError):
            mem = None
        out.append({"name": f"{VENDORS.get(ven, ven)} {dev}", "vendor": VENDORS.get(ven, ven), "driver": "", "memory_bytes": mem})
    return out


def listing() -> list[dict]:
    """[{name, vendor, driver, memory_bytes | None}]; [] when the system does not say."""
    try:
        return _windows() if os.name == "nt" else _linux()
    except (OSError, ImportError):
        return []
