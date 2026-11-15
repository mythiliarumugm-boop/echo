"""System controls (Phase 3.3): volume, media, brightness, apps, windows, lock, sleep.

`windows.py` holds the real Windows calls (ctypes + PowerShell, no extra packages)
behind the small `SystemControl` interface, so skills can be tested with a fake.
"""
