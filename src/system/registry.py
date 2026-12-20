from __future__ import annotations
import logging
import winreg

logger = logging.getLogger(__name__)

HIVES = {
    "HKEY_CLASSES_ROOT": winreg.HKEY_CLASSES_ROOT,
    "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER,
    "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE,
    "HKEY_USERS": winreg.HKEY_USERS,
    "HKEY_CURRENT_CONFIG": winreg.HKEY_CURRENT_CONFIG,
}

def read_registry(hive: str, key_path: str, value_name: str) -> dict:
    """Read a Windows registry value."""
    if hive not in HIVES:
        return {"error": f"Invalid hive '{hive}'"}
    try:
        with winreg.OpenKey(HIVES[hive], key_path, 0, winreg.KEY_READ) as key:
            val, reg_type = winreg.QueryValueEx(key, value_name)
            return {"success": True, "value": val, "type": reg_type}
    except Exception as e:
        return {"error": str(e)}

def write_registry(hive: str, key_path: str, value_name: str, value: str, value_type: str = "string") -> dict:
    """Write a Windows registry value."""
    if hive not in HIVES:
        return {"error": f"Invalid hive '{hive}'"}
    try:
        reg_type_map = {
            "string": winreg.REG_SZ,
            "dword": winreg.REG_DWORD,
            "binary": winreg.REG_BINARY,
        }
        r_type = reg_type_map.get(value_type.lower(), winreg.REG_SZ)
        parsed_val = int(value) if r_type == winreg.REG_DWORD else value
        
        with winreg.OpenKey(HIVES[hive], key_path, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, value_name, 0, r_type, parsed_val)
        return {"success": True, "message": f"Wrote to {hive}\\{key_path}\\{value_name}"}
    except Exception as e:
        return {"error": str(e)}
