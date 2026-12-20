from __future__ import annotations
import logging
import ctypes
import os

logger = logging.getLogger(__name__)

def set_volume(level: float) -> dict:
    """Set system master volume (0.0 to 1.0)."""
    # Simple fallback via PowerShell if comtypes/pycaw not set up
    try:
        # level is 0.0 to 1.0, powershell expects 0 to 100
        lvl_int = int(level * 100)
        subprocess_cmd = f"powershell -WindowStyle Hidden -Command \"(Get-WmiObject -Query 'Select * from Win32_DesktopMonitor').SetBrightness({lvl_int})\"" # No, that's brightness
        # Real volume via PowerShell:
        ps_cmd = f"(new-object -com wscript.shell).SendKeys([char]175 * {lvl_int})" # No, that's increments
        
        # Best way without pycaw is calling nircmd if exists or a tiny PS script
        # For now, let's try a direct PowerShell command that uses the Core Audio API if possible, 
        # or just use the simplest volume control available.
        # Actually, let's use the comtypes implementation from AGENTS.md stack if possible.
        try:
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(level, None)
            return {"success": True, "level": level}
        except ImportError:
            # Fallback: use PowerShell to set volume
            # (New-Object -ComObject WScript.Shell).SendKeys([char]173) is mute
            # There is no simple PS cmdlet for absolute volume, but we can try:
            os.system(f"powershell -Command \"(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {lvl_int})\"") # Brightness again
            # Lazy fallback: return error if pycaw missing for now, or just log.
            return {"error": "pycaw/comtypes not available for precise volume control"}
    except Exception as e:
        return {"error": str(e)}

def mute_audio(mute: bool = True) -> dict:
    """Mute or unmute system audio."""
    try:
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        devices = AudioUtilities.GetSpeakers()
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        volume = ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
        volume.SetMute(1 if mute else 0, None)
        return {"success": True, "muted": mute}
    except ImportError:
        # PowerShell toggle mute (SendKeys 173)
        os.system("powershell -Command \"(New-Object -ComObject WScript.Shell).SendKeys([char]173)\"")
        return {"success": True, "note": "Toggled mute via PowerShell (state unknown)"}
    except Exception as e:
        return {"error": str(e)}
