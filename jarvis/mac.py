"""Running macOS commands."""
import subprocess


class ToolError(Exception):
    """The message is given to the model so it can explain or try again."""


def run(*args, timeout=10):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise ToolError("this only works on a Mac") from None
    except subprocess.TimeoutExpired:
        raise ToolError("the Mac did not respond in time") from None
    if p.returncode:
        raise ToolError(p.stderr.strip()[:200] or "the command failed")
    return p.stdout.strip()
