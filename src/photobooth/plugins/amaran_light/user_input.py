import sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _LastInputInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    def seconds_since_user_input() -> float | None:
        """Seconds since the last touch, mouse or keyboard input in the Windows session the app runs in, None if unknown."""
        info = _LastInputInfo(cbSize=ctypes.sizeof(_LastInputInfo))
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None

        return elapsed_seconds(ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF, info.dwTime)
else:

    def seconds_since_user_input() -> float | None:
        """Not available on this platform."""
        return None


def elapsed_seconds(now: int, last_input: int) -> float:
    """Both are 32 bit milliseconds that restart at 0 after 49.7 days."""
    elapsed = (now - last_input) & 0xFFFFFFFF
    # the last input may be slightly newer than now, which is no wait at all instead of 49 days.
    return 0.0 if elapsed > 0x7FFFFFFF else elapsed / 1000
