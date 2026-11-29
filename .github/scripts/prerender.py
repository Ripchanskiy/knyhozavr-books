"""Put the book list into index.html as plain HTML, and write sitemap.xml and robots.txt.

The page draws its books with JavaScript from catalog.json. Search engines and AI readers (Google's AI answers,
ChatGPT, link previews) often do not run JavaScript, so they saw only "Завантаження…". Now the same list is in the
HTML itself; the script on the page replaces it with the interactive one, so people see no difference.

Usage: python .github/scripts/prerender.py   (from the repository root; GitHub Actions runs it after every
       change of catalog.json)
Env:   SITE (default https://knyhozavr.org/)
"""

from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = (os.environ.get("SITE") or "https://knyhozavr.org/").rstrip("/") + "/"
BOOKS = ("<!-- prerender:books -->", "<!-- /prerender:books -->")
JSONLD = ("<!-- prerender:jsonld -->", "<!-- /prerender:jsonld -->")


def size(n: int) -> str:
    return f"{n / 1_000_000:.1f} МБ" if n >= 1_000_000 else f"{max(1, round(n / 1000))} КБ"


def book_html(b: dict) -> str:
    e = html.escape
    link = f"?book={e(b['id'])}"
    lines = [f'<article class="pre-book" lang="uk">',
             f'<h3><a href="{link}">{e(b["title"])}</a></h3>']
    if b.get("author"):
        lines.append(f'<p class="pre-author">{e(b["author"])}</p>')
    if b.get("original"):
        lines.append(f'<p class="pre-original" lang="en">Оригінал: {e(b["original"])}</p>')
    if b.get("categories"):
        lines.append(f'<p class="pre-cats">{e(", ".join(b["categories"]))}</p>')
    status = ("Повністю вичитано" + (f": {', '.join(b['reviewers'])}" if b.get("reviewers") else "")
              if b.get("complete") else f"Машинний переклад ({b.get('models') or 'мовна модель'}), вичитка триває")
    lines.append(f'<p class="pre-status">{e(status)}. Версія {b.get("version", 1)}.</p>')
    files = ", ".join(f'<a href="{e(f["url"])}">{e(f["ext"].upper())}</a> ({size(f.get("size") or 0)})'
                      for f in b.get("files", []))
    if files:
        lines.append(f"<p>Завантажити: {files}</p>")
    lines.append("</article>")
    return "\n".join(lines)


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def books_html(books: list[dict]) -> str:
    n = len(books)
    head = (f'<p class="pre-count">{n} {plural(n, "книжка", "книжки", "книжок")} українською, безкоштовно, у форматах EPUB і Markdown:</p>'
            if books else '<div class="state">Перші книжки ще вичитуються. Загляньте трохи згодом.</div>')
    return head + "\n" + "\n".join(book_html(b) for b in books)


def jsonld(books: list[dict]) -> str:
    items = []
    for n, b in enumerate(books, 1):
        book = {"@type": "Book", "name": b["title"], "inLanguage": "uk", "url": f"{SITE}?book={b['id']}",
                "bookFormat": "https://schema.org/EBook", "isAccessibleForFree": True,
                "license": "https://creativecommons.org/publicdomain/zero/1.0/"}
        if b.get("author"):
            book["author"] = {"@type": "Person", "name": b["author"]}
        if b.get("cover"):
            book["image"] = b["cover"]
        if b.get("categories"):
            book["genre"] = b["categories"]
        if b.get("original"):
            book["translationOfWork"] = {"@type": "Book", "name": b["original"], "inLanguage": "en"}
        if b.get("date"):
            book["datePublished"] = b["date"][:10]
        items.append({"@type": "ListItem", "position": n, "item": book})
    data = {"@context": "https://schema.org", "@type": "ItemList", "name": "Книжки Книгозавра",
            "numberOfItems": len(books), "itemListElement": items}
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{text}</script>'


def between(page: str, marks: tuple[str, str], content: str) -> str:
    start, end = marks
    pattern = re.compile(re.escape(start) + ".*?" + re.escape(end), re.S)
    if not pattern.search(page):
        raise SystemExit(f"index.html has no {start} … {end}")
    return pattern.sub(lambda _: f"{start}\n{content}\n{end}", page, count=1)


def sitemap(books: list[dict], updated: str) -> str:
    urls = [(SITE, updated)] + [(f"{SITE}?book={b['id']}", (b.get("date") or updated)[:10]) for b in books]
    rows = "\n".join(f"  <url><loc>{html.escape(u)}</loc><lastmod>{d[:10]}</lastmod></url>" for u, d in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + rows + "\n</urlset>\n")


def main() -> None:
    catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    books = sorted(catalog.get("books", []), key=lambda b: b.get("date") or "", reverse=True)  # newest first
    updated = (catalog.get("generated_at") or max((b.get("date") or "" for b in books), default=""))[:10]

    index = ROOT / "index.html"
    page = index.read_text(encoding="utf-8")
    page = between(page, BOOKS, books_html(books))
    page = between(page, JSONLD, jsonld(books))
    index.write_text(page, encoding="utf-8")
    (ROOT / "sitemap.xml").write_text(sitemap(books, updated), encoding="utf-8")
    (ROOT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}sitemap.xml\n", encoding="utf-8")
    print(f"prerendered {len(books)} books")


if __name__ == "__main__":
    main()
