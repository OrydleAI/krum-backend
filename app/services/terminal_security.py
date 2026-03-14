"""Terminal command security filtering.

Validates commands before execution in sandbox terminals.
Prevents sandbox escape, privilege escalation, and resource abuse.

This module implements the security filter layer described in the
Sandbox Terminal spec (section: Security). Rules are absolute —
they are not guidelines and do not have exceptions.
"""

import re
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Blocked command patterns
# ---------------------------------------------------------------------------

# Commands that could allow sandbox escape or privilege escalation
_BLOCKED_EXACT: set[str] = {
    # Privilege escalation
    "sudo",
    "su",
    "doas",
    "pkexec",
    "runuser",
    # Namespace / container ops
    "chroot",
    "nsenter",
    "unshare",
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
    # Filesystem / block device
    "mount",
    "umount",
    "fdisk",
    "mkfs",
    "dd",
    # Permission manipulation
    "chown",
    "chattr",
    "setcap",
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
    # Network policy
    "iptables",
    "ip6tables",
    "nftables",
    "nft",
    "tc",
    "brctl",
    "ufw",
    "firewall-cmd",
    # Scheduled execution (persistence)
    "systemd",
    "crontab",
    "at",
}

# Patterns that indicate an attempt to break out or abuse
_BLOCKED_PATTERNS: list[re.Pattern[str]] = [
    # Writing to /etc, /proc, /sys, /dev
    re.compile(r">\s*/(?:etc|proc|sys|dev)/", re.IGNORECASE),
    # Reading system files
    re.compile(r"(?:cat|less|head|tail|more|strings|xxd)\s+/etc/(?:passwd|shadow)", re.IGNORECASE),
    re.compile(r"/proc/\d+/(?:mem|maps)", re.IGNORECASE),
    re.compile(r"/proc/sysrq-trigger", re.IGNORECASE),
    re.compile(r"(?:cat|less|head|tail|more|strings|xxd)\s+/sys/", re.IGNORECASE),
    # Accessing host filesystem via /proc escape paths
    re.compile(r"/proc/\d+/root", re.IGNORECASE),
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
    # --- NEW: spec-aligned patterns ---
    # Internal network access (RFC 1918 + link-local + cloud metadata)
    re.compile(
        r"(?:curl|wget|fetch|nc|ncat|socat)\s+.*"
        r"(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
        r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
        r"|192\.168\.\d{1,3}\.\d{1,3}"
        r"|169\.254\.\d{1,3}\.\d{1,3})",
        re.IGNORECASE,
    ),
    # Cloud metadata endpoint (AWS, GCP, Azure)
    re.compile(r"169\.254\.169\.254", re.IGNORECASE),
    # Network policy routing changes
    re.compile(r"\bip\s+route\b", re.IGNORECASE),
    # Encoding bypass: base64 piped to execution
    re.compile(r"base64\s+.*\|\s*(?:bash|sh|zsh|dash|python|perl|ruby|node)", re.IGNORECASE),
    re.compile(r"echo\s+.*\|\s*base64\s+.*\|\s*(?:bash|sh)", re.IGNORECASE),
    # Exfil pattern: encoded payload piped to network tools
    re.compile(r"base64\s+.*\|\s*(?:curl|wget)\b", re.IGNORECASE),
    # Hex-decode + execute
    re.compile(r"xxd\s+-r.*\|\s*(?:bash|sh|zsh)", re.IGNORECASE),
    # Permission escalation patterns
    re.compile(r"\bchmod\b(?:\s+-[^\s]+)*\s+777\b", re.IGNORECASE),
    re.compile(r"\bchmod\b(?:\s+-[^\s]+)*\s+a\+w\b", re.IGNORECASE),
    re.compile(r"\bchmod\b(?:\s+-[^\s]+)*\s+(?:u\+s|g\+s|o\+s|[0-7]{4})\b", re.IGNORECASE),
    # SSH / SCP to external hosts (blocked unless user configured SSH key)
    re.compile(r"\bssh\s+", re.IGNORECASE),
    re.compile(r"\bscp\s+", re.IGNORECASE),
    # rm -rf / (or any path at root level that's destructive)
    re.compile(r"rm\s+.*-[rR].*\s+/(?:\s|$)", re.IGNORECASE),
    re.compile(r"rm\s+-rf\s+/", re.IGNORECASE),
    # rm -r* on absolute paths outside workspace root
    re.compile(r"rm\s+.*-[rR].*\s+/(?!home/krum(?:/|$))", re.IGNORECASE),
    # dd targeting /dev/* devices
    re.compile(r"\bdd\b.*(?:if|of)=/dev/", re.IGNORECASE),
    # Explicit sensitive file reads outside workspace
    re.compile(r"\s/etc/(?:passwd|shadow)\b", re.IGNORECASE),
    re.compile(r"\s/sys/", re.IGNORECASE),
]

# ---------------------------------------------------------------------------
# Secret redaction — applied to command OUTPUT
# ---------------------------------------------------------------------------

_SENSITIVE_ENV_PATTERN = re.compile(
    r"((?:SECRET|TOKEN|KEY|PASSWORD|AUTH|CREDENTIAL|PRIVATE)[A-Z_]*\s*=\s*)"
    r"([^\s;\"']+|\"[^\"]*\"|'[^']*')",
    re.IGNORECASE,
)


def redact_secrets(text: str) -> str:
    """Redact values of sensitive environment variables in output text.

    Matches patterns like SECRET_KEY=abc123 or OPENAI_API_KEY="sk-xxx"
    and replaces the value with [REDACTED].
    """
    return _SENSITIVE_ENV_PATTERN.sub(r"\1[REDACTED]", text)


# ---------------------------------------------------------------------------
# Security events (structured audit)
# ---------------------------------------------------------------------------

@dataclass
class SecurityEvent:
    """Structured security event for audit logging."""

    event_type: str  # "blocked_command" | "blocked_pattern" | "rate_limited"
    input_summary: str  # max 10 words
    rule_matched: str
    action: str = "refused"
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    session_id: Optional[str] = None
    user_id: Optional[int] = None

    def to_dict(self) -> dict:
        return {
            "type": self.event_type,
            "input_summary": self.input_summary,
            "rule_matched": self.rule_matched,
            "action": self.action,
            "timestamp": self.timestamp.isoformat(),
            "session_id": self.session_id,
            "user_id": self.user_id,
        }


# ---------------------------------------------------------------------------
# Command validation
# ---------------------------------------------------------------------------

class CommandSecurityError(Exception):
    """Raised when a command is blocked by security policy."""

    def __init__(self, command: str, reason: str, event: Optional[SecurityEvent] = None):
        self.command = command
        self.reason = reason
        self.event = event
        super().__init__(f"Command blocked: {reason}")


def validate_command(
    command: str,
    session_id: Optional[str] = None,
    user_id: Optional[int] = None,
) -> None:
    """Validate a command against security rules.

    Raises CommandSecurityError if the command is blocked.
    """
    stripped = command.strip()
    if not stripped:
        return

    # Parse the first word (the base command)
    # Handle pipes, semicolons, && || — check each segment
    segments = re.split(r"\s*[;&|]+\s*", stripped)

    for segment in segments:
        segment = segment.strip()
        if not segment:
            continue

        # Get the base command (first word, strip any path prefix)
        parts = segment.split()
        base_cmd = parts[0].split("/")[-1] if parts else ""

        # Check exact block list
        if base_cmd in _BLOCKED_EXACT:
            event = SecurityEvent(
                event_type="blocked_command",
                input_summary=" ".join(stripped.split()[:10]),
                rule_matched=f"blocked_exact:{base_cmd}",
                session_id=session_id,
                user_id=user_id,
            )
            logger.warning(
                "Blocked command '%s' (base=%s) [SECURITY_EVENT] %s",
                command,
                base_cmd,
                event.to_dict(),
            )
            raise CommandSecurityError(
                command,
                f"Command '{base_cmd}' is not permitted in the sandbox terminal",
                event=event,
            )

    # Check pattern-based rules against the full command
    for pattern in _BLOCKED_PATTERNS:
        if pattern.search(stripped):
            event = SecurityEvent(
                event_type="blocked_pattern",
                input_summary=" ".join(stripped.split()[:10]),
                rule_matched=f"pattern:{pattern.pattern[:60]}",
                session_id=session_id,
                user_id=user_id,
            )
            logger.warning(
                "Blocked command '%s' (pattern=%s) [SECURITY_EVENT] %s",
                command,
                pattern.pattern,
                event.to_dict(),
            )
            raise CommandSecurityError(
                command,
                "This command pattern is not permitted in the sandbox terminal",
                event=event,
            )
