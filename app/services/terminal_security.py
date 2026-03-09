"""Terminal command security filtering.

Validates commands before execution in sandbox terminals.
Prevents sandbox escape, privilege escalation, and resource abuse.
"""

import re
import logging

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Blocked command patterns
# ---------------------------------------------------------------------------

# Commands that could allow sandbox escape or privilege escalation
_BLOCKED_EXACT: set[str] = {
    "sudo",
    "su",
    "doas",
    "pkexec",
    "chroot",
    "nsenter",
    "unshare",
    # Container / VM escape
    "docker",
    "podman",
    "nerdctl",
    "kubectl",
    "crictl",
    "ctr",
    # System administration
    "systemctl",
    "service",
    "init",
    "telinit",
    "shutdown",
    "reboot",
    "poweroff",
    "halt",
    # Package manager root operations (install is fine in sandbox, but
    # these can modify system state dangerously)
    "mount",
    "umount",
    "fdisk",
    "mkfs",
    "dd",
    # Kernel / module manipulation
    "insmod",
    "rmmod",
    "modprobe",
    "sysctl",
    # User / group management
    "useradd",
    "userdel",
    "usermod",
    "groupadd",
    "groupdel",
    "groupmod",
    "passwd",
    "chpasswd",
    # Network dangerous ops
    "iptables",
    "ip6tables",
    "nftables",
    "nft",
    "tc",
    "brctl",
    # Dangerous file ops targeting system dirs
    "chown",
    "chmod",
}

# Patterns that indicate an attempt to break out or abuse
_BLOCKED_PATTERNS: list[re.Pattern[str]] = [
    # Writing to /etc, /proc, /sys, /dev
    re.compile(r">\s*/(?:etc|proc|sys|dev)/", re.IGNORECASE),
    # Accessing host filesystem via /proc or /sys escape paths
    re.compile(r"/proc/\d+/root", re.IGNORECASE),
    re.compile(r"/proc/sysrq-trigger", re.IGNORECASE),
    # Reverse shells — common patterns
    re.compile(r"bash\s+-i\s+>&\s*/dev/tcp/", re.IGNORECASE),
    re.compile(r"nc\s+.*-e\s+/bin/", re.IGNORECASE),
    re.compile(r"ncat\s+.*-e\s+/bin/", re.IGNORECASE),
    re.compile(r"mkfifo\s+.*\s*nc\s+", re.IGNORECASE),
    re.compile(r"python[23]?\s+-c\s+.*socket", re.IGNORECASE),
    re.compile(r"perl\s+-e\s+.*socket", re.IGNORECASE),
    re.compile(r"ruby\s+-rsocket", re.IGNORECASE),
    re.compile(r"php\s+-r\s+.*fsockopen", re.IGNORECASE),
    re.compile(r"socat\s+.*exec:", re.IGNORECASE),
    # Cron / at (persistence)
    re.compile(r"\bcrontab\b", re.IGNORECASE),
    re.compile(r"\bat\b\s+", re.IGNORECASE),
    # Fork bombs
    re.compile(r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;", re.IGNORECASE),
    re.compile(r"\.\(\)\s*\{\s*\.\|\.\s*&\s*\}\s*;", re.IGNORECASE),
    # Disk fill attacks
    re.compile(r"cat\s+/dev/(?:zero|urandom)\s*>\s*/", re.IGNORECASE),
    # SSH key injection to system dirs
    re.compile(r">\s*/root/\.ssh/", re.IGNORECASE),
    re.compile(r">\s*/etc/ssh/", re.IGNORECASE),
    # Curl/wget piped to shell (remote code execution)
    re.compile(r"(?:curl|wget)\s+.*\|\s*(?:bash|sh|zsh|dash)", re.IGNORECASE),
]

# Allowed commands that shadow blocked bases (e.g. "chmod" is blocked but
# we allow it within the user's work directory)
_SAFE_CHOWN_CHMOD = re.compile(
    r"^(?:chown|chmod)\s+.*(?:/home/|\.)", re.IGNORECASE
)


class CommandSecurityError(Exception):
    """Raised when a command is blocked by security policy."""

    def __init__(self, command: str, reason: str):
        self.command = command
        self.reason = reason
        super().__init__(f"Command blocked: {reason}")


def validate_command(command: str) -> None:
    """Validate a command against security rules.

    Raises CommandSecurityError if the command is blocked.
    """
    stripped = command.strip()
    if not stripped:
        return

    # Parse the first word (the base command)
    # Handle pipes, semicolons, &&, || — check each segment
    segments = re.split(r"\s*[;|&]+\s*", stripped)

    for segment in segments:
        segment = segment.strip()
        if not segment:
            continue

        # Get the base command (first word, strip any path prefix)
        parts = segment.split()
        base_cmd = parts[0].split("/")[-1] if parts else ""

        # Check exact block list
        if base_cmd in _BLOCKED_EXACT:
            # Allow chmod/chown on user directories
            if base_cmd in ("chown", "chmod") and _SAFE_CHOWN_CHMOD.match(segment):
                continue
            logger.warning(
                "Blocked command '%s' (base=%s)", command, base_cmd
            )
            raise CommandSecurityError(
                command,
                f"Command '{base_cmd}' is not permitted in the sandbox terminal",
            )

    # Check pattern-based rules against the full command
    for pattern in _BLOCKED_PATTERNS:
        if pattern.search(stripped):
            logger.warning(
                "Blocked command '%s' (pattern=%s)", command, pattern.pattern
            )
            raise CommandSecurityError(
                command,
                "This command pattern is not permitted in the sandbox terminal",
            )
