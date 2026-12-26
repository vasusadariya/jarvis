"""Running macOS commands."""
import subprocess


class ToolError(Exception):
    """The message is given to the model so it can explain or try again."""


def run(*args, timeout=10, text=None):
    """Output of a command. `text` is given to it as input."""
    try:
        p = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
                           input=text)
    except FileNotFoundError:
        raise ToolError("this only works on a Mac") from None
    except subprocess.TimeoutExpired:
        raise ToolError("the Mac did not respond in time") from None
    if p.returncode:
        raise ToolError(p.stderr.strip()[:200] or "the command failed")
    return p.stdout.strip()
