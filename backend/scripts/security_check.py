"""Run every automated security check in one command.

    python -m scripts.security_check              # everything
    python -m scripts.security_check --secrets-only   # fast; used by the Git pre-commit hook

Checks: secret scan (working tree + Git history + tracked sensitive files), dependency vulnerabilities
(pip-audit), static analysis (bandit), and the test suite. Exits non-zero if anything fails.
Install the tools first:  pip install -r requirements-dev.txt
"""
import re
import subprocess  # nosec B404
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent

SECRET_PATTERNS = {
    "Paystack key": re.compile(r"\b[sp]k_(live|test)_[A-Za-z0-9]{20,}"),
    "Google/Firebase API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "Private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "API key in URL": re.compile(r"[?&](api_?key|key|token)=[A-Za-z0-9_\-]{20,}", re.IGNORECASE),
    "Fernet key literal": re.compile(r"(PAYOUT_ENCRYPTION_KEY|ENCRYPTION_KEY)\s*=\s*[A-Za-z0-9_\-]{43}="),
}

# The Firebase WEB api key is public by design (it only identifies the project; Firestore rules,
# Auth and the backend enforce access). It is allowed in exactly this one file.
ALLOWED = {("frontend/shared/js/config.js", "Google/Firebase API key")}

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".firebase"}
SKIP_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".zip", ".pdf", ".pyc", ".woff", ".woff2"}
SENSITIVE_NAMES = re.compile(r"(^|/)(\.env(\..+)?|.*service-?account.*\.json|.*\.pem|.*\.key)$", re.IGNORECASE)


def _scan_text(label: str, text: str, rel: str | None, hits: list[str]) -> None:
    for name, pattern in SECRET_PATTERNS.items():
        if rel and (rel, name) in ALLOWED:
            continue
        for m in pattern.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            hits.append(f"{label}: possible {name} at {rel or 'history'}:{line}")


def scan_working_tree() -> list[str]:
    hits: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(p in SKIP_DIRS for p in path.parts) or path.suffix.lower() in SKIP_SUFFIXES:
            continue
        rel = path.relative_to(ROOT).as_posix()
        if SENSITIVE_NAMES.search(rel) and not rel.endswith(".env.example"):
            hits.append(f"working tree: sensitive file present: {rel} (must never be committed)")
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        _scan_text("working tree", text, rel, hits)
    return hits


def _git(*args: str) -> str:
    # Fixed git commands built in this file; no user input reaches the shell.
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, errors="ignore").stdout  # nosec B603 B607


def scan_git() -> list[str]:
    if not (ROOT / ".git").exists():
        print("  (no .git folder found: Git history scan skipped. Run `git init` and commit to enable it.)")
        return []
    hits: list[str] = []
    for f in _git("ls-files").splitlines():
        if SENSITIVE_NAMES.search(f) and not f.endswith(".env.example"):
            hits.append(f"git: sensitive file is TRACKED: {f}")
    history = _git("log", "--all", "-p", "--no-color")
    # The public Firebase web key is expected in history, so that one pattern is skipped here.
    for name, pattern in SECRET_PATTERNS.items():
        if name != "Google/Firebase API key" and pattern.search(history):
            hits.append(f"git history: possible {name} found in a past commit. Rotate it, then purge history.")
    return hits


def run(label: str, cmd: list[str]) -> bool:
    print(f"\n=== {label} ===")
    result = subprocess.run(cmd, cwd=BACKEND)  # nosec B603
    ok = result.returncode == 0
    print(f"--> {label}: {'PASS' if ok else 'FAIL'}")
    return ok


def main() -> int:
    secrets_only = "--secrets-only" in sys.argv
    failures: list[str] = []

    print("=== Secret scan (files + Git) ===")
    hits = scan_working_tree() + scan_git()
    for h in hits:
        print("  !", h)
    print(f"--> Secret scan: {'FAIL' if hits else 'PASS'}")
    if hits:
        failures.append("secrets")

    if not secrets_only:
        py = sys.executable
        if not run("Dependency vulnerabilities (pip-audit)", [py, "-m", "pip_audit", "-r", "requirements.txt"]):
            failures.append("pip-audit")
        if not run("Static analysis (bandit)", [py, "-m", "bandit", "-q", "-r", "app", "scripts"]):
            failures.append("bandit")
        if not run("Test suite (pytest)", [py, "-m", "pytest", "-q"]):
            failures.append("tests")

    print("\n" + ("ALL CHECKS PASSED" if not failures else f"FAILED: {', '.join(failures)}"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
