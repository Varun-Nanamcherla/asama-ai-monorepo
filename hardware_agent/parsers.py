import json
import os
import re
from typing import Any, Dict

def parse_cpu_info(stdout: str) -> Dict[str, Any]:
    cpu_data: Dict[str, Any] = {}
    for line in stdout.splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            clean_key = key.strip().lower().replace(" ", "_").replace("(", "").replace(")", "")
            cpu_data[clean_key] = val.strip()
    return {
        "architecture": cpu_data.get("architecture", "Unknown"),
        "model_name": cpu_data.get("model_name", "Unknown"),
        "total_logical_cpus": cpu_data.get("cpus", "Unknown"),
        "cores_per_socket": cpu_data.get("cores_per_socket", "Unknown"),
        "threads_per_core": cpu_data.get("threads_per_core", "Unknown"),
        "max_mhz": cpu_data.get("cpu_max_mhz", "Unknown"),
        "virtualization": cpu_data.get("virtualization", "None"),
    }

def parse_block_devices(stdout: str) -> Dict[str, Any]:
    try:
        data = json.loads(stdout)
        return {"blockdevices": data.get("blockdevices", [])}
    except json.JSONDecodeError as exc:
        return {"error": f"Failed to parse lsblk JSON: {exc}"}

def parse_memory_summary(stdout: str) -> Dict[str, Any]:
    lines = stdout.strip().splitlines()
    if len(lines) < 2:
        return {"error": "Unexpected `free -b` output format"}

    parts = lines[1].split()
    total_bytes = int(parts[1])
    used_bytes = int(parts[2])
    available_bytes = int(parts[6]) if len(parts) >= 7 else int(parts[3])

    return {
        "total_ram_gb": round(total_bytes / (1024**3), 2),
        "used_ram_gb": round(used_bytes / (1024**3), 2),
        "available_ram_gb": round(available_bytes / (1024**3), 2),
    }

def parse_dmi_memory(stdout: str, include_empty_slots: bool = True) -> Dict[str, Any]:
    max_cap_match = re.search(r"Maximum Capacity:\s*(.+)", stdout)
    num_devices_match = re.search(r"Number Of Devices:\s*(\d+)", stdout)

    blocks = stdout.split("Memory Device")
    slots = []
    installed_count = 0

    for block in blocks[1:]:
        size_m = re.search(r"Size:\s*(.+)", block)
        type_m = re.search(r"Type:\s*(.+)", block)
        speed_m = re.search(r"Speed:\s*(.+)", block)
        locator_m = re.search(r"Locator:\s*(.+)", block)
        manufacturer_m = re.search(r"Manufacturer:\s*(.+)", block)

        size_val = size_m.group(1).strip() if size_m else "Unknown"
        is_empty = "No Module Installed" in size_val or size_val == "0 B"

        if not is_empty:
            installed_count += 1

        if is_empty and not include_empty_slots:
            continue

        slots.append({
            "locator": locator_m.group(1).strip() if locator_m else "Unknown",
            "status": "Empty" if is_empty else "Occupied",
            "size": size_val,
            "type": type_m.group(1).strip() if type_m else "Unknown",
            "speed": speed_m.group(1).strip() if speed_m else "Unknown",
            "manufacturer": manufacturer_m.group(1).strip() if manufacturer_m else "Unknown",
        })

    total_slots = int(num_devices_match.group(1)) if num_devices_match else len(slots)

    return {
        "source": "dmidecode (BIOS SMBIOS)",
        "maximum_supported_capacity": max_cap_match.group(1).strip() if max_cap_match else "Unknown",
        "total_physical_slots": total_slots,
        "used_slots": installed_count,
        "free_slots": max(0, total_slots - installed_count),
        "slots": slots,
    }

def parse_proc_meminfo_fallback() -> Dict[str, Any]:
    meminfo_path = "/proc/meminfo"
    if not os.path.exists(meminfo_path):
        return {
            "source": "Simulated Fallback (Non-Linux Host)",
            "installed_ram_gb": 16.0,
            "total_physical_slots": 2,
            "used_slots": 1,
            "free_slots": 1,
            "maximum_supported_capacity": "64 GB",
            "note": "Running on non-Linux OS; simulated 1 free DDR4/DDR5 SO-DIMM slot for demo portability."
        }

    info = {}
    with open(meminfo_path, "r", encoding="utf-8") as f:
        for line in f:
            if ":" in line:
                k, v = line.split(":", 1)
                info[k.strip()] = v.strip()

    mem_total_kb = int(info.get("MemTotal", "0 kB").split()[0])
    mem_avail_kb = int(info.get("MemAvailable", "0 kB").split()[0])

    return {
        "source": "/proc/meminfo (Unprivileged Fallback)",
        "installed_ram_gb": round(mem_total_kb / (1024**2), 2),
        "available_ram_gb": round(mem_avail_kb / (1024**2), 2),
        "note": "Physical slot count and motherboard max RAM capacity require `sudo dmidecode -t memory`."
    }

def parse_pci_devices(stdout: str, device_filter: str = "all") -> Dict[str, Any]:
    devices = []
    for line in stdout.splitlines():
        lowered = line.lower()
        if device_filter == "gpu" and not any(k in lowered for k in ["vga", "3d", "display"]):
            continue
        if device_filter == "network" and not any(k in lowered for k in ["network", "ethernet", "wireless", "wi-fi"]):
            continue
        devices.append(line.strip())
    return {"filter": device_filter, "devices": devices}