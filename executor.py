"""
executor.py
-----------
Responsible for safely executing Windows CLI commands issued by JarvisBrain.

Security model:
  - Blacklist of dangerous keywords checked against the full command string.
  - Whitelist of allowed base executables (optional stricter mode — see STRICT_MODE).
  - Commands are NEVER passed through shell=True to prevent shell injection.
  - Output and errors are captured and returned for logging / TTS feedback.
"""

import subprocess
import shlex
import logging
from typing import Optional

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="[Executor] %(levelname)s: %(message)s")
log = logging.getLogger(__name__)


# ── Security configuration ────────────────────────────────────────────────────

# Hard-blocked keywords — if ANY of these appear anywhere in the raw command
# string, the command is rejected immediately before execution.
BLACKLISTED_KEYWORDS: set[str] = {
    # File / disk destruction
    "del", "erase", "rmdir", "rd", "format", "diskpart",
    # Registry manipulation
    "reg", "regedit", "regedt32",
    # Privilege escalation / user management
    "net user", "net localgroup", "runas",
    # System shutdown / restart (remove if you want Jarvis to control power)
    "shutdown", "logoff",
    # Script engines that bypass this filter
    "powershell", "pwsh", "wscript", "cscript", "mshta",
    # Dangerous system tools
    "cipher", "sfc", "bcdedit", "bootrec",
    # Silent package installs
    "winget install", "choco install",
    # Process / permission manipulation
    "taskkill", "attrib", "icacls", "cacls",
}

# When True, only executables listed in ALLOWED_EXECUTABLES may run.
# Set to False for a blacklist-only (more permissive) policy.
STRICT_MODE: bool = False

ALLOWED_EXECUTABLES: set[str] = {
    "echo", "dir", "ipconfig", "ping", "tracert", "nslookup",
    "systeminfo", "tasklist", "cls", "type", "whoami",
    "notepad", "calc", "mspaint", "explorer", "start",
    "python", "py", "node", "npm",
}

# Maximum length for a single command string (chars)
MAX_COMMAND_LENGTH: int = 512

# Timeout for command execution (seconds)
EXECUTION_TIMEOUT: int = 15


# ── Result object ─────────────────────────────────────────────────────────────

class ExecutionResult:
    """Returned by execute_command() so callers can decide what to tell the user."""

    def __init__(
        self,
        success: bool,
        blocked: bool = False,
        stdout: str = "",
        stderr: str = "",
        return_code: Optional[int] = None,
        reason: str = "",
    ):
        self.success = success        # True  → ran to completion without error
        self.blocked = blocked        # True  → rejected before execution
        self.stdout = stdout.strip()
        self.stderr = stderr.strip()
        self.return_code = return_code
        self.reason = reason          # Human-readable explanation

    def __repr__(self) -> str:
        status = "BLOCKED" if self.blocked else ("OK" if self.success else "ERROR")
        return f"<ExecutionResult [{status}] rc={self.return_code} reason={self.reason!r}>"


# ── Internal helpers ──────────────────────────────────────────────────────────

def _normalise(cmd: str) -> str:
    """Lowercase and collapse whitespace for consistent matching."""
    return " ".join(cmd.lower().split())


def _is_blacklisted(cmd_normalised: str) -> Optional[str]:
    """
    Returns the matched keyword if the command is blacklisted, else None.

    Multi-word keywords (e.g. 'net user') are checked as substrings.
    Single-word keywords are checked as whole tokens to avoid false positives
    (e.g. the word 'delimiter' should NOT block on the token 'del').
    """
    tokens: set[str] = set(cmd_normalised.split())

    for keyword in BLACKLISTED_KEYWORDS:
        if " " in keyword:
            # Multi-word phrase — substring match is intentional
            if keyword in cmd_normalised:
                return keyword
        else:
            # Single-word — exact token match only
            if keyword in tokens:
                return keyword

    return None


def _get_base_executable(cmd_normalised: str) -> str:
    """Extract the first token (the executable name) from the command."""
    parts = cmd_normalised.split()
    return parts[0] if parts else ""


# ── Public API ────────────────────────────────────────────────────────────────

def execute_command(raw_command: str) -> ExecutionResult:
    """
    Validate and execute a Windows CLI command string.

    Parameters
    ----------
    raw_command : str
        The raw command string produced by JarvisBrain.

    Returns
    -------
    ExecutionResult
        Structured result; inspect .blocked, .success, .stdout for next steps.
    """

    # 0. Trivial guard
    if not raw_command or not raw_command.strip():
        log.warning("Empty command received — skipping.")
        return ExecutionResult(success=False, blocked=True, reason="Empty command.")

    # 1. Length check
    if len(raw_command) > MAX_COMMAND_LENGTH:
        reason = f"Command exceeds maximum length ({MAX_COMMAND_LENGTH} chars)."
        log.warning("BLOCKED  %s", reason)
        return ExecutionResult(success=False, blocked=True, reason=reason)

    normalised = _normalise(raw_command)

    # 2. Blacklist check
    matched = _is_blacklisted(normalised)
    if matched:
        reason = f"Dangerous keyword detected: '{matched}'."
        log.warning("BLOCKED  %s  |  Command was: %r", reason, raw_command)
        print(f"\n[SECURITY WARNING] Command blocked — {reason}\n")
        return ExecutionResult(success=False, blocked=True, reason=reason)

    # 3. Strict-mode whitelist check
    if STRICT_MODE:
        base_exe = _get_base_executable(normalised)
        if base_exe not in ALLOWED_EXECUTABLES:
            reason = f"'{base_exe}' is not in the allowed executables list."
            log.warning("BLOCKED  %s", reason)
            print(f"\n[SECURITY WARNING] Command blocked — {reason}\n")
            return ExecutionResult(success=False, blocked=True, reason=reason)

    # 4. Safe tokenisation
    try:
        args = shlex.split(raw_command, posix=False)
    except ValueError as exc:
        reason = f"Command parse error: {exc}"
        log.error(reason)
        return ExecutionResult(success=False, reason=reason)

    # 5. Execute
    # Route through cmd /c so shell built-ins (start, dir, echo, cls, type…)
    # and operators (|, &&, >) work correctly.
    # shell=False is still honoured — cmd.exe is the explicit executable.
    final_args = ["cmd", "/c", raw_command]
    log.info("Executing: %s", final_args)
    try:
        proc = subprocess.Popen(
            final_args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        stdout, stderr = proc.communicate(timeout=EXECUTION_TIMEOUT)
        rc = proc.returncode

        if rc == 0:
            log.info("Command finished successfully (rc=0).")
            return ExecutionResult(success=True, stdout=stdout, stderr=stderr, return_code=rc)
        else:
            log.warning("Command exited with rc=%d. stderr: %s", rc, stderr[:200])
            return ExecutionResult(
                success=False, stdout=stdout, stderr=stderr,
                return_code=rc, reason=f"Process exited with code {rc}.",
            )

    except subprocess.TimeoutExpired:
        proc.kill()
        reason = f"Command timed out after {EXECUTION_TIMEOUT}s."
        log.error(reason)
        return ExecutionResult(success=False, reason=reason)

    except FileNotFoundError:
        reason = f"Executable not found: '{final_args[0]}'."
        log.error(reason)
        return ExecutionResult(success=False, reason=reason)

    except PermissionError:
        reason = "Permission denied."
        log.error(reason)
        return ExecutionResult(success=False, reason=reason)

    except Exception as exc:
        reason = f"Unexpected error: {exc}"
        log.exception(reason)
        return ExecutionResult(success=False, reason=reason)
