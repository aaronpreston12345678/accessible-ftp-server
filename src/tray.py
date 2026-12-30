"""The icon in the system tray or menu bar, and notifications, on each system."""

import system

if system.WINDOWS:
    from tray_windows import TrayIcon  # noqa: F401
else:
    from tray_unix import TrayIcon  # noqa: F401
