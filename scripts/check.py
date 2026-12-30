"""Uptime and health checks for the operator's public sites.

Runs on GitHub Actions: `check.py` (everything) every 30 minutes, `check.py quick` (RentMate only) every 5 minutes.
These are requested times - GitHub starts scheduled runs late and skips many of them. Any failed check makes the job fail, and GitHub then
emails the repository owner. Standard library only - nothing to install, nothing to keep updated.

Checks
  RentMate (https://rentmate-kr.duckdns.org)
    - home page answers 200 and is the RentMate page
    - Google and Kakao login are both configured on the server (keys present)
    - robots.txt answers 200
    - TLS certificate is valid for at least 14 more days (Caddy renews automatically; this catches a stuck renewal)
    - the nightly backup succeeded within the last 26 hours and the latest run did not fail (full check only)
  Market brief (https://market-brief-4ns.pages.dev)
    - home page and data/latest.json answer 200
    - the latest briefing is at most 4 days old (briefings run Tue-Sat KST, so Sat -> Tue is 3 days)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

TIMEOUT = 20
MAX_BYTES = 3_000_000          # [SECURE] Read cap - a broken or hostile response cannot exhaust memory
RETRY_DELAY = 20               # one retry after a pause, so a single network blip does not send an alert
CERT_MIN_DAYS = 14
BRIEF_MAX_AGE_DAYS = 4
BACKUP_MAX_AGE_HOURS = 26      # nightly at 03:30 KST plus some slack
KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; uptime-monitor/1.0; +https://github.com/11pyo/uptime-monitor)"

# [SECURE] Fixed list of the operator's own public URLs - the script never takes a URL from input (SSRF)
RENTMATE = "https://rentmate-kr.duckdns.org"
RENTMATE_HOST = "rentmate-kr.duckdns.org"
BRIEF = "https://market-brief-4ns.pages.dev"


def fetch(url: str) -> tuple[int, bytes]:
    """GET with one retry on network errors. Returns (status, body). Status 0 means no response."""
    last_error = ""
    for attempt in range(2):  # [SECURE] Bounded retries - no infinite loop
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            # [SECURE] Default SSL context - certificate verification stays on
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.status, resp.read(MAX_BYTES)
        except urllib.error.HTTPError as e:
            return e.code, b""
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_error = type(e).__name__
            if attempt == 0:
                time.sleep(RETRY_DELAY)
    print(f"  network error for {url}: {last_error}", file=sys.stderr)
    return 0, b""


def cert_days_left(host: str) -> float | None:
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, 443), timeout=TIMEOUT) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                not_after = tls.getpeercert()["notAfter"]
    except (OSError, ssl.SSLError, KeyError) as e:
        print(f"  TLS check failed for {host}: {type(e).__name__}", file=sys.stderr)
        return None
    expires = dt.datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), dt.timezone.utc)
    return (expires - dt.datetime.now(dt.timezone.utc)).total_seconds() / 86400


def check_rentmate() -> list[tuple[str, bool, str]]:
    results = []
    status, body = fetch(RENTMATE + "/")
    results.append(("RentMate home", status == 200 and "렌트메이트".encode() in body, f"HTTP {status}"))

    status, body = fetch(RENTMATE + "/api/auth/providers")
    detail = f"HTTP {status}"
    ok = False
    if status == 200:
        try:
            providers = json.loads(body)
            ok = providers.get("google") is True and providers.get("kakao") is True
            detail = f"google={providers.get('google')} kakao={providers.get('kakao')}"
        except (ValueError, AttributeError):
            detail = "response is not the expected JSON"
    results.append(("RentMate login configured", ok, detail))

    status, _ = fetch(RENTMATE + "/robots.txt")
    results.append(("RentMate robots.txt", status == 200, f"HTTP {status}"))

    days = cert_days_left(RENTMATE_HOST)
    results.append(("RentMate TLS certificate", days is not None and days >= CERT_MIN_DAYS,
                    "unreachable" if days is None else f"{days:.0f} days left"))
    return results


def judge_backup(body: bytes, now: float) -> tuple[bool, str]:
    """Reads {"last_success": epoch, "last_run_ok": bool} published by the server after every backup run."""
    try:
        data = json.loads(body)
        last, run_ok = data["last_success"], data["last_run_ok"]
        if type(last) is not int or type(run_ok) is not bool:
            return False, "backup status has unexpected values"
    except (ValueError, KeyError, TypeError):
        return False, "backup status is not the expected JSON"
    hours = (now - last) / 3600
    if last <= 0 or hours < -1:
        return False, "no valid time of a good backup"
    if not run_ok:
        return False, f"latest backup run FAILED, last good one {hours:.0f} hours ago"
    return hours <= BACKUP_MAX_AGE_HOURS, f"last good backup {hours:.0f} hours ago"


def check_backup() -> list[tuple[str, bool, str]]:
    status, body = fetch(RENTMATE + "/backup-status.json")
    ok, detail = judge_backup(body, time.time()) if status == 200 else (False, f"HTTP {status}")
    return [("RentMate backup", ok, detail)]


def check_brief() -> list[tuple[str, bool, str]]:
    results = []
    status, _ = fetch(BRIEF + "/")
    results.append(("Market brief home", status == 200, f"HTTP {status}"))

    status, body = fetch(BRIEF + "/data/latest.json")
    ok, detail = False, f"HTTP {status}"
    if status == 200:
        try:
            latest = dt.date.fromisoformat(str(json.loads(body).get("date")))
            age = (dt.datetime.now(KST).date() - latest).days
            ok = age <= BRIEF_MAX_AGE_DAYS
            detail = f"latest {latest} ({age} days old)"
        except (ValueError, AttributeError, TypeError):
            detail = "latest.json has no valid date"
    results.append(("Market brief is up to date", ok, detail))
    return results


def main() -> int:
    # [SECURE] The argument only selects one of two fixed check lists (Category 1)
    quick = sys.argv[1:] == ["quick"]
    results = check_rentmate() if quick else check_rentmate() + check_backup() + check_brief()
    lines = ["| check | result | detail |", "|---|---|---|"]
    for name, ok, detail in results:
        lines.append(f"| {name} | {'OK' if ok else 'FAIL'} | {detail} |")
    report = "\n".join(lines)
    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(report + "\n")
        except OSError as e:  # report, do not swallow
            print(f"could not write step summary: {e}", file=sys.stderr)
    failed = [name for name, ok, _ in results if not ok]
    if failed:
        print("FAILED: " + ", ".join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

# --------------------------------------------------
# Security Checklist
# Applied:
#   - SSRF: only fixed URLs of the operator's own sites
#   - Certificate validation: default TLS context, verification on (also checked explicitly)
#   - Resource limits: timeouts, response size cap, bounded retry
#   - Exception handling: network/parse errors reported per check, never silently ignored
#   - Information exposure: no secrets used; output shows only status codes and dates
# Not Applied:
#   - [WARN] Rate limiting: not needed, 3 small requests every 5 minutes at most plus 6 every 30 minutes
# --------------------------------------------------
