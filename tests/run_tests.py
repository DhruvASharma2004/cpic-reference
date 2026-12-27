#!/usr/bin/env python3
"""Browser tests for index.html.

Every external request is failed rather than mocked: the page is supposed to
make none, so any request at all is a test failure. Representative genotypes
are driven through the real UI; the exhaustive check against all 5,071 CPIC
diplotypes and 115 recommendation texts is verify_data.py.
"""
import http.server
import json
import os
import re
import socketserver
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PORT = 8791

results = []
requests_seen = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  PASS  " if ok else "  FAIL  ") + name +
          (f"   [{detail}]" if detail and not ok else ""))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, *a):
        pass


def main():
    from playwright.sync_api import sync_playwright

    with open(os.path.join(ROOT, "bundle.json"), encoding="utf-8") as fh:
        bundle = json.load(fh)

    gid_fp = next(g for g, v in bundle["guidelines"].items() if v["genes"] == ["DPYD"])
    gid_tp = next(g for g, v in bundle["guidelines"].items() if len(v["genes"]) > 1)

    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Quiet)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{PORT}/index.html"

    with sync_playwright() as pw:
        chrome = "/usr/bin/google-chrome"
        browser = pw.chromium.launch(
            executable_path=chrome if os.path.exists(chrome) else None,
            args=["--no-sandbox", "--disable-dev-shm-usage",
                  # Chrome's own telemetry is not the page's traffic.
                  "--disable-sync", "--disable-background-networking",
                  "--disable-component-update", "--no-first-run",
                  "--no-default-browser-check", "--disable-features=OptimizationHints"])
        ctx = browser.new_context(viewport={"width": 1100, "height": 900})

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
        check("no script/img/stylesheet src in document",
              not re.search(r"<(script|img)[^>]*\bsrc=|<link[^>]*stylesheet", html))

        # ---- guideline tabs ----------------------------------------------
        tabs = page.locator("#tabs button")
        check("both guidelines are offered", tabs.count() == 2, f"{tabs.count()} tabs")

        def select_guideline(gid):
            page.locator(f'#tabs button[data-gid="{gid}"]').click()
            page.wait_for_timeout(120)

        def genes_of(gid):
            return bundle["guidelines"][gid]["genes"]

        def field(gid, sym, i):
            return "g" + str(genes_of(gid).index(sym)) + "a" + str(i)

        def pick(gid, sym, i, query, expect):
            """Type into one allele box and take the first match."""
            fid = field(gid, sym, i)
            try:
                box = page.locator("#" + fid)
                box.fill("")
                box.fill(query)
                page.wait_for_timeout(70)
                opts = page.locator(f"#{fid}h2 button")
                if opts.count() == 0:
                    return False, "no matches"
                first = opts.first.inner_text(timeout=2000).split("\n")[0].strip()
                opts.first.click(timeout=2000)
                page.wait_for_timeout(70)
                return first == expect, f"got {first!r}"
            except Exception as exc:
                return False, type(exc).__name__ + ": dropdown vanished mid-read"

        def out_text():
            return page.locator("#out").inner_text()

        # ---- search across both lookup methods ---------------------------
        select_guideline(gid_fp)
        for q, want in [("rs3918290", "c.1905+1G>A (*2A)"),
                        ("c.2846A>T", "c.2846A>T"),
                        ("p.D949V", "c.2846A>T"),
                        ("HapB3", "c.1129-5923C>G, c.1236G>A (HapB3)"),
                        ("*2A", "c.1905+1G>A (*2A)")]:
            ok, d = pick(gid_fp, "DPYD", 0, q, want)
            check(f"DPYD search {q!r} finds {want!r}", ok, d)

        select_guideline(gid_tp)
        tpmt_star = next(a["name"] for a in bundle["genes"]["TPMT"]["alleles"]
                         if a["name"] == "*3A")
        ok, d = pick(gid_tp, "TPMT", 0, "*3A", tpmt_star)
        check("TPMT search '*3A' finds it", ok, d)
        nud_rs = next((a for a in bundle["genes"]["NUDT15"]["alleles"]
                       if a["variants"] and a["variants"][0].get("rsid")), None)
        if nud_rs:
            ok, d = pick(gid_tp, "NUDT15", 0, nud_rs["variants"][0]["rsid"], nud_rs["name"])
            check(f"NUDT15 search by rsID finds {nud_rs['name']!r}", ok, d)

        # ---- the dropdown race, deterministically -------------------------
        # Choosing an option blurs the input, scheduling a close 150ms later so
        # the click can land. If typing again does not cancel that timer, the
        # user's new list is wiped from under them.
        select_guideline(gid_fp)
        fid = field(gid_fp, "DPYD", 0)
        page.locator("#" + fid).fill("rs3918290")
        page.wait_for_timeout(70)
        page.locator(f"#{fid}h2 button").first.click()
        page.locator("#" + fid).fill("c.2846")
        page.wait_for_timeout(400)
        check("typing after choosing keeps the new dropdown open",
              page.locator(f"#{fid}h2 button").count() > 0,
              "list wiped by the pending blur close")

        # ---- DPYD, activity score ----------------------------------------
        def resolve_dpyd(n1, n2):
            select_guideline(gid_fp)
            o1 = pick(gid_fp, "DPYD", 0, n1, n1)
            o2 = pick(gid_fp, "DPYD", 1, n2, n2)
            page.wait_for_timeout(110)
            return (o1[0] and o2[0]), out_text()

        for n1, n2, score, pheno in [
            ("Reference", "Reference", "2.0", "Normal Metabolizer"),
            ("Reference", "c.2846A>T", "1.5", "Intermediate Metabolizer"),
            ("c.2846A>T", "c.1905+1G>A (*2A)", "0.5", "Poor Metabolizer"),
            ("c.1905+1G>A (*2A)", "c.1905+1G>A (*2A)", "0.0", "Poor Metabolizer"),
            ("c.295_298delTCAT (*7)", "Reference", "1.0", "Intermediate Metabolizer"),
        ]:
            ok, txt = resolve_dpyd(n1, n2)
            label = f"DPYD {n1}/{n2}"
            check(f"{label} resolves", ok)
            check(f"{label} -> score {score}", f"= {score}" in txt, "arithmetic missing")
            check(f"{label} -> {pheno}", pheno in txt)
            want = next(e for e in bundle["recommendations"][gid_fp]
                        if e["key"] == {"DPYD": score})["drugs"]["fluorouracil"]
            check(f"{label} shows CPIC text verbatim",
                  want["recommendation"][:60] in txt)
            low = txt.lower()
            check(f"{label} names both fluoropyrimidines",
                  "fluorouracil" in low and "capecitabine" in low)

        # ---- TPMT + NUDT15, phenotype, two genes --------------------------
        def resolve_tp(tpmt, nudt):
            select_guideline(gid_tp)
            a = pick(gid_tp, "TPMT", 0, tpmt[0], tpmt[0])
            b = pick(gid_tp, "TPMT", 1, tpmt[1], tpmt[1])
            c = pick(gid_tp, "NUDT15", 0, nudt[0], nudt[0])
            d = pick(gid_tp, "NUDT15", 1, nudt[1], nudt[1])
            page.wait_for_timeout(130)
            return all(x[0] for x in (a, b, c, d)), out_text()

        tp_lookup = {}
        for phen, dips in bundle["genes"]["TPMT"]["diplotypes"].items():
            for dip in dips:
                tp_lookup[dip] = phen
        nu_lookup = {}
        for phen, dips in bundle["genes"]["NUDT15"]["diplotypes"].items():
            for dip in dips:
                nu_lookup[dip] = phen

        cases = [("*1/*1", "*1/*1"), ("*1/*3A", "*1/*1"), ("*3A/*3A", "*1/*1"),
                 ("*1/*1", "*1/*3")]
        for tp_dip, nu_dip in cases:
            if tp_dip not in tp_lookup or nu_dip not in nu_lookup:
                continue
            tpa, nua = tp_dip.split("/"), nu_dip.split("/")
            ok, txt = resolve_tp(tpa, nua)
            label = f"TPMT {tp_dip} + NUDT15 {nu_dip}"
            check(f"{label} resolves", ok)
            check(f"{label} -> TPMT {tp_lookup[tp_dip]}", tp_lookup[tp_dip] in txt)
            check(f"{label} -> NUDT15 {nu_lookup[nu_dip]}", nu_lookup[nu_dip] in txt)
            key = {"TPMT": tp_lookup[tp_dip], "NUDT15": nu_lookup[nu_dip]}
            want = next(e for e in bundle["recommendations"][gid_tp] if e["key"] == key)
            first_drug = sorted(want["drugs"])[0]
            check(f"{label} shows CPIC text verbatim",
                  want["drugs"][first_drug]["recommendation"][:55] in txt)
            low = txt.lower()
            check(f"{label} names all three thiopurines",
                  all(d in low for d in ("mercaptopurine", "azathioprine", "thioguanine")))

        # ---- "not tested" uses CPIC's No Result key ------------------------
        select_guideline(gid_tp)
        pick(gid_tp, "TPMT", 0, "*1", "*1")
        pick(gid_tp, "TPMT", 1, "*1", "*1")
        nt_nudt = "#nt" + str(genes_of(gid_tp).index("NUDT15"))
        nt_tpmt = "#nt" + str(genes_of(gid_tp).index("TPMT"))
        page.locator(nt_nudt).check()
        page.wait_for_timeout(150)
        txt = out_text()
        # CSS uppercases section headings, so compare case-insensitively.
        flat = txt.replace("\n", " ").lower()
        check("untested gene still yields a recommendation",
              "not tested" in flat and "cpic recommendation" in flat)
        check("untested gene is called out before the recommendation",
              "NUDT15 was not tested" in txt)

        page.locator(nt_tpmt).check()
        page.wait_for_timeout(150)
        check("both genes untested says there is nothing to look up",
              "Nothing to look up" in out_text())
        page.locator(nt_tpmt).uncheck()
        page.locator(nt_nudt).uncheck()

        # ---- evidence caveats ----------------------------------------------
        ok, txt = resolve_dpyd("Reference", "c.2846A>T")
        check("Strong-evidence allele raises no caveat",
              "Check what this rests on" not in txt)

        defin = next((a for a in bundle["genes"]["TPMT"]["alleles"]
                      if a["strength"] == "Definitive" and not a["reference"]), None)
        if defin:
            ok, txt = resolve_tp([defin["name"], "*1"], ["*1", "*1"])
            check(f"Definitive-evidence allele ({defin['name']}) raises no caveat",
                  ok and "Check what this rests on" not in txt)

        limited = next(a for a in bundle["genes"]["DPYD"]["alleles"]
                       if a["strength"] == "Limited" and a["function"] != "Normal function")
        ok, txt = resolve_dpyd("Reference", limited["name"])
        check(f"Limited-evidence allele ({limited['name']}) raises a caveat",
              "Check what this rests on" in txt and "Limited" in txt)

        # ---- derivation panels ---------------------------------------------
        resolve_dpyd("Reference", "c.2846A>T")
        page.locator("#out details summary").first.click()
        page.wait_for_timeout(100)
        txt = out_text()
        check("derivation shows activity values and the variant",
              "Total activity score" in txt and "rs67376798" in txt)

        resolve_tp(["*1", "*3A"], ["*1", "*1"])
        page.locator("#out details summary").nth(1).click()
        page.wait_for_timeout(100)
        txt = out_text()
        check("lookup-key panel lists every key CPIC publishes",
              str(len(bundle["recommendations"][gid_tp])) in txt)

        check("source footer cites the guideline and a PMID",
              "clinpgx.org" in page.locator("#src").inner_html()
              and re.search(r"PMID\s*\d+", page.locator("#src").inner_text()))

        # ---- nothing shown before the genotype is complete ------------------
        page.goto(url, wait_until="networkidle")
        pick(gid_fp, "DPYD", 0, "rs3918290", "c.1905+1G>A (*2A)")
        check("no recommendation with only one allele chosen",
              page.locator("#out").inner_text().strip() == "")

        # ---- accessibility ---------------------------------------------------
        # The CSP blocks script injection, which is its job, so axe runs against
        # a copy with only the CSP meta tag removed.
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

        axe_path = next((p for p in ("/tmp/node_modules/axe-core/axe.min.js",
                                     os.path.join(ROOT, "node_modules/axe-core/axe.min.js"),
                                     os.environ.get("AXE_CORE_PATH") or "")
                         if p and os.path.exists(p)), None)
        if axe_path is None:
            sys.exit("axe-core not found: npm install axe-core --no-save --prefix /tmp")
        axe = open(axe_path, encoding="utf-8").read()

        for gid, label in ((gid_fp, "fluoropyrimidines"), (gid_tp, "thiopurines")):
            for w, h, size in ((1100, 900, "desktop"), (390, 844, "phone")):
                page.set_viewport_size({"width": w, "height": h})
                page.goto(audit_url, wait_until="networkidle")
                select_guideline(gid)
                for sym in genes_of(gid):
                    for i in (0, 1):
                        f = field(gid, sym, i)
                        page.locator("#" + f).fill(
                            "Reference" if sym == "DPYD" else "*1")
                        page.wait_for_timeout(70)
                        page.locator(f"#{f}h2 button").first.click()
                page.wait_for_timeout(150)
                page.add_script_tag(content=axe)
                res = page.evaluate("async () => await axe.run(document, "
                                    "{runOnly:['wcag2a','wcag2aa']})")
                v = res["violations"]
                check(f"axe clean, {label} at {size}", not v,
                      "; ".join(x["id"] for x in v))

        # ---- phone layout -----------------------------------------------------
        page.set_viewport_size({"width": 360, "height": 640})
        page.goto(url, wait_until="networkidle")
        box = page.locator("#tabs button").first.bounding_box()
        check("the guideline picker is above the fold on a 360x640 phone",
              box and box["y"] + box["height"] <= 640,
              f"bottom at {box['y'] + box['height']:.0f}px" if box else "no box")

        # Fonts differ between machines, so the heading needs real margin
        # rather than a fit the next fallback font eats: CI caught a 4px
        # overflow that passed locally with 13px to spare. A heading may wrap,
        # so what must fit is its widest unbreakable word, not the whole line.
        fit = page.evaluate("""() => {
            const e = document.querySelector('h1');
            const cs = getComputedStyle(e);
            const probe = document.createElement('span');
            probe.style.cssText = 'position:absolute;visibility:hidden;'
              + 'white-space:nowrap;font:' + cs.fontWeight + ' ' + cs.fontSize
              + ' ' + cs.fontFamily;
            document.body.appendChild(probe);
            let widest = 0;
            for (const w of e.textContent.trim().split(/\s+/)) {
              probe.textContent = w;
              widest = Math.max(widest, probe.getBoundingClientRect().width);
            }
            probe.remove();
            return {widest: Math.round(widest),
                    box: Math.round(e.getBoundingClientRect().width)};
        }""")
        ratio = fit["widest"] / fit["box"]
        check("widest title word leaves >=20% margin at 360px", ratio <= 0.8,
              f"{fit['widest']}px of {fit['box']}px ({ratio:.0%})")

        def overflow():
            return page.evaluate("() => document.documentElement.scrollWidth "
                                 "- document.documentElement.clientWidth")

        for w in (320, 360, 390):
            page.set_viewport_size({"width": w, "height": 700})
            page.goto(url, wait_until="networkidle")
            check(f"no horizontal scroll at {w}px, empty", overflow() <= 0,
                  f"{overflow()}px overflow")
            # The state that actually overflowed: long allele names, a result
            # rendered, and every derivation table expanded.
            select_guideline(gid_tp)
            for sym in genes_of(gid_tp):
                for i in (0, 1):
                    f = field(gid_tp, sym, i)
                    page.locator("#" + f).fill("*1")
                    page.wait_for_timeout(70)
                    page.locator(f"#{f}h2 button").first.click()
            page.wait_for_timeout(150)
            summaries = page.locator("#out details summary")
            for i in range(summaries.count()):
                summaries.nth(i).click()
            page.wait_for_timeout(250)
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
