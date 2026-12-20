"""Put the book list into index.html as plain HTML, and write sitemap.xml, robots.txt and llms.txt.

The page draws its books with JavaScript from catalog.json. Search engines and AI readers (Google's AI answers,
ChatGPT, link previews) often do not run JavaScript, so they saw only "Завантаження…". Now the same list is in the
HTML itself; the script on the page replaces it with the interactive one, so people see no difference.

Every book also gets a page of its own, by author like Standard Ebooks: agatha-christie/the-secret-of-chimneys/
(book/<id>/ for a book from elsewhere), and every author a page with their books: agatha-christie/. Each is the
same page with its own title, description, cover and canonical address in <head>, so a search engine indexes
every book (with ?book=<id> it saw one page, the site, whose canonical address every book shared). The script on
the page shows that one book or author. The app (knyhozavr, epub_translator.book_path) prints the book's address
in its imprint: keep the rule below in step with it and with bookPath() in index.html.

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


def book_html(b: dict, full: bool = False) -> str:
    """`full`: the book's own page, with its description (on the list it would make index.html too heavy)."""
    e = html.escape
    link = e(book_path(b))
    lines = [f'<article class="pre-book" lang="uk">',
             f'<h3><a href="{link}">{e(b["title"])}</a></h3>']
    if b.get("author"):
        who = (f'<a href="/{e(author_slug(b))}/">{e(b["author"])}</a>' if author_slug(b) else e(b["author"]))
        lines.append(f'<p class="pre-author">{who}</p>')
    if b.get("original"):
        lines.append(f'<p class="pre-original" lang="en">Оригінал: {e(b["original"])}</p>')
    if full and (b.get("aka_titles") or b.get("aka_authors")):
        lines.append(f'<p class="pre-aka">{e(aka_text(b))}</p>')
    if full and b.get("description"):
        # Google saw only the site's intro on a book's page (the description is drawn by the script) and left
        # 112 of them "crawled, not indexed" as near copies of one another (Search Console, 2026-12-17)
        lang = e(b.get("description_lang") or "uk")
        lines.append(f'<div class="pre-desc" lang="{lang}">'
                     + "".join(f"<p>{e(p)}</p>" for p in b["description"]) + "</div>")
    if b.get("categories"):
        lines.append(f'<p class="pre-cats">{e(", ".join(b["categories"]))}</p>')
    status = ("Повністю вичитано" + (f": {', '.join(b['reviewers'])}" if b.get("reviewers") else "")
              if b.get("complete") else "Машинний переклад " + (
                  "моделлю " + re.sub(r"\s*\(([^()]+)\)", r" \1", short_models(b["models"])) if b.get("models")
                  else "мовною моделлю") + ", люди його ще вичитують")
    lines.append(f'<p class="pre-status">{e(status)}. Версія {b.get("version", 1)}.</p>')
    files = ", ".join(f'<a href="{e(f["url"])}">{e(f["ext"].upper())}</a> ({size(f.get("size") or 0)})'
                      for f in b.get("files", []))
    if files:
        lines.append(f"<p>Завантажити: {files}</p>")
    lines.append("</article>")
    return "\n".join(lines)


SE_EBOOK = re.compile(r"^https?://(?:www\.)?standardebooks\.org/ebooks/([a-z0-9-]+)/([a-z0-9-]+)")
PAGES = ROOT / ".pages"  # the folders made last time, removed before making them again


NO_AUTHOR = {"anonymous", "various-authors"}  # not one person: no author page


def author_slug(b: dict) -> str:
    m = SE_EBOOK.match(b.get("source") or "")
    return m[1] if m and m[1] not in NO_AUTHOR else ""


def rel_path(b: dict) -> str:
    m = SE_EBOOK.match(b.get("source") or "")
    return f"{m[1]}/{m[2]}" if m else f"book/{b['id']}"


def book_path(b: dict) -> str:
    return f"/{rel_path(b)}/"


def book_url(b: dict) -> str:
    return f"{SITE}{rel_path(b)}/"


def describe(b: dict) -> str:
    """One or two sentences for search results and link previews."""
    by = f" — {b['author']}" if b.get("author") else ""
    orig = f" Оригінал: {b['original']}." if b.get("original") else ""
    cats = f" {', '.join(b['categories'])}." if b.get("categories") else ""
    return f"«{b['title']}»{by}. Український переклад, безкоштовно в EPUB і Markdown.{orig}{cats}"


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def books_html(books: list[dict]) -> str:
    n = len(books)
    head = (f'<p class="pre-count">{n} {plural(n, "книжка", "книжки", "книжок")} українською, безкоштовно, у форматах EPUB і Markdown:</p>'
            if books else '<div class="state">Перші книжки ще вичитуються. Загляньте трохи згодом.</div>')
    return head + "\n" + "\n".join(book_html(b) for b in books)


def aka_text(b: dict) -> str:
    """The other names of the book and its author, as the book's page says them (the same words as index.html)."""
    bits = [f"Трапляється також як {', '.join(f'«{t}»' for t in b['aka_titles'])}"] if b.get("aka_titles") else []
    bits += [f"Автора пишуть також {', '.join(b['aka_authors'])}"] if b.get("aka_authors") else []
    return ". ".join(bits) + "."


def book_ld(b: dict) -> dict:
    book = {"@type": "Book", "name": b["title"], "inLanguage": "uk", "url": book_url(b),
            "bookFormat": "https://schema.org/EBook", "isAccessibleForFree": True,
            "license": "https://creativecommons.org/publicdomain/zero/1.0/"}
    if b.get("aka_titles"):  # «Принцеса і Курді» elsewhere for «Принцеса і Керді»: a search for it finds the book
        book["alternateName"] = b["aka_titles"]
    if b.get("author"):
        book["author"] = {"@type": "Person", "name": b["author"],
                          **({"alternateName": b["aka_authors"]} if b.get("aka_authors") else {})}
    if b.get("cover"):
        book["image"] = b["cover"]
    if b.get("categories"):
        book["genre"] = b["categories"]
    if b.get("original"):
        book["translationOfWork"] = {"@type": "Book", "name": b["original"], "inLanguage": "en"}
    if b.get("date"):
        book["datePublished"] = b["date"][:10]
    return book


def ld_script(data: dict) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{text}</script>'


def jsonld(books: list[dict]) -> str:
    items = [{"@type": "ListItem", "position": n, "item": book_ld(b)} for n, b in enumerate(books, 1)]
    return ld_script({"@context": "https://schema.org", "@type": "ItemList", "name": "Книжки Книгозавра",
                      "numberOfItems": len(books), "itemListElement": items})


def set_meta(page: str, pattern: str, value: str) -> str:
    """Replace the value of one <head> tag, e.g. pattern '<link rel="canonical" href="'."""
    rx = re.compile(re.escape(pattern) + r'[^"]*"')
    if not rx.search(page):
        raise SystemExit(f"index.html has no {pattern}")
    return rx.sub(lambda _: pattern + html.escape(value, quote=True) + '"', page, count=1)


def with_head(template: str, title: str, desc: str, url: str, kind: str, image: str | None) -> str:
    e = html.escape
    page = re.sub(r"<title>.*?</title>", lambda _: f"<title>{e(title)}</title>", template, count=1, flags=re.S)
    page = set_meta(page, '<meta name="description" content="', desc)
    page = set_meta(page, '<link rel="canonical" href="', url)
    page = set_meta(page, '<meta property="og:url" content="', url)
    page = set_meta(page, '<meta property="og:type" content="', kind)
    page = set_meta(page, '<meta property="og:title" content="', title)
    page = set_meta(page, '<meta property="og:description" content="', desc)
    if image:  # a cover is a portrait: a small card, not the wide site banner
        page = set_meta(page, '<meta property="og:image" content="', image)
        page = re.sub(r'\n<meta property="og:image:(width|height|alt)"[^>]*>', "", page)
        page = set_meta(page, '<meta name="twitter:card" content="', "summary")
    return page


BACK = '<p class="pre-count"><a href="/">← Усі книжки Книгозавра</a></p>\n'
LIST_TITLE = '<h2 id="list-title">Книжки</h2>'  # an author's page: their name instead


def toc_html(b: dict) -> str:
    """The book's contents for readers without JavaScript, from <book>/chapters.json (chapters.py writes it;
    the pages themselves are in R2, see worker/); "" for a book without chapter pages."""
    f = ROOT / rel_path(b) / "chapters.json"
    if not f.exists():
        return ""
    e = html.escape
    items = "\n".join(f'<li><a href="/{rel_path(b)}/{c["n"]}/">{e(c["title"])}</a></li>'
                      for c in json.loads(f.read_text(encoding="utf-8")))
    return f'\n<nav class="pre-toc" id="chapters" aria-label="Зміст"><h2>Зміст</h2>\n<ol>\n{items}\n</ol></nav>'


def book_page(template: str, b: dict) -> str:
    """index.html for one book: its own <head> and, for readers without JavaScript, just that book."""
    title = f"{b['title']}" + (f" — {b['author']}" if b.get("author") else "") + " | Книгозавр"
    page = with_head(template, title, describe(b), book_url(b), "book", b.get("cover"))
    page = between(page, BOOKS, BACK + book_html(b, full=True) + toc_html(b))
    page = page.replace("<body>", '<body class="book-page">', 1)  # no site intro: the book at once (see index.html)
    return between(page, JSONLD, ld_script({"@context": "https://schema.org", **book_ld(b)}))


def author_page(template: str, slug: str, books: list[dict]) -> str:
    """index.html for one author: their books."""
    name = books[0].get("author") or slug
    n = len(books)
    title = f"{name}: книжки українською | Книгозавр"
    titles = ", ".join(f"«{b['title']}»" for b in books[:6]) + ("…" if n > 6 else "")
    desc = (f"{name} українською: {n} {plural(n, 'книжка', 'книжки', 'книжок')} безкоштовно в EPUB і Markdown — "
            f"{titles}.")
    page = with_head(template, title, desc, f"{SITE}{slug}/", "profile", books[0].get("cover"))
    if LIST_TITLE not in page:
        raise SystemExit(f"index.html has no {LIST_TITLE}")
    page = page.replace(LIST_TITLE, f'<h2 id="list-title" class="named">{html.escape(name)}</h2>', 1)
    page = between(page, BOOKS, BACK + "\n".join(book_html(b) for b in books))
    items = [{"@type": "ListItem", "position": i, "item": book_ld(b)} for i, b in enumerate(books, 1)]
    return between(page, JSONLD, ld_script({"@context": "https://schema.org", "@type": "ItemList", "name": name,
                                            "numberOfItems": n, "itemListElement": items}))


def between(page: str, marks: tuple[str, str], content: str) -> str:
    start, end = marks
    pattern = re.compile(re.escape(start) + ".*?" + re.escape(end), re.S)
    if not pattern.search(page):
        raise SystemExit(f"index.html has no {start} … {end}")
    return pattern.sub(lambda _: f"{start}\n{content}\n{end}", page, count=1)


def by_author(books: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for b in books:
        if author_slug(b):
            out.setdefault(author_slug(b), []).append(b)
    return out


def write_pages(page: str, books: list[dict]) -> int:
    """The books' and authors' own pages; the folders of the previous run go first (a book taken off the site,
    or an address that changed, must not stay behind)."""
    old = PAGES.read_text(encoding="utf-8").split() if PAGES.exists() else []
    dirs = [(ROOT / rel).resolve() for rel in old]
    dirs = [d for d in dirs if ROOT in d.parents]  # only what we made, never anything outside the repository
    for d in dirs:
        (d / "index.html").unlink(missing_ok=True)
    for d in sorted(dirs, key=lambda d: len(d.parts), reverse=True):  # the deepest first: books, then authors
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            if d.parent != ROOT and not any(d.parent.iterdir()):
                d.parent.rmdir()  # book/<id>/ leaves an empty book/
    made = []
    for slug, theirs in by_author(books).items():
        made.append((slug, author_page(page, slug, theirs)))
    made += [(rel_path(b), book_page(page, b)) for b in books]
    for rel, text in made:
        out = ROOT / rel / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    PAGES.write_text("\n".join(sorted(rel for rel, _ in made)) + "\n", encoding="utf-8")
    return len(made)


def sitemap(books: list[dict], updated: str) -> str:
    urls = [(SITE, updated)]
    # the site's own pages beside the books (hand-written, in this repo): how to proofread, what is translated now
    urls += [(f"{SITE}{page}/", updated) for page in ("join", "progress") if (ROOT / page / "index.html").exists()]
    for slug, theirs in by_author(books).items():
        urls.append((f"{SITE}{slug}/", max((b.get("date") or updated)[:10] for b in theirs)))
    urls += [(book_url(b), (b.get("date") or updated)[:10]) for b in books]
    rows = "\n".join(f"  <url><loc>{html.escape(u)}</loc><lastmod>{d[:10]}</lastmod></url>" for u, d in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + rows + "\n</urlset>\n")


def llms_txt(books: list[dict], updated: str) -> str:
    """llms.txt (llmstxt.org): what the site is and every book with its address, in Markdown, for AI assistants
    that read one file instead of crawling the site. Written from catalog.json, so it is never out of date."""
    chapters = ROOT / "chapters-index.json"
    online = json.loads(chapters.read_text(encoding="utf-8")) if chapters.exists() else {}
    authors = sorted(by_author(books).values(), key=lambda bs: (bs[0].get("author") or "").casefold())
    lines = [
        "# Книгозавр",
        "",
        "> Безкоштовна бібліотека світової класики українською: книжки в суспільному надбанні (переважно зі",
        "> Standard Ebooks), перекладені мовною моделлю MamayLM і вичитувані людьми. Читати онлайн по розділах або",
        "> завантажити EPUB і Markdown, без реєстрації й реклами.",
        "",
        "Free Ukrainian translations of public-domain classics: read online by chapter or download EPUB/Markdown.",
        "",
        f"- Книжок: {len(books)}, авторів: {len(authors)}; оновлено {updated}.",
        "- Переклад машинний (MamayLM, модель для української від INSAIT). Біля кожної книжки сказано, чи її вже",
        "  повністю вичитали люди; кожна нова версія містить схвалені правки.",
        "- Оригінали в суспільному надбанні; переклади вільні (CC0), їх можна читати, копіювати й поширювати.",
        "- Адреси: книжка `/<автор>/<книжка>/`, розділ `/<автор>/<книжка>/<номер>/`, автор `/<автор>/`.",
        "",
        "## Головне",
        "",
        f"- [Усі книжки]({SITE}): пошук за назвою, автором і жанром",
        f"- [Каталог у JSON]({SITE}catalog.json): назва, автор, оригінал, жанри, версія, файли кожної книжки",
        f"- [Нові книжки в Telegram](https://t.me/knyhozavr)",
        "- Помилка в перекладі чи питання: hello@knyhozavr.org",
        "",
        "## Книжки за авторами",
    ]
    groups = [(f"[{bs[0].get('author')}]({SITE}{author_slug(bs[0])}/)", bs) for bs in authors]
    rest = [b for b in books if not author_slug(b)]  # book/<id>/: no author page
    if rest:
        groups.append(("Анонімні твори й книжки кількох авторів", rest))
    for head, theirs in groups:
        lines += ["", f"### {head}", ""]
        for b in sorted(theirs, key=lambda b: b["title"].casefold()):
            bits = [f"оригінал: {b['original']}"] if b.get("original") else []
            bits += [f"інші назви: {', '.join(b['aka_titles'])}"] if b.get("aka_titles") else []
            bits += [", ".join(b["categories"]).lower()] if b.get("categories") else []
            if b["id"] in online:
                bits.append(f"читати онлайн: {online[b['id']]} розд.")
            bits.append("вичитано людьми" if b.get("complete") else "машинний переклад")
            lines.append(f"- [{b['title']}]({book_url(b)}): {'; '.join(bits)}")
    return "\n".join(lines) + "\n"


def short_models(models: str) -> str:
    """As index.html's shortModels: "MamayLM 27B" -> "MamayLM (27B)", both sizes -> "MamayLM (27B, 12B)"."""
    sizes: dict[str, list[str]] = {}
    for m in models.split(","):
        name, *rest = re.sub(r"\s*\(.*?\)", "", m).split() or [""]
        if not name:
            continue
        z = sizes.setdefault(name, [])
        if rest and " ".join(rest) not in z:
            z.append(" ".join(rest))
    return ", ".join(f"{n} ({', '.join(z)})" if z else n for n, z in sizes.items()) or models


def tier(b: dict) -> int:
    """The site's order (as in index.html): read by people, then MamayLM 27B, 27B + 12B, 12B."""
    if b.get("complete"):
        return 0
    if int(b.get("reviewed") or 0):
        return 1
    models = b.get("models") or ""
    has27, has12 = bool(re.search(r"\b27B\b", models, re.I)), bool(re.search(r"\b12B\b", models, re.I))
    return 2 if has27 and not has12 else 3 if has27 else 4 if has12 else 5


def main() -> None:
    catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    books = sorted(catalog.get("books", []), key=lambda b: b.get("date") or "", reverse=True)  # newest first
    books.sort(key=tier)  # stable: newest first within each tier
    updated = (catalog.get("generated_at") or max((b.get("date") or "" for b in books), default=""))[:10]

    index = ROOT / "index.html"
    page = index.read_text(encoding="utf-8")
    page = between(page, BOOKS, books_html(books))
    page = between(page, JSONLD, jsonld(books))
    index.write_text(page, encoding="utf-8")
    made = write_pages(page, books)
    # GitHub Pages answers an unknown address with 404.html: the same page, whose script finds the book or author
    # in catalog.json, so a link works before its page is made (a Telegram post goes out with the release)
    (ROOT / "404.html").write_text(page, encoding="utf-8")
    (ROOT / "sitemap.xml").write_text(sitemap(books, updated), encoding="utf-8")
    maps = ["sitemap.xml"] + sorted(p.name for p in ROOT.glob("sitemap-chapters-*.xml"))  # chapters.py writes those
    (ROOT / "robots.txt").write_text("User-agent: *\nAllow: /\n\n" + "".join(f"Sitemap: {SITE}{m}\n" for m in maps),
                                     encoding="utf-8")
    (ROOT / "llms.txt").write_text(llms_txt(books, updated), encoding="utf-8")
    print(f"prerendered {len(books)} books, {made} pages of books and authors")


if __name__ == "__main__":
    main()
