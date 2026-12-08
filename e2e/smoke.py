"""Full-stack browser smoke test: register -> enrol TOTP -> sign out -> password + recovery code -> workspace page.

Needs the API (default :8000) and the *production* frontend (`npm run build && npx next start -p 3000`) running
against a migrated database, plus `pip install playwright && playwright install chromium`.
Fails (non-zero exit) on any failed step, any Content-Security-Policy violation or any uncaught page error.

    python e2e/smoke.py [http://localhost:3000]

It creates a throwaway account (e2e<timestamp>@e2e-corp.com); run it against a development database only.
"""

import base64
import hashlib
import hmac
import re
import struct
import sys
import time

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000"
PASSWORD = "Correct-horse-battery9"


def totp(secret: str) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", int(time.time() // 30)), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return str((struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**6).zfill(6)


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        sys.exit(1)


def main() -> None:
    email = f"e2e{int(time.time())}@e2e-corp.com"
    violations: list[str] = []
    page_errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        pg = ctx.new_page()
        pg.on("console", lambda m: violations.append(m.text[:160]) if "Content Security Policy" in m.text else None)
        pg.on("pageerror", lambda e: page_errors.append(str(e)[:160]))

        pg.goto(BASE + "/register", wait_until="networkidle")
        pg.get_by_label("Your name").fill("E2E User")
        pg.get_by_label("Work email").fill(email)
        pg.get_by_label("Organization").fill("E2E Org")
        pg.get_by_label("Password", exact=True).fill(PASSWORD)
        pg.get_by_role("button", name=re.compile("create", re.I)).click()
        pg.wait_for_url("**/dashboard", timeout=15000)
        pg.wait_for_selector("text=Welcome, E2E User", timeout=10000)
        check(True, "registered and landed on the dashboard")

        refresh = [c for c in ctx.cookies() if c["name"] == "aera_rt"]
        check(bool(refresh) and refresh[0]["httpOnly"] and refresh[0]["path"] == "/api/session", "refresh cookie is httpOnly and path-scoped")
        check("aera_rt" not in pg.evaluate("document.cookie"), "refresh cookie is not readable from JavaScript")

        pg.get_by_role("button", name="Set up").click()
        pg.wait_for_selector("code")
        secret = pg.locator("code").first.inner_text().strip()
        check(pg.get_by_alt_text(re.compile("QR")).count() == 1, "QR code rendered")
        pg.get_by_label("Code from your app").fill(totp(secret))
        pg.get_by_role("button", name="Turn on").click()
        pg.wait_for_selector("text=Save these recovery codes")
        recovery = pg.locator("ul.font-mono li").all_inner_texts()
        check(len(recovery) == 10, "MFA enabled with 10 recovery codes")
        pg.get_by_role("button", name=re.compile("saved them")).click()

        pg.get_by_role("button", name="Sign out").click()
        pg.wait_for_url("**/login")
        pg.get_by_label("Email").fill(email)
        pg.get_by_label("Password").fill(PASSWORD)
        pg.get_by_role("button", name="Sign in").click()
        pg.wait_for_selector("text=Enter the 6-digit code")
        check("/login" in pg.url, "password alone does not sign in when MFA is on")

        pg.get_by_label("Authentication code").fill(recovery[0])
        pg.get_by_role("button", name=re.compile("Verify")).click()
        pg.wait_for_url("**/dashboard", timeout=15000)
        check(True, "signed in with a recovery code")

        pg.reload(wait_until="networkidle")
        pg.wait_for_selector("text=Welcome, E2E User", timeout=10000)
        check(True, "session survives a reload (refresh cookie)")

        pg.locator("a[href^='/workspaces/']").first.click()
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(1500)
        check("/workspaces/" in pg.url and pg.get_by_text("Members").count() > 0, "workspace page renders")

        check(not violations, f"no Content-Security-Policy violations ({len(violations)})")
        check(not page_errors, f"no uncaught page errors ({len(page_errors)})")
        browser.close()
    for v in violations + page_errors:
        print("  ", v)


if __name__ == "__main__":
    main()
