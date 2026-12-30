"""Windows on the screen, and speaking with screen readers, on each system.

desktop_windows and desktop_unix offer the same names.
"""

import system

if system.WINDOWS:
    from desktop_windows import *  # noqa: F401,F403
else:
    from desktop_unix import *  # noqa: F401,F403
