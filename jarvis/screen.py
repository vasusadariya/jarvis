"""One picture of the screen, only when the user asks. It is never written anywhere but a temporary file."""
import ctypes
import sys
import tempfile
from pathlib import Path

from .mac import ToolError, run

GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"


def allowed():
    """Without permission macOS quietly returns only the wallpaper, so ask it first."""
    if sys.platform != "darwin":
        return True
    try:
        cg = ctypes.CDLL(GRAPHICS)
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        cg.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
        return cg.CGPreflightScreenCaptureAccess() or cg.CGRequestScreenCaptureAccess()
    except (OSError, AttributeError):
        return True


def capture():
    """JPEG bytes of the main screen, small enough to send quickly and still readable."""
    if not allowed():
        raise ToolError("macOS has not allowed screen recording. The user must turn it on for their terminal app in System "
                        "Settings, Privacy and Security, Screen Recording, then restart the terminal")
    with tempfile.TemporaryDirectory() as d:
        shot = Path(d) / "screen.jpg"
        run("screencapture", "-x", "-m", "-t", "jpg", str(shot))
        if not shot.exists():
            raise ToolError("the screen could not be captured")
        run("sips", "-Z", "1920", "-s", "formatOptions", "70", str(shot))
        return shot.read_bytes()
