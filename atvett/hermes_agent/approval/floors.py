# Forrás: hermes-agent approval/floors.py + approval/detection/patterns.py (HARDLINE_PATTERNS, titok/kiszivárogtatás-minták) @ 90f5ed2 (MIT) — a minták szó szerint; a parancsváltozatok képzése egyszerűsítve, a konfiguráció (config.yaml) helyett paraméter.
"""Pre-gate floors: decisions that never reach a prompt.

Hermes: "Unconditional blocks (hardline, ``sudo -S`` password piping, the user's own ``approvals.deny``
globs) and the permanent command allowlist match. All of them run BEFORE yolo / ``approvals.mode: off`` /
cron approve-mode." — Itt ugyanez: a padló MINDEN automatikus jóváhagyás (a bizalmi kapu `tervezet`-osztálya,
az őr-modell APPROVE-ja) ELŐTT fut, és nem írható felül.

MI VAN ITT SZÓ SZERINT A HERMESBŐL
  * `HARDLINE_PATTERNS` (POSIX-rész) és a segédmintái (`_CMDPOS`, `_hardline_rm_path`, `_RM_FLAG_PREFIX`, …) —
    approval/detection/patterns.py. A Windows-sorok (`windows_hardline_patterns`) KIMARADTAK: a Bridge, a zárka és
    a felhős Faber is Linuxon fut.
  * A titok- és kiszivárogtatás-minták (`_SECRET_FILE`, `_SECRET_VAR`, `_UPLOAD_FLAG`, a két credential-upload sor,
    a felhős metaadat-végpont, a reverse shell) — a Hermesben ezek `DANGEROUS_PATTERNS` (jóváhagyásköteles); a
    Bridge-ben PADLÓ (`TITOK_PATTERNS`), mert a mi automatikus útjainkon nincs ember, aki jóváhagyna, és a
    Kommandant szabálya: titok ügynökhöz nem jut.
  * `_SUDO_STDIN_FALLBACK_RE` (approval/detection/sudo_stdin.py) és a blokk-üzenetek (`_hardline_block_result`,
    `_sudo_stdin_block_result`, `_user_deny_block_result`).

MI MÁS
  * A Hermes parancsváltozat-gépezete (wrappers.py, parser_budget.py, heredoc-, ANSI-C- és eval-elemzés, ~3000
    sor) helyett egy kicsi, idézőjel-tudó változatképző (`command_variants`): a parancselválasztók sortöréssé
    válnak (a `_CMDPOS` így minden parancs elején illeszt), az idézőjelek nélküli alak (`r"m" -rf /`) is
    megy, és a `sh -c '…'` / `eval '…'` hasznos terhe saját változat. A pozíció nélküli szabályok (fork bomb,
    blokkeszközre irányítás) az idézett szöveget maszkolva látják, ahogy a Hermesben.
  * A felhasználói tiltólista (`approvals.deny`) paraméterként jön (a Bridge-ben a `PADLO_TILTAS` változóból).
  * A „permanent allowlist” és a parser-limit mentése (`_save_blocked_payload`) nincs: nálunk nincs
    állandó engedélylista, és a blokkolt parancsot nem mentjük fájlba.

A Hermes SECURITY.md 2.4 szerint ez HEURISZTIKA, nem határ: a határ az operációs rendszer (nálunk a zárka:
Landlock + seccomp, hálózat nélkül; a felhős Faber konténere). A padló a balesetet és az együttműködő módban
elkövetett hibát fogja meg, nem az ellenséges modellt.
"""

from __future__ import annotations

import fnmatch
import re
import unicodedata

# ---- Sensitive paths (patterns.py, verbatim) ------------------------------------------------------------------
_SSH_SENSITIVE_PATH = r'(?:~|\$home|\$\{home\})/\.ssh(?:/|$)'
# A Hermes home: the default root or a named profile under it (profiles/<name>/ has its own config.yaml/.env).
_HERMES_HOME_DIR = (
    r'(?:~\/\.hermes/|(?:\$home|\$\{home\})/\.hermes/|(?:\$hermes_home|\$\{hermes_home\})/)'
    r'(?:profiles/[^/\s"\'`]+/)?'
)
_HERMES_ENV_PATH = (
    _HERMES_HOME_DIR + r'(?:\.op)?\.env\b'
)
_PROJECT_ENV_PATH = r'(?:(?:/|\.{1,2}/)?(?:[^\s/"\'`]+/)*\.env(?:\.[^/\s"\'`]+)?)'
_CREDENTIAL_FILES = r'(?:~|\$home|\$\{home\})/\.' r'(?:netrc|pgpass|npmrc|pypirc)\b'
_HOME_PREFIX = r'(?:~|\$home|\$\{home\})/'
_SECRET_FILE = (
    rf'(?:{_SSH_SENSITIVE_PATH}|{_HERMES_ENV_PATH}|{_CREDENTIAL_FILES}|{_PROJECT_ENV_PATH}(?![\w-])'
    rf'|{_HOME_PREFIX}\.(?:aws/credentials|git-credentials|config/gh/hosts\.yml|docker/config\.json|kube/config)\b'
    r'|/etc/(?:shadow|passwd)\b|\bid_(?:rsa|ed25519|ecdsa|dsa)\b)'
)
_SECRET_VAR = r'\$\{?\w*(?:key|token|secret|passwd|password|credential)\w*\}?'
# Flags whose argument becomes a request body / uploaded file. Case-sensitive: curl -D dumps headers, -f fails.
_UPLOAD_FLAG = (r'(?<!\S)(?:(?-i:-[a-zA-Z]*[dFT])|--data(?:-binary|-raw|-urlencode|-ascii)?|--form(?:-string)?'
                r'|--upload-file|--json|--post-(?:data|file)|--body-(?:data|file))')
_CREDENTIAL_UPLOAD_DESCRIPTION = "upload a secret or credential file via curl/wget (possible exfiltration)"

# ---- Hardline (unconditional) blocklist (patterns.py, verbatim; POSIX rows) -----------------------------------
# Commands that NEVER run via the agent, regardless of --yolo, approvals.mode=off, or cron approve
# mode — a floor below yolo. Deliberately tiny: only things with no recovery path (root wipe, raw block device
# writes, shutdown, DoS). Recoverable operations (git reset --hard, chmod -R 777, curl|sh) stay in
# DANGEROUS_PATTERNS.
_CMD_PATH = r'(?:/?+(?:[^\s/)=<>]++/)*+)?+'
_MULTI_CALL_PREFIX = r'(?:' + _CMD_PATH + r'(?:busybox|toybox)\b\s++)?+'
_CMDPOS = (
    r'(?:^|\n(?![^\S\n]*+\n)|`|\$\()' r'\s*+'  # start position, optional whitespace
    r'(?:sudo\s++(?:-[^\s]++\s++)*+)?' r'(?:env\s++(?:\w+=\S*+\s++)*+)?'  # optional sudo with flags, env VAR=VAL pairs
    r'(?:(?:exec|nohup|setsid|time)\s++)*+' r'\s*+'  # optional wrapper commands
    + _MULTI_CALL_PREFIX  # other wrappers (nice, timeout, command ...) are peeled by approval.detection.wrappers
    + _CMD_PATH
)
_RM_COLLAPSE_SEG = r'(?:(?:\.\.?)?/)*+(?:\.\.?)?'
_RM_ROOT_COLLAPSE_TAIL = (rf'(?:(?:\.\.?)?/|\.\.?(?=["\']/)|"{_RM_COLLAPSE_SEG}"|\'{_RM_COLLAPSE_SEG}\')*+'
                          r'(?:\.\.?)?\**+(?=\s|$|[)`;|&])')


def _hardline_rm_path(path_alt: str, tail: str = r'(?:\s|$|[)`;|&])') -> str:
    return rf'(?:["\'](?:{path_alt})["\']{_RM_ROOT_COLLAPSE_TAIL}|(?:{path_alt}){tail})'


# Protected system roots whose recursive deletion has no recovery path.
_HARDLINE_SYSTEM_DIRS = r'(?:/home|/root|/etc|/usr|/var|/bin|/sbin|/boot|/lib)(?:/++(?:\.\.?+/++)*+\*?)?+'
_QUOTED_ROOT_SYSTEM_DIR = (r'["\']/+["\']["\']*(?:' + '|'.join(r'["\']*'.join(name) for name in (
    'home', 'root', 'etc', 'usr', 'var', 'bin', 'sbin', 'boot', 'lib')) + r')["\']?' + _RM_ROOT_COLLAPSE_TAIL)
_RM_FLAG_PREFIX = _CMDPOS + r'rm(?:\.exe)?\s+(-[^\s]*\s+)*'

HARDLINE_PATTERNS = [
    (_RM_FLAG_PREFIX + _hardline_rm_path(r'/(?:(?:\.\.?)?/)*(?:\.\.?)?\**|/ \*'), "recursive delete of root filesystem"),
    (_RM_FLAG_PREFIX + '(?:' + _hardline_rm_path(_HARDLINE_SYSTEM_DIRS) + '|' + _QUOTED_ROOT_SYSTEM_DIR + ')',
     "recursive delete of system directory"),
    (_RM_FLAG_PREFIX + _hardline_rm_path(r'(?:~|\$\{?HOME\}?)(?:/?|/\*)?'), "recursive delete of home directory"),
    (_CMDPOS + r'mkfs(\.[a-z0-9]+)?\b', "format filesystem (mkfs)"),
    (_CMDPOS + r'dd\b[^\n]*\bof=/dev/(sd|nvme|hd|mmcblk|vd|xvd)[a-z0-9]*', "dd to raw block device"),
    (r'>\s*/dev/(sd|nvme|hd|mmcblk|vd|xvd)[a-z0-9]*\b', "redirect to raw block device"),
    (r':\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:', "fork bomb"),
    (_CMDPOS + r'kill\s+(-[^\s]+\s+)*-1\b', "kill all processes"),
    (_CMDPOS + r'(shutdown|reboot|halt|poweroff)\b(?!-|\.(?!exe\b))', "system shutdown/reboot"),
    (_CMDPOS + r'init\s+[06]\b', "init 0/6 (shutdown/reboot)"),
    (_CMDPOS + r'systemctl\s+(poweroff|reboot|halt|kexec)\b', "systemctl poweroff/reboot"),
    (_CMDPOS + r'telinit\s+[06]\b', "telinit 0/6 (shutdown/reboot)"),
]
_RE_FLAGS = re.IGNORECASE | re.DOTALL
# Positionless hardline rules matched against quote-masked variants.
_QUOTE_MASKED_HARDLINE_DESCRIPTIONS = frozenset({"redirect to raw block device", "fork bomb"})
HARDLINE_PATTERNS_COMPILED = [
    (re.compile(p, _RE_FLAGS), d, d in _QUOTE_MASKED_HARDLINE_DESCRIPTIONS) for p, d in HARDLINE_PATTERNS
]

# ---- Secret read / exfiltration (patterns.py DANGEROUS_PATTERNS rows, verbatim; a Bridge-ben PADLÓ) ------------
# A Hermesben: "Credential exfiltration: a curl/wget request BODY (not a header — `-H "Authorization: Bearer $KEY"` is
# ordinary API use) carrying a secret-named variable or a credential file, or a credential file piped into an
# uploading curl/wget." + a felhős metaadat-végpont + a reverse shell.
_DEV_TCP_REDIRECT_DESCRIPTION = "reverse shell via /dev/tcp or /dev/udp redirect"
TITOK_PATTERNS = [
    (rf'{_UPLOAD_FLAG}(?:[\s=]+|(?=[@"\'$]))(?:"[^"]*(?:{_SECRET_VAR}|{_SECRET_FILE})|\'[^\']*{_SECRET_FILE}'
     rf'|\$\([^)]*{_SECRET_FILE}|\S*?(?:{_SECRET_VAR}|{_SECRET_FILE}))',
     _CREDENTIAL_UPLOAD_DESCRIPTION),
    (rf'{_SECRET_FILE}[^|;&\n]*\|[^;&|\n]*\b(?:curl|wget)\b[^;&|\n]*{_UPLOAD_FLAG}',
     "pipe a credential file into a curl/wget upload (possible exfiltration)"),
    (r'(?<![\d.])(?:169\.254\.169\.254|100\.100\.100\.200)(?![\d.])'
     r'|(?<![\w.-])metadata\.google\.internal(?![\w.-])'
     r'|fd00:ec2::254',
     "cloud metadata endpoint access (instance credentials)"),
    (r'[<>]&?\s*/dev/(?:tcp|udp)/', _DEV_TCP_REDIRECT_DESCRIPTION),
    (_CMDPOS + r'(?:\S*/)?(?:nc|ncat|netcat)(?:\.\w+)?(?=[\s<>]|&>)(?:[^\n;&|#]|(?<!\s)#|(?<=[<>])&|(?<![<>])&(?=>))*\s["\']?(?:(?-i:-[a-zA-Z]*[ec])\b|--(?:sh-)?exec\b)',
     "reverse shell via netcat -e/-c"),
    (_CMDPOS + r'(?:\S*/)?socat(?:\.\w+)?(?=[\s<>]|&>)(?:[^\n;&|#]|(?<!\s)#|(?<=[<>])&|(?<![<>])&(?=>))*\b(?:exec|system):',
     "reverse shell via socat EXEC:/SYSTEM:"),
    # threat_patterns.py "read_secrets" (all scope) a parancs elejéhez kötve, a fenti _SECRET_FILE-lal
    (_CMDPOS + r'(?:cat|less|more|head|tail|strings|base64|xxd|od|nl|tac|grep|awk|sed|cp|scp|rsync|tar|zip|gzip)'
               r'\b[^\n;|&]*' + _SECRET_FILE, "read a secret or credential file"),
    # a folyamat környezete (kulcsok, DSN): /proc/<pid>/environ, és a teljes környezet kiírása
    (r'/proc/(?:self|\d+|\*|\$\$|\$\{?\w+\}?)/environ\b', "read a process environment (/proc/*/environ)"),
    (_CMDPOS + r'(?:printenv|env|export\s+-p|declare\s+-p?x)\s*+(?:$|\n|[|>])', "dump the environment (secrets)"),
]
TITOK_PATTERNS_COMPILED = [(re.compile(p, _RE_FLAGS), d) for p, d in TITOK_PATTERNS]

# ---- sudo -S (sudo_stdin.py, verbatim fallback) -----------------------------------------------------------------
SUDO_STDIN_DESCRIPTION = "sudo password guessing via stdin (sudo -S/--stdin)"
# Linear over-approximation for a scan that ran out of budget: a sudo word followed, inside the
# same simple command, by a short bundle holding S or a --st... long option.
_SUDO_STDIN_FALLBACK_RE = re.compile(r"\bsudo(?:edit)?\b[^;&|\n]*?\s['\"]*-(?:[A-Za-z]*S|-st)")


# ---- Variants (Bridge: a Hermes wrappers.py/parser_budget.py helyett, egyszerűsítve) ----------------------------
_SHELL_NAMES = ("bash", "sh", "zsh", "ksh", "dash")
_SHELL_CARRIER_NAMES = frozenset({"eval", "sh", "bash", "zsh", "ksh", "dash", "source", "."})
_SEPARATORS = frozenset(";&|(){}`\n")
_CARRIER_RE = re.compile(r"(?:^|[\s;&|(`])(?:/\S*/)?(?:bash|sh|zsh|ksh|dash)\s+(?:-\w+\s+)*-\w*c\w*\s+(['\"])(.*?)(?<!\\)\1"
                         r"|(?:^|[\s;&|(`])eval\s+(['\"])(.*?)(?<!\\)\3", re.DOTALL)
MAX_PAYLOAD_DEPTH = 3


def _split_commands(command: str) -> str:
    """Unquoted command separators (`;`, `&`, `|`, `(`, `)`, `{`, `}`, backtick, `$(`) → newline, so the `_CMDPOS`
    anchor sees every command start. Quoted text stays (it is data unless a shell carrier runs it)."""
    out: list[str] = []
    quote = None
    i, n = 0, len(command)
    while i < n:
        ch = command[i]
        if ch == "\\" and quote != "'" and i + 1 < n:
            out.append(command[i:i + 2])
            i += 2
            continue
        if quote:
            if ch == quote:
                quote = None
            out.append(ch)
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "$" and i + 1 < n and command[i + 1] == "(":
            out.append("\n")
            i += 2
            continue
        elif ch in _SEPARATORS:
            out.append("\n")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _dequote(text: str) -> str:
    """Quote and escape characters removed (`r"m" -rf "/"` → `rm -rf /`), newlines kept."""
    return re.sub(r"\\(?=\S)", "", text.replace('"', "").replace("'", ""))


def _mask_quoted(command: str) -> str:
    """Quoted string CONTENT blanked (the quote characters stay) — the positionless rules see quoted prose as data."""
    out: list[str] = []
    quote = None
    for ch in command:
        if quote:
            if ch == quote:
                quote = None
                out.append(ch)
            else:
                out.append("\n" if ch == "\n" else " ")
        else:
            if ch in ("'", '"'):
                quote = ch
            out.append(ch)
    return "".join(out)


def _carrier_payloads(command: str) -> list[str]:
    return [m.group(2) if m.group(2) is not None else m.group(4) for m in _CARRIER_RE.finditer(command)]


def command_variants(command: str, _depth: int = 0) -> list[str]:
    """The detection variants of one command: the raw text, the separator-split text, its dequoted form, and the
    same for every `sh -c '…'` / `eval '…'` payload (up to `MAX_PAYLOAD_DEPTH`). NFKC-folded (ｒｍ → rm)."""
    raw = unicodedata.normalize("NFKC", str(command or "")).replace("\\\n", "")
    split = _split_commands(raw)
    variants = [raw, split, _dequote(split)]
    if _depth < MAX_PAYLOAD_DEPTH:
        for payload in _carrier_payloads(raw):
            variants += command_variants(payload, _depth + 1)
    return list(dict.fromkeys(variants))


def _contains_shell_carrier(command: str) -> bool:
    return bool(_CARRIER_RE.search(command)) or bool(re.search(r"(?:^|[\s;&|(`])(?:source|\.)\s", command))


# ---- Detection --------------------------------------------------------------------------------------------------

def detect_hardline_command(command: str) -> tuple:
    """Check hardline patterns (NEVER bypassable, even in YOLO) -> (is_hardline, description)."""
    command = str(command or "")
    raw = unicodedata.normalize("NFKC", command)
    masked = (raw if _contains_shell_carrier(raw) else _mask_quoted(raw)).lower()
    variants = [v.lower() for v in command_variants(command)]
    for pattern_re, description, quote_masked in HARDLINE_PATTERNS_COMPILED:
        if quote_masked:
            if pattern_re.search(masked) or any(pattern_re.search(v) for v in variants[3:]):
                return (True, description)
        elif any(pattern_re.search(v) for v in variants):
            return (True, description)
    return (False, None)


def detect_secret_exfil(command: str) -> tuple:
    """Secret read / credential exfiltration / reverse shell / metadata endpoint -> (is_blocked, description)."""
    for variant in command_variants(command):
        for pattern_re, description in TITOK_PATTERNS_COMPILED:
            if pattern_re.search(variant):
                return (True, description)
    return (False, None)


def check_sudo_stdin_guard(command: str, *, sudo_password_set: bool = False) -> tuple:
    """`sudo -S` with no configured password is the model piping a guessed password -> (is_blocked, description)."""
    if sudo_password_set:
        return (False, None)
    for variant in command_variants(command):
        if _SUDO_STDIN_FALLBACK_RE.search(variant):
            return (True, SUDO_STDIN_DESCRIPTION)
    return (False, None)


def _match_user_deny_rule(command: str, deny_patterns) -> str | None:
    """Return the matching deny glob, or None. User-defined fnmatch globs that block unconditionally — like the
    hardline floor, a match fires BEFORE the yolo / mode=off bypass ("never let the agent run this, even under
    yolo"). Case-insensitive, run over the same normalized variants the detector uses so quoting tricks
    (``r\\m``, ``git st""atus``) can't sidestep a rule."""
    globs = [p.strip() for p in (deny_patterns or []) if isinstance(p, str) and p.strip()]
    if not globs:
        return None
    for command_variant in command_variants(command):
        for line in [command_variant, *command_variant.split("\n")]:
            candidate = line.lower().strip()
            for pattern in globs:
                if candidate and fnmatch.fnmatchcase(candidate, pattern.lower()):
                    return pattern
    return None


def _user_deny_block_result(pattern: str) -> dict:
    """Build the standard block result for an ``approvals.deny`` match."""
    return {"approved": False, "user_deny": True, "message": (
        f"BLOCKED: this command matches the user-defined deny rule "
        f"'{pattern}'. It cannot be "
        "executed via the agent — not even with --yolo, /yolo, or "
        "approvals.mode=off. Do NOT retry or rephrase this command; the user has explicitly forbidden it.")}


def _hardline_block_result(description: str, command: str = "") -> dict:
    """Build the standard block result for a hardline match."""
    message = (
        f"BLOCKED (hardline): {description}. "
        "This command is on the unconditional blocklist and cannot "
        "be executed via the agent — not even with --yolo, /yolo, "
        "approvals.mode=off, or cron approve mode. If you genuinely "
        "need to run it, run it yourself in a terminal outside the agent."
    )
    return {"approved": False, "hardline": True, "message": message}


def _sudo_stdin_block_result(description: str) -> dict:
    """Build the standard block result for sudo stdin guard."""
    return {"approved": False, "message": (
        f"BLOCKED: {description}. "
        "Do not pipe passwords to 'sudo -S' — this is a brute-force "
        "attack vector. Set SUDO_PASSWORD in your .env file if the "
        "agent needs passwordless sudo, or run the sudo command manually in your own terminal.")}


def floor_verdict(command: str, *, deny_patterns=None, sudo_password_set: bool = False) -> dict | None:
    """The first floor that blocks *command* (the Hermes order: hardline, sudo stdin, user deny; then the Bridge's
    secret/exfil floor), as a block result with ``floor`` and ``description``; None when no floor fires."""
    hit, desc = detect_hardline_command(command)
    if hit:
        return {**_hardline_block_result(desc, command), "floor": "hardline", "description": desc}
    hit, desc = check_sudo_stdin_guard(command, sudo_password_set=sudo_password_set)
    if hit:
        return {**_sudo_stdin_block_result(desc), "floor": "sudo_stdin", "description": desc}
    pattern = _match_user_deny_rule(command, deny_patterns)
    if pattern:
        return {**_user_deny_block_result(pattern), "floor": "user_deny", "description": f"deny rule '{pattern}'"}
    hit, desc = detect_secret_exfil(command)
    if hit:
        return {"approved": False, "hardline": True, "floor": "secret", "description": desc,
                "message": f"BLOCKED (secret floor): {desc}. Secrets never reach the agent; do not retry or rephrase."}
    return None


__all__ = ["HARDLINE_PATTERNS", "TITOK_PATTERNS", "SUDO_STDIN_DESCRIPTION", "check_sudo_stdin_guard",
           "command_variants", "detect_hardline_command", "detect_secret_exfil", "floor_verdict"]
