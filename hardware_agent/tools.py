import shutil
import subprocess
from typing import Any, Callable, Dict, List, Tuple
from hardware_agent.parsers import (
    parse_cpu_info,
    parse_block_devices,
    parse_memory_summary,
    parse_dmi_memory,
    parse_proc_meminfo_fallback,
    parse_pci_devices,
)

ALLOW_LISTED_COMMANDS: Dict[str, Dict[str, Any]] = {
    "get_cpu_info": {
        "binary": "lscpu",
        "cmd": ["lscpu"],
        "requires_sudo": False,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_cpu_info",
                "description": "Retrieves CPU architecture, model name, core/thread count, clock speed, and virtualization support.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
    },
    "get_storage_devices": {
        "binary": "lsblk",
        "cmd": ["lsblk", "-J", "-o", "NAME,SIZE,TYPE,MOUNTPOINT,MODEL,ROTA,TRAN"],
        "requires_sudo": False,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_storage_devices",
                "description": "Lists physical storage drives (NVMe, SSD, HDD), capacities, partitions, and mount points.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
    },
    "get_memory_topology": {
        "binary": "dmidecode",
        "cmd": ["sudo", "-n", "/usr/sbin/dmidecode", "-t", "memory"],
        "requires_sudo": True,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_memory_topology",
                "description": "Retrieves physical RAM details including installed capacity, total slots, free slots, speed, and maximum supported motherboard capacity.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "include_empty_slots": {
                            "type": "boolean",
                            "description": "Whether to include empty RAM slots in the response.",
                        }
                    },
                    "required": [],
                },
            },
        },
    },
    "get_memory_usage": {
        "binary": "free",
        "cmd": ["free", "-b"],
        "requires_sudo": False,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_memory_usage",
                "description": "Retrieves live total, used, and available system RAM in gigabytes.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
    },
    "get_pci_hardware": {
        "binary": "lspci",
        "cmd": ["lspci"],
        "requires_sudo": False,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_pci_hardware",
                "description": "Lists PCI hardware components such as GPUs, Wi-Fi cards, and Ethernet controllers.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "device_filter": {
                            "type": "string",
                            "enum": ["all", "gpu", "network"],
                            "description": "Filter PCI devices by category.",
                        }
                    },
                    "required": [],
                },
            },
        },
    },
}

def discover_available_tools() -> Tuple[List[Dict[str, Any]], List[str]]:
    available_schemas = []
    missing_binaries = []

    for tool_name, spec in ALLOW_LISTED_COMMANDS.items():
        binary_path = shutil.which(spec["binary"])
        if binary_path or tool_name == "get_memory_topology":
            available_schemas.append(spec["schema"])
        else:
            missing_binaries.append(spec["binary"])

    return available_schemas, missing_binaries

def execute_allow_listed_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    if tool_name not in ALLOW_LISTED_COMMANDS:
        raise ValueError(f"Security Violation: Unauthorized tool '{tool_name}' blocked.")

    spec = ALLOW_LISTED_COMMANDS[tool_name]
    cmd = spec["cmd"]

    if tool_name == "get_memory_topology":
        include_empty = bool(arguments.get("include_empty_slots", True))
        if not shutil.which("dmidecode"):
            return parse_proc_meminfo_fallback()
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=5)
            return parse_dmi_memory(res.stdout, include_empty_slots=include_empty)
        except (subprocess.CalledProcessError, PermissionError, FileNotFoundError):
            fallback = parse_proc_meminfo_fallback()
            fallback["privilege_warning"] = (
                "Non-interactive sudo for `dmidecode` is not configured. Returned fallback memory data."
            )
            return fallback

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=5)
    except subprocess.TimeoutExpired:
        return {"error": f"Command `{cmd[0]}` timed out after 5 seconds."}
    except FileNotFoundError:
        return {"error": f"Binary `{cmd[0]}` is not installed on this system."}
    except subprocess.CalledProcessError as exc:
        return {"error": f"Command `{cmd[0]}` exited with code {exc.returncode}: {exc.stderr.strip()}"}

    dispatch_parsers: Dict[str, Callable[[str], Dict[str, Any]]] = {
        "get_cpu_info": parse_cpu_info,
        "get_storage_devices": parse_block_devices,
        "get_memory_usage": parse_memory_summary,
        "get_pci_hardware": lambda out: parse_pci_devices(
            out,
            device_filter=arguments.get("device_filter", "all")
            if arguments.get("device_filter") in {"all", "gpu", "network"}
            else "all",
        ),
    }

    return dispatch_parsers[tool_name](result.stdout)