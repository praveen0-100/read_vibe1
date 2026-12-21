"""Password policy: long enough, not a known-bad choice, not about the account holder, and not in a public breach.

Length matters most, so a long passphrase is accepted without symbol rules. The breach check uses the Have I Been Pwned range API
(k-anonymity): only the first five characters of the password's SHA-1 leave the server, never the password or its full hash.
If that service cannot be reached the check is skipped, so sign-up never depends on a third party being up.
"""
from __future__ import annotations

import hashlib
import re

import httpx

from ..config import get_settings

# The most common passwords that also satisfy a length-10 rule, plus app-specific guesses. The breach lookup covers the long tail.
_COMMON = set("""
1234567890 0123456789 12345678910 1234567891 123456789a 1q2w3e4r5t 1qaz2wsx3e 1q2w3e4r5t6y 1qazxsw2 qwertyuiop qwertyuiop1 qwerty1234 qwerty12345
qwerty123456 qwertyuiop123 asdfghjkl1 asdfghjkl123 zxcvbnm123 password1 password12 password123 password1234 password12345 password123456
passw0rd123 p@ssw0rd123 p@ssword123 letmein123 letmein1234 welcome123 welcome1234 welcome12345 admin12345 admin123456 administrator1 iloveyou123
iloveyou12 iloveyou1234 monkey1234 dragon1234 football123 baseball123 superman123 sunshine123 princess123 trustno1234 changeme123 changeme1234
abc123456 abcd123456 abcd1234567 abcdefghij abcdefghi1 1111111111 0000000000 1234512345 9876543210 0987654321 1029384756 password00 password01
readvibe123 readvibe1234 readvibe12345 readvibe2024 readvibe2025 readvibe2026 readvibe@123 readvibe1 reader1234 reader12345 books12345 bookworm123
student123 student1234 research123 research1234 testing123 testing1234 test123456 test1234567 default123 secret1234 secret12345 secretpass1
mypassword1 mypassword12 mypassword123 myp@ssw0rd1 qazwsxedc1 qazwsxedcrfv zaq12wsxcde zaq1zaq1zaq1
""".split())
_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "abcdefghijklmnopqrstuvwxyz")


def _sequential(pw: str) -> bool:
    """True when nearly the whole password is one run along a keyboard row, the alphabet or the digits (forwards or backwards)."""
    low = re.sub(r"[^a-z0-9]", "", pw.lower())
    if len(low) < 6:
        return False
    for row in _KEYBOARD_ROWS:
        for seq in (row, row[::-1]):
            best = 0
            for i in range(len(low)):
                j = i + 4
                while j <= len(low) and low[i:j] in seq:
                    best = max(best, j - i)
                    j += 1
            if best >= 0.8 * len(low):
                return True
    return False


def problems(password: str, email: str = "", name: str = "") -> list[str]:
    """Why this password is not acceptable (empty when it is). Messages are written for the person typing it."""
    s = get_settings()
    out: list[str] = []
    if len(password) < s.password_min_length:
        out.append(f"Use at least {s.password_min_length} characters. A few random words in a row works well.")
    if len(password) > 128:
        out.append("Use at most 128 characters.")
    low = password.lower()
    if low in _COMMON or re.sub(r"[^a-z0-9]", "", low) in _COMMON:
        out.append("That password is on lists attackers try first. Choose something less predictable.")
    if len(set(low)) <= 3 and len(password) >= 4:
        out.append("That password repeats too few different characters.")
    if _sequential(password):
        out.append("Avoid keyboard or alphabet runs like “qwerty” or “abcdef”.")
    local = email.split("@")[0].lower() if email else ""
    if len(local) >= 4 and local in low:
        out.append("Don’t include your email address in your password.")
    for part in re.split(r"\W+", name.lower()):
        if len(part) >= 4 and part in low and len(password) < 16:
            out.append("Don’t build your password from your name.")
            break
    if len(password) < 16 and len(password) >= s.password_min_length:
        classes = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
        if classes < 2:
            out.append("Mix in capitals, numbers or symbols, or make it 16+ characters long.")
    return out


def breach_count(password: str) -> int:
    """How many times this password appears in known breaches (0 when unknown or the service is unreachable)."""
    s = get_settings()
    if not s.password_breach_check or not s.research_online:
        return 0
    digest = hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    try:
        r = httpx.get(f"https://api.pwnedpasswords.com/range/{prefix}", headers={"Add-Padding": "true", "User-Agent": "ReadVibe-password-check"}, timeout=2.5)
        if r.status_code != 200:
            return 0
        for line in r.text.splitlines():
            h, _, count = line.partition(":")
            if h.strip() == suffix:
                return int(count.strip() or 0)
    except (httpx.HTTPError, ValueError):
        return 0
    return 0


def check(password: str, email: str = "", name: str = "") -> list[str]:
    """Full policy including the breach lookup. Used when a password is being chosen, never when one is merely typed to sign in."""
    out = problems(password, email, name)
    if not out:
        n = breach_count(password)
        if n:
            out.append(f"That password has appeared in {n:,} known data breaches. Choose one you have never used elsewhere.")
    return out
