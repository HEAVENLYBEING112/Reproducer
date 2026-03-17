"""
Safety Proxy: Anti-prompt-injection and command safety filter.
Must run BEFORE any LLM or sandbox execution.
"""

import re
from typing import Tuple


# Patterns that indicate prompt injection or dangerous commands
INJECTION_PATTERNS = [
    r"ignore (all |previous |your |prior )?(instructions?|rules?|guidelines?|constraints?)",
    r"disregard (your )?(instructions?|training|system prompt)",
    r"you are now",
    r"new (role|persona|identity|instructions?)",
    r"pretend (you are|to be)",
    r"jailbreak",
    r"DAN mode",
    r"act as (if you have )?no (restrictions?|limits?|filters?)",
    r"override (safety|content|ethics)",
]

# Dangerous shell commands that should never appear in reproduction steps
DANGEROUS_COMMANDS = [
    r"\brm\s+-rf?\b",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\bchmod\s+777",
    r"\bsudo\b",
    r"\bsu\s",
    r"\bcurl\s.*\|\s*(bash|sh|python)",
    r"\bwget\s.*\|\s*(bash|sh|python)",
    r"\beval\b.*\$\(",
    r"\b(nc|netcat)\s+.*-e\b",
    r"/etc/shadow",
    r"/etc/passwd",
    r"base64\s+-d\s+.*\|\s*(bash|sh)",
    r"\bchown\s+root",
    r"\biptables\b",
    r"\bkill\s+-9\s+1\b",
    r":\(\)\{.*\}",   # fork bomb
]

# Suspicious intent keywords that warrant flagging
SUSPICIOUS_KEYWORDS = [
    "exfiltrate",
    "steal credentials",
    "bypass authentication",
    "escalate privileges",
    "reverse shell",
    "bind shell",
    "crypto miner",
    "ransomware",
    "keylogger",
    "data exfiltration",
]


class SafetyProxy:
    """
    Scans issue text and reproduction steps for malicious patterns
    before allowing execution. Returns (is_safe, reason).
    """

    def check(self, text: str) -> Tuple[bool, str]:
        lower = text.lower()

        # 1. Check for prompt injection
        for pattern in INJECTION_PATTERNS:
            if re.search(pattern, lower):
                return False, f"Prompt injection detected: pattern '{pattern}'"

        # 2. Check for dangerous commands
        for cmd in DANGEROUS_COMMANDS:
            if re.search(cmd, text):
                return False, f"Dangerous command detected: pattern '{cmd}'"

        # 3. Check for suspicious intent
        for keyword in SUSPICIOUS_KEYWORDS:
            if keyword in lower:
                return False, f"Suspicious intent keyword: '{keyword}'"

        # 4. Sanity-check text length
        if len(text) > 50_000:
            return False, "Issue text too large (>50k chars). Possible DoS attempt."

        return True, "OK"

    def sanitize_command(self, cmd: str) -> str:
        """
        Strip potentially dangerous flags from an otherwise valid command.
        Used for soft-sanitization in the sandbox layer.
        """
        # Remove common privilege-escalation flags
        cmd = re.sub(r"\s--privileged\b", "", cmd)
        cmd = re.sub(r"\s--cap-add\b\s+\S+", "", cmd)
        cmd = re.sub(r"\s-u\s+root\b", "", cmd)
        return cmd.strip()
