#!/usr/bin/env python3
"""Inline the bundle into the template and lock the CSP to the exact scripts.

Produces index.html: one file, no external requests of any kind.
"""
import base64
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

INLINE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S)


def main():
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as fh:
        html = fh.read()
    with open(os.path.join(HERE, "bundle.json"), encoding="utf-8") as fh:
        bundle = json.load(fh)

    # </script> inside a JSON string would end the element early.
    payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"),
                         sort_keys=True).replace("</", "<\\/")
    data_tag = "<script>var DATA=" + payload + ";</script>\n"

    marker = "<script>\n/* global DATA */"
    if marker not in html:
        sys.exit("template marker not found")
    html = html.replace(marker, data_tag + marker, 1)

    scripts = INLINE.findall(html)
    hashes = " ".join(
        "'sha256-" + base64.b64encode(hashlib.sha256(s.encode("utf-8")).digest()).decode() + "'"
        for s in scripts)
    if "__SCRIPT_HASHES__" not in html:
        sys.exit("hash placeholder not found")
    html = html.replace("__SCRIPT_HASHES__", hashes, 1)

    out = os.path.join(HERE, "index.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)

    print(f"inline scripts : {len(scripts)}")
    print(f"guidelines     : {len(bundle['guidelines'])}")
    print(f"genes          : {', '.join(sorted(bundle['genes']))}")
    print(f"alleles        : {sum(len(g['alleles']) for g in bundle['genes'].values())}")
    print(f"size           : {os.path.getsize(out):,} bytes")
    # Anything that could reach the network must not be here.
    for bad in ("fetch(", "XMLHttpRequest", "<img", "src=", "@import", "fonts.googleapis",
                "cdnjs", "unpkg", "jsdelivr"):
        if bad in html:
            print(f"  WARNING: template contains {bad!r}")
    print(f"written        : {out}")


if __name__ == "__main__":
    main()
