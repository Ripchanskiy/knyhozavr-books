"""Tell search engines (Bing, Yandex, Seznam, Naver… through IndexNow) which pages of the site are new or changed,
so they come for them without waiting for their next visit. Google does not take part: it reads sitemap.xml.

Usage: python .github/scripts/indexnow.py <old> <new>
       each a sitemap file or a folder of them (sitemap.xml and the chapters' sitemap-chapters-N.xml): the prerender
       workflow keeps the sitemaps from before its run and calls this after pushing
The key is the <32 hex>.txt file in the repository root: public on purpose, it proves the site is ours.
A failure is only reported: it must never fail the workflow.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
ENDPOINT = "https://api.indexnow.org/indexnow"
ENTRY = re.compile(r"<loc>([^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>")


def entries(path: str) -> dict[str, str]:
    p = Path(path)
    files = sorted(p.glob("sitemap*.xml")) if p.is_dir() else [p]
    found: dict[str, str] = {}
    for f in files:
        try:
            found.update(ENTRY.findall(f.read_text(encoding="utf-8")))
        except OSError:
            pass
    return found


def key() -> str | None:
    for f in ROOT.glob("*.txt"):
        if re.fullmatch(r"[0-9a-f]{32}", f.stem) and f.read_text(encoding="utf-8").strip() == f.stem:
            return f.stem
    return None


def main() -> None:
    old, new = entries(sys.argv[1]), entries(sys.argv[2])
    changed = [u for u, d in new.items() if old.get(u) != d][:10_000]  # new pages, or newer versions
    k = key()
    if not changed or not k:
        print("IndexNow: nothing to send" if k else "IndexNow: no key file, skipped")
        return
    host = urlsplit(changed[0]).netloc
    body = json.dumps({"host": host, "key": k, "keyLocation": f"https://{host}/{k}.txt",
                       "urlList": changed}).encode()
    req = urllib.request.Request(ENDPOINT, body, {"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"IndexNow: sent {len(changed)} pages, HTTP {r.status}")
    except Exception as e:  # noqa: BLE001: search engines are a nicety, never a reason to fail
        print(f"::warning::IndexNow: {e}")


if __name__ == "__main__":
    main()
