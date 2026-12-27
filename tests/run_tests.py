#!/usr/bin/env python3
"""Browser tests for index.html.

Every external request is failed rather than mocked: the page is supposed to
make none, so any request at all is a test failure. Representative diplotypes
are driven through the real UI; the exhaustive check against all 3,570 CPIC
rows is verify_data.py.
"""
import json
import os
import re
import subprocess
import sys
import threading
import http.server
import socketserver

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PORT = 8791

results = []
requests_seen = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  PASS  " if ok else "  FAIL  ") + name + (f"   [{detail}]" if detail and not ok else ""))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, *a):
        pass


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Quiet)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main():
    from playwright.sync_api import sync_playwright

    with open(os.path.join(ROOT, "bundle.json"), encoding="utf-8") as fh:
        bundle = json.load(fh)
    alleles = {a["name"]: a for a in bundle["alleles"]}

    httpd = serve()
    url = f"http://127.0.0.1:{PORT}/index.html"

    with sync_playwright() as pw:
        # Use the system Chrome where there is one (this sandbox), otherwise
        # Playwright's own bundled Chromium (CI).
        chrome = "/usr/bin/google-chrome"
        browser = pw.chromium.launch(
            executable_path=chrome if os.path.exists(chrome) else None,
            args=["--no-sandbox", "--disable-dev-shm-usage",
                  # Chrome's own telemetry is not the page's traffic; silence it
                  # so "no external requests" measures only what the page did.
                  "--disable-sync", "--disable-background-networking",
                  "--disable-component-update", "--no-first-run",
                  "--no-default-browser-check", "--disable-features=OptimizationHints"])
        ctx = browser.new_context(viewport={"width": 1100, "height": 900})

        # Anything leaving the page is a failure, not something to stub out.
        def guard(route, request):
            if not request.url.startswith(f"http://127.0.0.1:{PORT}/"):
                requests_seen.append(request.url)
                route.abort()
            else:
                route.continue_()

        ctx.route("**/*", guard)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(url, wait_until="networkidle")

        # ---- offline guarantee -------------------------------------------
        check("no external network requests on load", not requests_seen,
              ", ".join(requests_seen[:3]))
        check("no JS errors on load", not errors, "; ".join(errors[:2]))

        html = page.content()
        check("no script/img/style src attributes in document",
              not re.search(r"<(script|img|link)[^>]*\bsrc=|<link[^>]*stylesheet", html))

        # ---- search ------------------------------------------------------
        def pick(field, query, expect_name):
            # Defensive: a dropdown that disappears mid-read is itself a defect,
            # and must be reported as a failed check rather than abort the run.
            try:
                box = page.locator(f"#a{field}")
                box.fill("")
                box.fill(query)
                page.wait_for_timeout(60)
                opts = page.locator(f"#h{field} button")
                if opts.count() == 0:
                    return False, "no matches"
                first = opts.first.inner_text(timeout=2000).split("\n")[0].strip()
                opts.first.click(timeout=2000)
                page.wait_for_timeout(60)
                return first == expect_name, f"got {first!r}"
            except Exception as exc:
                return False, type(exc).__name__ + ": dropdown vanished mid-read"

        for q, want in [
            ("rs3918290", "c.1905+1G>A (*2A)"),
            ("c.2846A>T", "c.2846A>T"),
            ("p.D949V", "c.2846A>T"),
            ("HapB3", "c.1129-5923C>G, c.1236G>A (HapB3)"),
            ("*2A", "c.1905+1G>A (*2A)"),
            ("Reference", "Reference"),
        ]:
            ok, detail = pick(1, q, want)
            check(f"search {q!r} finds {want!r}", ok, detail)

        # ---- the dropdown race, deterministically ------------------------
        # Choosing an option blurs the input, which schedules a close 150ms
        # later so the click can land. If typing again does not cancel that
        # timer, the user's new list is wiped out from under them. Waiting
        # past the timer makes this a real check rather than a timing fluke.
        page.goto(url, wait_until="networkidle")
        page.locator("#a1").fill("rs3918290")
        page.wait_for_timeout(60)
        page.locator("#h1 button").first.click()      # blur -> close scheduled
        page.locator("#a1").fill("c.2846")            # user types again at once
        page.wait_for_timeout(400)                    # well past the 150ms timer
        check("typing after choosing keeps the new dropdown open",
              page.locator("#h1 button").count() > 0,
              "list was wiped by the pending blur close")

        # ---- end-to-end diplotypes ---------------------------------------
        def resolve(n1, n2):
            ok1, d1 = pick(1, n1, n1)
            ok2, d2 = pick(2, n2, n2)
            if not (ok1 and ok2):
                return None, f"pick failed {d1} {d2}"
            page.wait_for_timeout(90)
            txt = page.locator("#out").inner_text()
            m = re.search(r"^\s*([0-9]\.[0-9])\s*$", txt, re.M)
            score = m.group(1) if m else None
            return {"score": score, "text": txt}, ""

        cases = [
            ("Reference", "Reference", "2.0", "Normal Metabolizer"),
            ("Reference", "c.2846A>T", "1.5", "Intermediate Metabolizer"),
            ("Reference", "c.1905+1G>A (*2A)", "1.0", "Intermediate Metabolizer"),
            ("c.2846A>T", "c.2846A>T", "1.0", "Intermediate Metabolizer"),
            ("c.2846A>T", "c.1905+1G>A (*2A)", "0.5", "Poor Metabolizer"),
            ("c.1905+1G>A (*2A)", "c.1905+1G>A (*2A)", "0.0", "Poor Metabolizer"),
            ("c.1129-5923C>G, c.1236G>A (HapB3)", "Reference", "1.5",
             "Intermediate Metabolizer"),
            ("c.295_298delTCAT (*7)", "Reference", "1.0", "Intermediate Metabolizer"),
            ("c.1898delC (*3)", "c.2846A>T", "0.5", "Poor Metabolizer"),
        ]
        for n1, n2, score, pheno in cases:
            got, detail = resolve(n1, n2)
            label = f"{n1}/{n2}"
            if got is None:
                check(f"{label} resolves", False, detail)
                continue
            check(f"{label} -> score {score}", got["score"] == score,
                  f"got {got['score']}")
            check(f"{label} -> {pheno}", pheno in got["text"])
            # The CPIC recommendation text itself must appear verbatim.
            want = bundle["recommendations"][score]["fluorouracil"]["recommendation"]
            check(f"{label} shows CPIC text for fluorouracil",
                  want[:60] in got["text"], f"missing {want[:40]!r}")
            # CSS capitalises the drug heading, so compare case-insensitively.
            low = got["text"].lower()
            check(f"{label} names both drugs",
                  "fluorouracil" in low and "capecitabine" in low)
            check(f"{label} shows the arithmetic",
                  f"= {score}" in got["text"])

        # ---- evidence caveat ---------------------------------------------
        got, _ = resolve("Reference", "c.2846A>T")
        check("Strong-evidence allele raises no caveat",
              "Check the evidence behind this genotype" not in got["text"])

        limited = next(a["name"] for a in bundle["alleles"]
                       if a["strength"] == "Limited" and a["function"] != "Normal function")
        got, _ = resolve("Reference", limited)
        check(f"Limited-evidence allele ({limited}) raises a caveat",
              "Check the evidence behind this genotype" in got["text"] and "Limited" in got["text"])

        # ---- derivation panels -------------------------------------------
        got, _ = resolve("Reference", "c.2846A>T")
        page.locator("details summary").first.click()
        page.wait_for_timeout(80)
        txt = page.locator("#out").inner_text()
        check("derivation panel lists activity values",
              "Total activity score" in txt and "rs67376798" in txt)

        check("source footer cites the guideline and PMIDs",
              "clinpgx.org" in page.locator("#src").inner_html()
              and "29152729" in page.locator("#src").inner_text())

        # ---- no result before both alleles chosen -------------------------
        page.goto(url, wait_until="networkidle")
        page.locator("#a1").fill("rs3918290")
        page.wait_for_timeout(60)
        page.locator("#h1 button").first.click()
        page.wait_for_timeout(80)
        check("no recommendation shown with only one allele",
              page.locator("#out").inner_text().strip() == "")

        # ---- accessibility -------------------------------------------------
        # The CSP blocks script injection, which is the point of it, so axe runs
        # against a copy with only the CSP meta tag removed. assert_only_csp
        # proves nothing else differs, so the DOM under audit is the real one.
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as fh:
            real = fh.read()
        stripped = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>\n?', "", real)
        check("CSP removal is the only change in the audit copy",
              len(re.findall(r'http-equiv="Content-Security-Policy"', real)) == 1
              and 'http-equiv="Content-Security-Policy"' not in stripped
              and len(real) - len(stripped) < 400)
        with open(os.path.join(ROOT, "_axe_target.html"), "w", encoding="utf-8") as fh:
            fh.write(stripped)
        audit_url = f"http://127.0.0.1:{PORT}/_axe_target.html"

        axe_path = next(
            (p for p in ("/tmp/node_modules/axe-core/axe.min.js",
                         os.path.join(ROOT, "node_modules/axe-core/axe.min.js"),
                         os.environ.get("AXE_CORE_PATH") or "")
             if p and os.path.exists(p)), None)
        if axe_path is None:
            sys.exit("axe-core not found: npm install axe-core --no-save --prefix /tmp")
        with open(axe_path, encoding="utf-8") as fh:
            axe = fh.read()
        for w, h, label in [(1100, 900, "desktop"), (390, 844, "phone")]:
            page.set_viewport_size({"width": w, "height": h})
            page.goto(audit_url, wait_until="networkidle")
            page.locator("#a1").fill("rs3918290")
            page.wait_for_timeout(60)
            page.locator("#h1 button").first.click()
            page.locator("#a2").fill("Reference")
            page.wait_for_timeout(60)
            page.locator("#h2 button").first.click()
            page.wait_for_timeout(120)
            page.add_script_tag(content=axe)
            res = page.evaluate("async () => await axe.run(document, "
                                "{runOnly:['wcag2a','wcag2aa']})")
            v = res["violations"]
            check(f"axe clean at {label} ({w}x{h})", not v,
                  "; ".join(x["id"] for x in v))

        # ---- phone layout ---------------------------------------------------
        page.set_viewport_size({"width": 360, "height": 640})
        page.goto(url, wait_until="networkidle")
        box = page.locator("#a1").bounding_box()
        check("allele 1 field is above the fold on a 360x640 phone",
              box and box["y"] + box["height"] <= 640,
              f"bottom at {box['y'] + box['height']:.0f}px" if box else "no box")

        # Fonts differ between machines, so the heading needs real slack rather
        # than a fit that the next fallback font eats. CI caught a 4px overflow
        # that passed locally with 13px to spare.
        slack = page.evaluate("""() => {
            const e = document.querySelector('h1');
            const r = document.createRange(); r.selectNodeContents(e);
            return Math.round(e.getBoundingClientRect().width
                              - r.getBoundingClientRect().width);
        }""")
        check("page title has >=35px of slack at 360px", slack >= 35, f"{slack}px")

        def overflow():
            return page.evaluate("() => document.documentElement.scrollWidth "
                                 "- document.documentElement.clientWidth")

        for w in (320, 360, 390):
            page.set_viewport_size({"width": w, "height": 700})
            page.goto(url, wait_until="networkidle")
            check(f"no horizontal scroll at {w}px, empty", overflow() <= 0,
                  f"{overflow()}px overflow")

            # The state that actually overflowed: a long allele name, a result
            # rendered, and every derivation table expanded.
            pick(1, "c.1129-5923C>G, c.1236G>A (HapB3)",
                 "c.1129-5923C>G, c.1236G>A (HapB3)")
            pick(2, "c.295_298delTCAT (*7)", "c.295_298delTCAT (*7)")
            page.wait_for_timeout(120)
            summaries = page.locator("#out details summary")
            for i in range(summaries.count()):
                summaries.nth(i).click()
            page.wait_for_timeout(200)
            check(f"no horizontal scroll at {w}px, all panels open",
                  overflow() <= 0, f"{overflow()}px overflow")

        check("no external requests across the whole run", not requests_seen,
              ", ".join(requests_seen[:3]))

        browser.close()

    httpd.shutdown()
    tmp = os.path.join(ROOT, "_axe_target.html")
    if os.path.exists(tmp):
        os.remove(tmp)

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    if passed != len(results):
        print("\nfailed:")
        for n, ok, d in results:
            if not ok:
                print(f"  {n}   [{d}]")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
