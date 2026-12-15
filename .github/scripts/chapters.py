"""Every chapter of a book as a page of plain HTML, for people who read online and for crawlers and AI readers
that never open an EPUB: /<author>/<book>/1/, /2/, …, and the book's table of contents in <book>/chapters.json.

Every book of catalog.json whose release has an .md. The text is the book's .uk.md from its release
(the version the site shows); it is cut where the EPUB's files were (the MD marks them "<!-- epub document N -->";
Standard Ebooks keeps a chapter to a file). The imprint, colophon and copyright pages are left out; a page with
little more than a heading ("Частина перша") goes with the chapter after it. Chapters are numbered in order: a
version that adds or drops one moves the numbers after it.

A book readers proofread on the site ("review": true in catalog.json, switched in the app; never a book read as a
whole): beside each chapter, <n>/en.json gives the original of its paragraphs and their chunks in the app, from the
release's <id>.uk.align.json (the app writes it on release; older releases have none, and their pages simply do
without): selecting text on the page shows the paragraph in both languages and lets a reader note a mistake.

Usage: python .github/scripts/chapters.py [--md-dir DIR] [--only ID,ID]   (from the repository root, after
       prerender.py)
       --md-dir: take <id>.uk.md (or <id>/<id>.uk.md) from DIR instead of downloading it (a local try)
       --only:   only these books (a local try)
Env:   SITE (default https://knyhozavr.org/), MD_CACHE (default .md-cache: downloaded MDs, by release tag)
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from prerender import ROOT, SITE, between, book_url, rel_path, short_models  # noqa: E402

CACHE = Path(os.environ.get("MD_CACHE") or ROOT / ".md-cache")
DOC = re.compile(r"<!-- epub document \d+ -->")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
SERVICE = re.compile(r"^(вихідні дані|колофон|перелік ілюстрацій)$|авторськ", re.I)  # not the book's text
EPIGRAPH_BLOCKS, EPIGRAPH_CHARS = 10, 1200  # a heading after at most this much (an epigraph) still opens the chapter
SHORT = 400  # characters of text: a part's title page, a dedication, goes with the next chapter
MAIL = "hello@knyhozavr.org"
REVIEW = "https://review.knyhozavr.org/"  # the app: a reader's note links to the chunk there
STATE = ROOT / ".github" / "chapters-state.json"  # what R2 holds: {book id: {tag, rel, chapters, date, bytes}}
SITEMAPS = "sitemap-chapters"  # sitemap-chapters-1.xml, -2.xml, …: chapter addresses (a sitemap takes 50 000)
PER_SITEMAP = 40_000
LIMIT = int(float(os.environ.get("R2_LIMIT_BYTES") or 9e9))
# Cloudflare Web Analytics, the same snippet as the site's other pages: taken from index.html, so the token lives in
# one place (it is public: every page carries it). Without it people who read online were not counted at all.
_BEACON = re.search(r"<script[^>]*static\.cloudflareinsights\.com/beacon[^>]*></script>",
                    (Path(__file__).resolve().parents[2] / "index.html").read_text(encoding="utf-8"))
BEACON = _BEACON[0] if _BEACON else ""  # R2's free 10 GB: a new book past this waits


# ---------------------------------------------------------------- the MD, cut into chapters


def blocks(text: str) -> list[str]:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip() and not re.fullmatch(r"!\[[^\]]*\]\([^)]*\)", b.strip())]


def chapters(md: str) -> list[dict]:
    """[{title, subtitle, part, blocks}] in order; blocks are MD blocks of the chapter, its own heading first."""
    out: list[dict] = []
    carry: list[str] = []  # a short page waiting for the next chapter
    for doc in DOC.split(md)[1:]:
        bs = blocks(doc)
        if not bs:
            continue
        # the chapter's heading: first, or after a short epigraph ("The Water-Babies" opens every chapter with one)
        at = next((i for i, b in enumerate(bs[:EPIGRAPH_BLOCKS]) if HEADING.match(b)), -1)
        if at > 0 and len(" ".join(bs[:at])) > EPIGRAPH_CHARS:
            at = -1  # text before it: not an epigraph
        head = HEADING.match(bs[at]) if at >= 0 else None
        title = head[2].strip() if head else ""
        if title and SERVICE.search(title):
            continue
        if not head and len(" ".join(bs)) >= SHORT:
            # text without a heading of its own: a play or a journal in one file after its title page ("Птахи",
            # "Щоденник року чуми") is a chapter under that title; with no title page it goes on the chapter before
            # it. Carried on, it went into the next heading's chapter: the whole book became "Примітки".
            heads = [HEADING.match(b) for b in carry if HEADING.match(b)]
            if heads or not out:
                title = heads[-1][2].strip() if heads else ""
                out.append({"title": title, "subtitle": "", "part": "", "blocks": carry + bs,
                            "epigraph": (len(carry), len(carry))})
            else:
                out[-1]["blocks"] += carry + bs
            carry = []
            continue
        if not head or len(" ".join(bs)) < SHORT:
            carry += bs
            continue
        subtitle, nxt = "", at + 1
        if (len(bs) > nxt and not HEADING.match(bs[nxt]) and len(bs[nxt]) <= 90 and "↩" not in bs[nxt]
                and not re.search(r"[.!?…:;»”]$", bs[nxt])):
            subtitle = bs[nxt]  # Standard Ebooks: "## I" and the chapter's title under it; not a note's back-link
        part = next((HEADING.match(b)[2] for b in carry if HEADING.match(b)), "")
        out.append({"title": title, "subtitle": subtitle, "part": part, "blocks": carry + bs,
                    "epigraph": (len(carry), len(carry) + max(at, 0))})  # blocks [from, to): the motto above the heading
        carry = []
    if carry and out:
        out[-1]["blocks"] += carry
    return out


def inline(text: str) -> str:
    t = html.escape(text, quote=False)
    t = re.sub(r"\*\*(\S(?:.*?\S)?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(\S(?:.*?\S)?)\*(?![\w*])", r"<em>\1</em>", t)
    t = re.sub(r"(?<![\w_])_(\S(?:.*?\S)?)_(?![\w_])", r"<em>\1</em>", t)
    return t.replace("\n", "<br>\n")


class Aligner:
    """Finds each MD block's row in the release's paragraph map, walking forward: the map has the .md's
    blocks in order, and a block it lacks (the thanks the release adds) is passed over."""

    AHEAD = 300

    def __init__(self, rows: list[dict] | None):
        # a block with a blank line inside (a stanza under its number) is several blocks of the .md: each of them
        # finds the same chunk and original
        self.rows = [{**r, "uk": part} for r in rows or [] for part in r["uk"].split("\n\n") if part.strip()]
        self.at = 0

    def find(self, block: str) -> dict | None:
        m = HEADING.match(block)
        text = (m[2] if m else block).strip()
        for i in range(self.at, min(self.at + self.AHEAD, len(self.rows))):
            if self.rows[i]["uk"].strip() == text:
                self.at = i + 1
                return self.rows[i]
        return None


def render(ch: dict, align: Aligner | None = None, found: dict | None = None) -> str:
    """The chapter's text as HTML; its own heading (and title line) are the page's <h1>, not repeated.
    With `align`, `found` gets {paragraph number: {k, en}} for the paragraphs the map has."""
    out, k = [], 0  # k numbers the paragraphs, so a report or a link can point at one: #p-12
    own = next((i for i, b in enumerate(ch["blocks"]) if HEADING.match(b) and HEADING.match(b)[2] == ch["title"]), -1)
    epi, ep = False, ch.get("epigraph", (0, 0))  # inside the epigraph: a motto set above the chapter's heading
    for i, b in enumerate(ch["blocks"]):
        row = align.find(b) if align else None
        if i == own or (ch["subtitle"] and i == own + 1 and b == ch["subtitle"]):
            continue
        if HEADING.match(b) and HEADING.match(b)[2] in {ch["part"], ch.get("book_title")} - {"", None}:
            continue  # the part is shown above the title; the book's own title (a title page) not at all
        m = HEADING.match(b)
        want = ep[0] <= i < ep[1] and not m
        if want != epi:
            out.append('<div class="epigraph">' if want else "</div>")
            epi = want
        if m:
            out.append(f"<h2>{inline(m[2])}</h2>")
        elif b.startswith(">"):
            k += 1
            if row and found is not None:
                found[k] = {"k": row["k"], "en": row["en"]}
            out.append(f'<blockquote id="p-{k}">{inline(re.sub(r"^> ?", "", b, flags=re.M))}</blockquote>')
        else:
            k += 1
            cls = ""
            if epi and re.fullmatch(r"[⋮…*· ]+", b):
                cls = ' class="gap"'  # lines left out of the quoted poem
            elif epi and i + 1 == ep[1] and len(b) <= 80 and not re.search(r"[.!?…:;,]$", b) and not b.startswith(("«", "„", '"')):
                cls = ' class="by"'  # the quote's author: "Вордсворт"
            out.append(f'<p id="p-{k}"{cls}>{inline(b)}</p>')
        if row and found is not None and not m:
            found[k] = {"k": row["k"], "en": row["en"]}
    if epi:
        out.append("</div>")
    return "\n".join(out)


def label(ch: dict) -> str:
    return f"{ch['title']}. {ch['subtitle']}" if ch["subtitle"] else ch["title"]


# ---------------------------------------------------------------- pages


CSS = """
:root { --bg:#f7f4ec; --panel:#fffdf8; --text:#22201b; --muted:#736d60; --line:#e3ddcf; --accent:#2f6b4f; color-scheme:light; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg:#161714; --panel:#1f201c; --text:#ebe7dc; --muted:#a39d8f; --line:#34352f; --accent:#7ccaa0; color-scheme:dark; } }
:root[data-theme="dark"] { --bg:#161714; --panel:#1f201c; --text:#ebe7dc; --muted:#a39d8f; --line:#34352f; --accent:#7ccaa0; color-scheme:dark; }
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--bg); color: var(--text); font: 16px/1.55 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
a { color: var(--accent); }
.wrap { max-width: 960px; margin: 0 auto; padding: 0 clamp(16px, 4vw, 32px); }
.top { display: flex; align-items: center; gap: 10px; padding: 18px 0; border-bottom: 1px solid var(--line); }
.top a.brand { display: inline-flex; align-items: center; gap: 10px; color: var(--text); text-decoration: none; font: 700 20px/1 "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif; }
.top img { border-radius: 8px; }
.tools { margin-left: auto; display: flex; gap: 6px; }
.tools button { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; padding: 4px 12px; font: 500 14px/1 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: var(--muted); background: var(--panel); border: 1px solid var(--line); border-radius: 999px; cursor: pointer; }
.tools button:hover { color: var(--text); }
.tools .ic { font-size: 16px; }
.tools .fz { min-width: 40px; justify-content: center; padding: 4px 10px; font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif; font-weight: 600; }
.tools .fz:disabled { opacity: .4; cursor: default; }
.lamp .glow { opacity: 0; transition: opacity .25s; }
.lamp .shade { transition: fill .25s; }
[data-mode="light"] .lamp { color: #c98d12; }
[data-mode="light"] .lamp .shade { fill: color-mix(in srgb, #f2b630 45%, transparent); }
[data-mode="light"] .lamp .glow { opacity: 1; }
.lamp .cord { transform-box: view-box; transform-origin: 16.6px 11.4px; }
.pull .lamp .cord { animation: lamp-pull .45s ease-out; }
@keyframes lamp-pull { 0% { transform: translateY(0); } 30% { transform: translateY(3px); } 60% { transform: translateY(-1px); } 80% { transform: translateY(.5px); } 100% { transform: translateY(0); } }
@media (prefers-reduced-motion: reduce) { .pull .lamp .cord { animation: none; } }
/* switching the theme: a slow cross-fade (View Transitions); elsewhere the colours fade */
::view-transition-old(root), ::view-transition-new(root) { animation-duration: .7s; animation-timing-function: ease-in-out; }
html.theme-fade, html.theme-fade * { transition: background-color .7s ease-in-out, color .7s ease-in-out, border-color .7s ease-in-out, fill .7s ease-in-out !important; }
@media (max-width: 520px) { .tools .tx { display: none; } }
/* reading mode (the full-screen button): only the text and the pager */
html.focus .top .brand, html.focus .crumbs, html.focus .note, html.focus .foot, html.focus .part { display: none; }
html.focus .tools { position: fixed; top: max(10px, env(safe-area-inset-top)); right: 10px; z-index: 6; }  /* always there, never fading */
html.focus .tools button { box-shadow: 0 2px 10px rgb(0 0 0 / .18); }
html.focus .top { padding: 0; border: 0; }
html.focus main { padding-top: 24px; }
html.focus body { background: var(--panel); }
html.focus .wrap { max-width: 760px; }  /* a book's measure: ~70 characters a line */
html.focus .text { font-size: calc(20.5px * var(--fz, 1)); }
@media (max-width: 560px) {  /* a phone: no hover, so the buttons (icons only) stay on screen, solid enough to see */
  html.focus .text { font-size: calc(19px * var(--fz, 1)); }
  html.focus .tools { top: max(8px, env(safe-area-inset-top)); right: 8px; }
  html.focus .tools button { min-height: 38px; min-width: 38px; justify-content: center; padding: 4px 10px; }
  html.focus main { padding-top: 40px; }  /* the first lines start below the buttons */
}
.crumbs { margin: 18px 0 0; font-size: 14px; color: var(--muted); }
.crumbs a { color: var(--muted); }
.part { margin: 28px 0 0; color: var(--muted); font-size: 14px; text-transform: uppercase; letter-spacing: .06em; }
h1 { margin: 10px 0 0; font: 700 34px/1.15 "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif; }
h1 small { display: block; margin-top: 8px; font-size: 22px; font-weight: 600; color: var(--muted); }
.note { margin: 16px 0 0; padding: 10px 14px; font-size: 14px; line-height: 1.6; color: var(--muted); background: var(--panel); border: 1px solid var(--line); border-radius: 10px; }
.note b { color: var(--text); font-weight: 600; } .note .where { white-space: nowrap; opacity: .8; }
.text { margin: 28px 0 0; font: calc(19px * var(--fz, 1))/1.7 "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif; }  /* --fz: the reader's A−/A+ */
.text p { margin: 0 0 .9em; }
.text h2 { margin: 1.6em 0 .6em; font-size: 1.16em; }
.text [id^="p-"] { scroll-margin-top: 24px; }
html.focus .text [id^="p-"] { scroll-margin-top: 64px; }  /* below the buttons */
.text [id^="p-"]:target { animation: here 3s ease-out; }  /* «Продовжити читання» landed here */
@keyframes here { from { background: color-mix(in srgb, var(--accent) 24%, transparent); } }
.text blockquote { margin: 0 0 .9em; padding-left: 16px; border-left: 3px solid var(--line); color: var(--muted); }
.epigraph { margin: 0 0 2em auto; max-width: 30em; padding-left: 1.2em; font-size: .9em; font-style: italic; color: var(--muted); border-left: 2px solid var(--line); }
.epigraph p { margin: 0 0 .6em; }
.epigraph .by { font-style: normal; font-variant: small-caps; letter-spacing: .03em; text-align: right; margin-bottom: 1.2em; }
.epigraph .by::before { content: "— "; }
.epigraph .gap { text-align: center; font-style: normal; }
.pager { display: flex; justify-content: space-between; gap: 12px; margin: 32px 0 0; padding: 16px 0; border-top: 1px solid var(--line); flex-wrap: wrap; }
.pager a, .pager span { min-height: 44px; display: inline-flex; align-items: center; }
.pager .off { color: var(--muted); }
.foot { padding: 8px 0 48px; font-size: 14px; color: var(--muted); display: flex; gap: 8px 20px; flex-wrap: wrap; }
@media (max-width: 560px) { h1 { font-size: 28px; } .text { font-size: calc(18px * var(--fz, 1)); } }
.text [id^="p-"]:target { background: color-mix(in srgb, var(--accent) 16%, transparent); border-radius: 6px; }
.report { position: absolute; z-index: 5; display: none; padding: 8px 14px; border: 0; border-radius: 999px; background: var(--accent); color: var(--bg); font: 600 14px/1.2 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; box-shadow: 0 4px 14px rgb(0 0 0 / .25); white-space: nowrap; cursor: pointer; }
.sheet { position: fixed; inset: auto 0 0 0; z-index: 10; display: flex; justify-content: center; padding: 0 8px 8px; }
.sheet[hidden], .basket[hidden] { display: none; }
/* while scrolling: a moment's button to the top (scrolling up) or the end (scrolling down) */
.jump { position: fixed; right: 14px; bottom: calc(14px + env(safe-area-inset-bottom)); z-index: 8; width: 44px; height: 44px; display: grid; place-items: center; padding: 0; font: 600 20px/1 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: var(--text); background: var(--panel); border: 1px solid var(--line); border-radius: 50%; box-shadow: 0 4px 14px rgb(0 0 0 / .2); cursor: pointer; opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity .25s, transform .25s; }
.jump.on { opacity: .92; transform: none; pointer-events: auto; }
.jump:hover { opacity: 1; color: var(--accent); }
body:has(.basket:not([hidden])) .jump { bottom: calc(76px + env(safe-area-inset-bottom)); }  /* above the notes basket */
@media (prefers-reduced-motion: reduce) { .jump { transition: none; } }
/* the note sheet: the two paragraphs scroll, the note and its buttons always stay in view */
.sheet-in { width: min(900px, 100%); max-height: min(70vh, 70dvh); display: flex; flex-direction: column; overflow: hidden; padding: 14px 16px; background: var(--panel); border: 1px solid var(--line); border-radius: 14px; box-shadow: 0 -6px 30px rgb(0 0 0 / .25); }
.sheet-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.sheet-head, .sheet textarea, .sheet-actions { flex: none; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; flex: 1 1 auto; min-height: 60px; overflow: auto; overscroll-behavior: contain; }
@media (max-width: 700px) { .pair { grid-template-columns: 1fr; gap: 6px; } }
.pair small { color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .05em; }
.pair p { margin: 4px 0 0; font: 16px/1.55 "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif; }
.pair .en { color: var(--muted); }
.pair mark { background: color-mix(in srgb, var(--accent) 30%, transparent); color: inherit; border-radius: 3px; }
.sheet textarea { width: 100%; margin: 12px 0 0; max-height: 25vh; padding: 8px 10px; font: inherit; color: var(--text); background: var(--bg); border: 1px solid var(--line); border-radius: 8px; resize: vertical; }
.sheet-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
.sheet button, .basket button { min-height: 40px; padding: 6px 14px; font: 600 14px/1.2 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: var(--text); background: var(--bg); border: 1px solid var(--line); border-radius: 999px; cursor: pointer; }
.sheet button.primary, .basket button.primary { color: var(--bg); background: var(--accent); border-color: var(--accent); }
.sheet button.x, .basket button.x { min-height: 32px; padding: 2px 10px; border: 0; background: none; color: var(--muted); }
.sheet button.close { width: 44px; height: 44px; min-height: 44px; padding: 0; margin: -6px -8px -6px 0; display: grid; place-items: center; font-size: 22px; line-height: 1; color: var(--text); background: var(--bg); border: 1px solid var(--line); border-radius: 50%; }  /* easy to hit, also with a thumb */
.sheet button.close:hover { color: var(--accent); border-color: var(--accent); }
.basket { position: fixed; right: 12px; bottom: 12px; z-index: 9; max-width: min(420px, calc(100vw - 24px)); }
.basket-in { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; box-shadow: 0 6px 24px rgb(0 0 0 / .2); }
.basket summary { padding: 10px 16px; font-weight: 600; color: var(--accent); cursor: pointer; list-style: none; }
.basket ol { margin: 0; padding: 0 12px 0 32px; max-height: 40vh; overflow: auto; font-size: 14px; }
.basket li { display: flex; justify-content: space-between; gap: 8px; padding: 6px 0; border-top: 1px solid var(--line); }
.basket li small { display: block; color: var(--muted); }
.basket .sheet-actions { padding: 0 12px 12px; }
.basket.flash .basket-in { animation: flash .6s; }
@keyframes flash { 50% { transform: scale(1.06); } }
"""

# Select text in the chapter: a button opens a sheet with the paragraph in Ukrainian (the selection marked) and,
# when en.json has it, in the original; a reader adds a note to a basket kept in the browser (localStorage) and
# sends all the notes in one letter, like the comments of a review on GitHub. Each note links the paragraph on
# the site and its chunk in the app.
# Every chapter page: the theme switch (light or dark, kept in localStorage under the key the site's own
# pages read too) and the reading mode: only the text, on the whole screen where the browser allows it (an iPhone
# does not for a page: there it is the reading mode alone).
READER_JS = r"""
(() => { // where the reader got to, kept in this browser only: «Продовжити читання» on the home page and the book's page
  const art = document.querySelector("article.text[data-book]");
  if (!art) return;
  const KEY = "knyhozavr-reading", KEEP = 20, id = art.dataset.book, n = +art.dataset.chapter, of = +art.dataset.of || 0;
  const paras = [...art.querySelectorAll('[id^="p-"]')];
  let stayed = false; // a glance (opened and closed at once) is not reading
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (_) { return {}; } };
  const here = () => { // the paragraph being read: the last one that starts above a quarter of the screen
    const line = innerHeight * 0.25;
    let i = -1;
    for (let k = 0; k < paras.length; k++) { if (paras[k].getBoundingClientRect().top <= line) i = k; else break; }
    return i;
  };
  // where the reader is, comparable across chapters: further on is a bigger number
  const spot = (ch, i) => ch * 1e6 + i;
  const savedSpot = (r) => r && r.n ? spot(r.n, paras.findIndex((p) => p.id === r.p)) : -1;
  // `back`: a move back is kept only once the reader stays there (BACK_MS without scrolling): scrolling up to
  // the menu, or ↑ to the top, on the way home is not where they stopped reading
  const save = (back) => {
    if (!stayed) return;
    const all = load(), i = here(), mine = all[id];
    if (!back && mine && (mine.n > n || (mine.n === n && spot(n, i) < savedSpot(mine)))) return; // behind it
    const room = document.documentElement.scrollHeight - innerHeight;
    const done = room > 0 ? Math.min(1, Math.max(0, scrollY / room)) : 1;
    if (of && n === of && done > 0.97) delete all[id]; // the end of the book: nothing to go on with
    else all[id] = { path: location.pathname, p: i >= 0 ? paras[i].id : "", n, of, label: art.dataset.label || "",
      title: art.dataset.title || "", pct: of ? Math.round(100 * (n - 1 + done) / of) : 0, at: Date.now() };
    for (const k of Object.keys(all).sort((a, b) => all[b].at - all[a].at).slice(KEEP)) delete all[k];
    try { localStorage.setItem(KEY, JSON.stringify(all)); } catch (_) {}
  };
  const BACK_MS = 6000;
  let t = 0, tb = 0;
  addEventListener("scroll", () => {
    stayed = true;
    clearTimeout(t); t = setTimeout(() => save(false), 1200);
    clearTimeout(tb); tb = setTimeout(() => save(true), BACK_MS);
  }, { passive: true });
  setTimeout(() => { stayed = true; save(false); }, 8000);
  addEventListener("pagehide", () => save(false));
  document.addEventListener("visibilitychange", () => { if (document.hidden) save(false); });
})();
(() => { // while scrolling: ↑ to the top when going up, ↓ to the end when going down; gone after a moment of stillness
  const b = document.createElement("button");
  b.type = "button"; b.className = "jump";
  document.body.append(b);
  let last = scrollY, dir = 0, timer = 0, held = false;
  const hide = () => { if (!held) b.classList.remove("on"); };
  addEventListener("scroll", () => {
    const y = scrollY, d = Math.sign(y - last); last = y;
    if (!d) return;
    const room = document.documentElement.scrollHeight - innerHeight;
    const far = d < 0 ? y > 600 : room - y > 600; // nothing to jump over near the top or the end
    if (!far) { b.classList.remove("on"); return; }
    if (d !== dir) { dir = d; b.textContent = d < 0 ? "↑" : "↓"; b.setAttribute("aria-label", d < 0 ? "На початок" : "У кінець"); }
    b.classList.add("on");
    clearTimeout(timer); timer = setTimeout(hide, 1500);
  }, { passive: true });
  b.addEventListener("pointerenter", () => { held = true; });
  b.addEventListener("pointerleave", () => { held = false; clearTimeout(timer); timer = setTimeout(hide, 800); });
  b.addEventListener("click", () => {
    const smooth = matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
    scrollTo({ top: dir < 0 ? 0 : document.documentElement.scrollHeight, behavior: smooth });
    b.classList.remove("on");
  });
})();
(() => {
  const tb = document.getElementById("theme"), fb = document.getElementById("full");
  // the text's size, A− / A+: a step of the reader's own, kept for the whole site (set before paint in <head>)
  const SIZES = [0.85, 0.92, 1, 1.1, 1.2, 1.32, 1.45], FONT = "knyhozavr-font";
  const sm = document.getElementById("smaller"), bg = document.getElementById("bigger");
  const fzNow = () => { const v = parseFloat(document.documentElement.style.getPropertyValue("--fz")) || 1;
    return SIZES.reduce((best, x, i) => Math.abs(x - v) < Math.abs(SIZES[best] - v) ? i : best, 2); };
  const fzSet = (i) => { const v = SIZES[i], r = document.documentElement;
    if (v === 1) r.style.removeProperty("--fz"); else r.style.setProperty("--fz", String(v));
    try { if (v === 1) localStorage.removeItem(FONT); else localStorage.setItem(FONT, String(v)); } catch (_) {}
    sm.disabled = i === 0; bg.disabled = i === SIZES.length - 1; };
  if (sm && bg) {
    fzSet(fzNow());
    sm.addEventListener("click", () => fzSet(Math.max(0, fzNow() - 1)));
    bg.addEventListener("click", () => fzSet(Math.min(SIZES.length - 1, fzNow() + 1)));
  }
  // light or dark: until a reader picks one, the system's; a click picks the other one and keeps it for the whole site
  const root = document.documentElement, KEY = "knyhozavr-theme";
  const LABEL = { light: "Світла", dark: "Темна" };
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const now = () => root.dataset.theme || (dark.matches ? "dark" : "light");
  const show = () => { const m = now(); tb.dataset.mode = m; tb.querySelector(".tx").textContent = LABEL[m];
    tb.setAttribute("aria-label", "Тема: " + LABEL[m] + " (натисніть, щоб змінити)"); };
  tb.addEventListener("click", () => {
    const next = now() === "dark" ? "light" : "dark";
    tb.classList.remove("pull"); void tb.offsetWidth; tb.classList.add("pull"); // the cord is pulled
    const apply = () => { root.dataset.theme = next; show(); };
    try { localStorage.setItem(KEY, next); } catch (_) {}
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return apply();
    if (document.startViewTransition) { // the old theme dissolves into the new one, the whole page at once
      setTimeout(() => document.startViewTransition(apply), 140);
      return;
    }
    root.classList.add("theme-fade"); setTimeout(apply, 140); setTimeout(() => root.classList.remove("theme-fade"), 1000);
  });
  tb.addEventListener("animationend", () => tb.classList.remove("pull"));
  dark.addEventListener("change", show); // the system switched (e.g. at sunset) and nothing is picked
  // the button keeps one width whatever its label: measured once with the longest one
  const fit = (btn, labels) => { const t = btn.querySelector(".tx"), was = t.textContent; let w = 0;
    for (const l of labels) { t.textContent = l; w = Math.max(w, t.getBoundingClientRect().width); }
    t.textContent = was; if (w) { t.style.minWidth = Math.ceil(w) + "px"; t.style.textAlign = "center"; } };
  fit(tb, Object.values(LABEL));
  fit(fb, ["На весь екран", "Вийти"]);
  show();
  // The reading mode stays on from chapter to chapter (this tab only). The browser leaves full screen on every
  // page change and lets a page back in only on a click, so the next chapter opens in the reading mode alone.
  const can = !!(root.requestFullscreen && document.fullscreenEnabled);
  let leaving = false;
  addEventListener("beforeunload", () => { leaving = true; });
  document.addEventListener("click", (e) => { if (e.target.closest && e.target.closest("a[href]")) leaving = true; }, true);
  const setFocus = (on) => {
    root.classList.toggle("focus", on);
    try { on ? sessionStorage.setItem("knyhozavr-focus", "1") : sessionStorage.removeItem("knyhozavr-focus"); } catch (_) {}
    fb.querySelector(".ic").textContent = on ? "✕" : "⛶";
    fb.querySelector(".tx").textContent = on ? "Вийти" : "На весь екран";
  };
  fb.addEventListener("click", () => {
    const on = !root.classList.contains("focus");
    setFocus(on);
    if (can) { if (on) root.requestFullscreen().catch(() => {}); else if (document.fullscreenElement) document.exitFullscreen(); }
  });
  if (root.classList.contains("focus")) setFocus(true); // came on from the previous chapter: the button says "Вийти"
  document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && !leaving) setFocus(false); });
  document.addEventListener("keydown", (e) => {
    if (!root.classList.contains("focus") || e.altKey || e.ctrlKey || e.metaKey) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable) return;
    if (document.querySelector(".sheet:not([hidden])")) return; // Esc and the arrows belong to the open note first
    if (e.key === "Escape" && !document.fullscreenElement) setFocus(false);
    const a = e.key === "ArrowLeft" ? document.querySelector('.pager a[rel="prev"]')
      : e.key === "ArrowRight" ? document.querySelector('.pager a[rel="next"]') : null;
    if (a) { leaving = true; location.href = a.href; }
  });
})();
"""


JS = r"""
(() => {
  const text = document.querySelector(".text"), base = document.getElementById("report-link");
  if (!text || !base || !window.getSelection) return;
  const MAIL = base.href.split("?")[0], REVIEW = "__REVIEW__", KEY = "knyhozavr-notes", MAX_URL = 7000;
  const d = text.dataset, page = location.origin + location.pathname;
  const el = (tag, attrs = {}, ...kids) => { const n = Object.assign(document.createElement(tag), attrs); n.append(...kids); return n; };
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; } };
  const save = (xs) => { localStorage.setItem(KEY, JSON.stringify(xs)); basket(); };
  let en = null; // the chapter's originals, fetched at the first selection
  const originals = () => en || (en = fetch("en.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({})));

  // the whole sentences the selection touches, so the note shows where the mistake is
  const sentences = (range, block) => {
    const all = block.textContent, pre = document.createRange();
    pre.selectNodeContents(block); pre.setEnd(range.startContainer, range.startOffset);
    const from = pre.toString().length, to = from + range.toString().length;
    let a = from, b = to;
    while (a > 0 && !/[.!?…]\s/.test(all.slice(a - 2, a))) a--;
    while (b < all.length && !/[.!?…]/.test(all[b - 1] || "")) b++;
    return { all, from, to, sentence: all.slice(a, b).trim().slice(0, 800) };
  };

  const pill = el("button", { type: "button", className: "report", textContent: "✎ Помилка?" });
  document.body.append(pill);
  let picked = null;
  const hide = () => { pill.style.display = "none"; };
  let timer;
  document.addEventListener("selectionchange", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const sel = getSelection();
      if (!sel.rangeCount || sel.isCollapsed || !sel.toString().trim()) return hide();
      const range = sel.getRangeAt(0);
      const block = range.startContainer.parentElement?.closest("[id^='p-']");
      if (!block || !text.contains(block)) return hide();
      picked = { block, ...sentences(range, block), text: sel.toString().trim().replace(/\s+/g, " ").slice(0, 300) };
      originals();
      const r = range.getBoundingClientRect();
      pill.style.display = "block";
      const w = pill.offsetWidth, x = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), innerWidth - w - 8);
      pill.style.left = `${x + scrollX}px`;
      pill.style.top = `${r.bottom + scrollY + 10}px`; // under the selection: phones put their own menu above it
    }, 250);
  });
  pill.addEventListener("mousedown", (e) => e.preventDefault()); // keep the selection on a desktop
  pill.addEventListener("click", () => picked && openSheet(picked));
  // On a phone the first tap would only drop the selection and its menu, and the click came with the second one:
  // the touch itself opens the note, and holding it back keeps the selection (and no click follows).
  pill.addEventListener("touchstart", (e) => { e.preventDefault(); if (picked) openSheet(picked, true); }, { passive: false });

  // ---- the sheet: the paragraph in both languages and the note
  const sheet = el("div", { className: "sheet", hidden: true, role: "dialog", ariaLabel: "Зауваження до перекладу" });
  document.body.append(sheet);
  const close = () => { sheet.hidden = true; };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });

  async function openSheet(p, touch = false) {
    hide();
    const n = p.block.id.slice(2), orig = (await originals())[n];
    const uk = el("p", { className: "uk" }, p.all.slice(0, p.from), el("mark", {}, p.all.slice(p.from, p.to)), p.all.slice(p.to));
    const note = el("textarea", { rows: 2, placeholder: "Як має бути або що не так (необов'язково)" });
    const item = () => ({
      book: d.book, title: d.title, chapter: +d.chapter, label: d.label, p: +n, k: orig?.k || "",
      url: `${page}#p-${n}`, sentence: p.sentence, picked: p.text, note: note.value.trim(), at: Date.now(),
    });
    const add = el("button", { type: "button", className: "primary", textContent: "＋ До листа" });
    add.onclick = () => { save([...load(), item()]); getSelection().removeAllRanges(); close(); flash(); };
    const now = el("button", { type: "button", textContent: "✉ Надіслати одразу" });
    now.onclick = () => { location.href = letter([item()]).href; close(); };
    const shut = el("button", { type: "button", className: "x close", textContent: "✕", ariaLabel: "Закрити", title: "Закрити (Esc)" });
    shut.onclick = close;
    sheet.replaceChildren(el("div", { className: "sheet-in" },
      el("div", { className: "sheet-head" }, el("b", {}, `Абзац ${n}`), shut),
      el("div", { className: "pair" },
        el("div", {}, el("small", {}, "Переклад"), uk),
        orig ? el("div", { lang: "en" }, el("small", {}, "Оригінал"), el("p", { className: "en" }, orig.en)) : ""),
      note, el("div", { className: "sheet-actions" }, add, now)));
    sheet.hidden = false;
    // not on a phone: the keyboard would take half the screen before the reader even saw the original
    if (!touch) note.focus({ preventScroll: true });
  }

  // ---- the letter: all the notes, as many as fit in a mailto link; the rest wait for the next one
  function letter(all) {
    const one = (x, i) => [
      `${i + 1}. «${x.title}», ${x.label}, абзац ${x.p}`,
      `   Речення: «${x.sentence}»`, `   Помилка: «${x.picked}»`,
      x.note ? `   Як має бути: ${x.note}` : "", `   ${x.url}`,
      x.k ? `   У застосунку: ${REVIEW}?book=${encodeURIComponent(x.book)}&chunk=${encodeURIComponent(x.k)}` : "",
    ].filter(Boolean).join("\n");
    let sent = [], href = "";
    for (const x of all) {
      const tryList = [...sent, x];
      const books = [...new Set(tryList.map((y) => y.title))];
      const subject = `Помилки в перекладі: ${books.join(", ")} (${tryList.length})`;
      const body = tryList.map(one).join("\n\n") + "\n";
      const h = `${MAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
      if (h.length > MAX_URL && sent.length) break;
      sent = tryList; href = h;
    }
    return { href, sent };
  }

  // ---- the basket: a button in the corner with the count
  const bar = el("div", { className: "basket", hidden: true });
  document.body.append(bar);
  function basket() {
    const xs = load();
    bar.hidden = !xs.length;
    if (!xs.length) return;
    const list = el("ol", {}, ...xs.map((x, i) => el("li", {},
      el("span", {}, `«${x.picked}»`, el("small", {}, ` ${x.title}, ${x.label}, абзац ${x.p}${x.note ? " · " + x.note : ""}`)),
      Object.assign(el("button", { type: "button", className: "x", textContent: "✕", ariaLabel: "Прибрати" }),
        { onclick: () => save(load().filter((_, j) => j !== i)) }))));
    const send = el("button", { type: "button", className: "primary", textContent: "✉ Надіслати листом" });
    send.onclick = () => {
      const { href, sent } = letter(xs);
      location.href = href;
      const left = load().filter((x) => !sent.some((y) => y.at === x.at));
      setTimeout(() => save(left), 500); // what did not fit goes in the next letter
    };
    const clear = el("button", { type: "button", textContent: "Очистити" });
    clear.onclick = () => save([]);
    const panel = el("details", { className: "basket-in", open: bar.querySelector("details")?.open || false },
      el("summary", {}, `✉ Зауваження: ${xs.length}`), list,
      el("div", { className: "sheet-actions" }, send, clear));
    bar.replaceChildren(panel);
  }
  const flash = () => { bar.classList.remove("flash"); void bar.offsetWidth; bar.classList.add("flash"); };
  addEventListener("storage", (e) => e.key === KEY && basket()); // notes added in another tab
  basket();
})();
""".replace("__REVIEW__", REVIEW)


def mailto(b: dict, ch: dict, n: int) -> str:
    subject = f"Помилка: {b['title']}, розділ {n} ({label(ch)}), v{b.get('version', 1)}"
    body = f"Сторінка: {book_url(b)}{n}/\n\nДе помилка (речення) і як має бути:\n"
    return f"mailto:{MAIL}?subject={urllib.parse.quote(subject)}&body={urllib.parse.quote(body)}"


def chapter_page(b: dict, chs: list[dict], n: int, body: str) -> str:
    e = html.escape
    ch = chs[n - 1]
    base = f"/{rel_path(b)}/"
    url = f"{book_url(b)}{n}/"
    by = f" — {b['author']}" if b.get("author") else ""
    title = f"«{b['title']}», {label(ch)}{by} українською | Книгозавр"
    first = next((x for x in ch["blocks"] if not HEADING.match(x) and x != ch["subtitle"]), "")
    desc = re.sub(r"\s+", " ", first)[:155].rstrip() + ("…" if len(first) > 155 else "")
    epub = next((f for f in b.get("files", []) if f.get("ext") == "epub"), None)
    model = re.sub(r"\s*\(([^()]+)\)", r" \1", short_models(b.get("models") or ""))  # "MamayLM (27B)" -> "MamayLM 27B"
    status = ("<b>Переклад вичитали люди.</b>" if b.get("complete")
              else f"<b>Машинний переклад</b> {'моделлю ' + e(model) if model else 'мовною моделлю'}, люди його ще вичитують.")
    prev = f'<a href="{base}{n - 1}/" rel="prev">← {e(label(chs[n - 2]))}</a>' if n > 1 else '<span class="off">← початок книжки</span>'
    nxt = f'<a href="{base}{n + 1}/" rel="next">{e(label(chs[n]))} →</a>' if n < len(chs) else '<span class="off">кінець книжки</span>'
    ld = {"@context": "https://schema.org", "@type": "Chapter", "name": label(ch), "position": n, "url": url,
          "inLanguage": "uk", "isPartOf": {"@type": "Book", "name": b["title"], "url": book_url(b),
                                            **({"author": {"@type": "Person", "name": b["author"]}} if b.get("author") else {})}}
    crumbs = [f'<a href="/">Книгозавр</a>']
    author_link = b.get("author_url")
    if b.get("author"):
        crumbs.append(f'<a href="{e(author_link)}">{e(b["author"])}</a>' if author_link else e(b["author"]))
    crumbs.append(f'<a href="{base}">{e(b["title"])}</a>')
    crumbs.append(f'<a href="{base}#chapters">зміст</a>')
    return f"""<!DOCTYPE html>
<html lang="uk">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(desc, quote=True)}">
<script>try{{var r=document.documentElement,t=localStorage.getItem("knyhozavr-theme");if(t)r.dataset.theme=t;if(sessionStorage.getItem("knyhozavr-focus"))r.classList.add("focus");var z=localStorage.getItem("knyhozavr-font");if(z)r.style.setProperty("--fz",z)}}catch(_){{}}</script>
<link rel="canonical" href="{e(url)}">
{f'<link rel="prev" href="{base}{n - 1}/">' if n > 1 else ''}{f'<link rel="next" href="{base}{n + 1}/">' if n < len(chs) else ''}
<meta property="og:type" content="article">
<meta property="og:title" content="{e(title, quote=True)}">
<meta property="og:description" content="{e(desc, quote=True)}">
<meta property="og:url" content="{e(url)}">
{f'<meta property="og:image" content="{e(b["cover"])}">' if b.get("cover") else ''}
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" type="image/png" href="/favicon.png">
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")}</script>
<style>{CSS}</style>
{BEACON}
</head>
<body>
<div class="wrap">
<header class="top"><a class="brand" href="/"><img src="/favicon.png" alt="" width="32" height="32">Книгозавр</a><div class="tools"><button type="button" class="fz" id="smaller" title="Менший шрифт" aria-label="Менший шрифт">A−</button><button type="button" class="fz" id="bigger" title="Більший шрифт" aria-label="Більший шрифт">A+</button><button type="button" id="theme" title="Світла чи темна тема"><svg class="lamp ic" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path class="glow" d="M5 12.5l-1.6 1.3M19 12.5l1.6 1.3M12 13.2v1.4" /><path class="shade" d="M7.2 3h9.6l3 8.4H4.2z"/><path d="M12 11.4V20.5M8.5 20.5h7"/><g class="cord"><path d="M16.6 11.4v4.2"/><circle cx="16.6" cy="16.6" r="1" fill="currentColor"/></g></svg><span class="tx">Світла</span></button><button type="button" id="full" title="Лише текст, на весь екран (Esc: вийти)"><span class="ic">⛶</span><span class="tx">На весь екран</span></button></div></header>
<nav class="crumbs" aria-label="Де ви">{" › ".join(crumbs)}</nav>
<main>
{f'<p class="part">{e(ch["part"])}</p>' if ch["part"] else ''}
<h1>{e(ch["title"])}{f"<small>{e(ch['subtitle'])}</small>" if ch["subtitle"] else ""}</h1>
<p class="note">{status} <span class="where">Розділ {n} з {len(chs)} · версія {b.get("version", 1)}</span><br>
{f'<a href="{e(epub["url"])}">Завантажити EPUB</a> · ' if epub else ''}<a id="report-link" href="{e(mailto(b, ch, n), quote=True)}">Знайшли помилку?</a>{" Виділіть її в тексті, і зауваження можна буде надіслати одним листом." if b.get("review") else ""}</p>
<article class="text" lang="uk" data-book="{e(b["id"], quote=True)}" data-title="{e(b["title"], quote=True)}" data-chapter="{n}" data-of="{len(chs)}" data-label="{e(label(ch), quote=True)}">
{body}
</article>
<nav class="pager" aria-label="Розділи">{prev}<a href="{base}#chapters">Зміст</a>{nxt}</nav>
</main>
<footer class="foot"><span>Переклад передано в суспільне надбання (CC0).</span><a href="mailto:{MAIL}">{MAIL}</a></footer>
</div>
<script>{READER_JS}</script>
{f"<script>{JS}</script>" if b.get("review") else ""}
</body>
</html>
"""


# ---------------------------------------------------------------- sources


def _same_title(a: str, b: str) -> bool:
    plain = lambda t: re.sub(r"[\W_]+", " ", t).strip().casefold()  # noqa: E731
    return bool(a) and plain(a) == plain(b)


def drop_book_title(chs: list[dict], title: str) -> list[dict]:
    """A "part" that is the book's own title (its title page came before the first chapter) says nothing above a
    chapter or in the contents: dropped there, and its heading is kept out of the text as before."""
    for c in chs:
        if _same_title(c["part"], title):
            c["book_title"], c["part"] = c["part"], ""
    return chs


def stamp(b: dict) -> str:
    """The version's files: its tag, and its fingerprint when the app updated a release in place (same tag,
    new files: a fix such as verse lines). Names the downloaded copies, so an updated release is downloaded again."""
    tag = b.get("tag") or b["id"]
    return f"{tag}-{b['fingerprint']}" if b.get("fingerprint") else tag


def md_text(b: dict, md_dir: Path | None) -> str | None:
    if md_dir is not None:
        for p in (md_dir / f"{b['id']}.uk.md", md_dir / b["id"] / f"{b['id']}.uk.md"):
            if p.exists():
                return p.read_text(encoding="utf-8")
        return None
    f = next((f for f in b.get("files", []) if f.get("ext") == "md"), None)
    if not f:
        return None
    cached = CACHE / f"{stamp(b)}.md"
    if not cached.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(f["url"], headers={"User-Agent": "knyhozavr-chapters"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                cached.write_bytes(r.read())
        except urllib.error.HTTPError as e:  # the release was deleted, the catalog not yet rebuilt: skip the book
            print(f"::warning::{b['id']}: the MD gives HTTP {e.code}, skipped")
            return None
    return cached.read_text(encoding="utf-8")


def align_rows(b: dict, md_dir: Path | None) -> list[dict] | None:
    """The release's paragraph map, or None (a release from before the app wrote it)."""
    name = f"{b['id']}.uk.align.json"
    if md_dir is not None:
        for p in (md_dir / name, md_dir / b["id"] / name):
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        return None
    f = next((f for f in b.get("files", []) if f.get("ext") == "md"), None)
    if not f or not f["url"].endswith(".md"):
        return None
    cached = CACHE / f"{stamp(b)}.align.json"
    if not cached.exists():
        url = f["url"][: -len(".md")] + ".align.json"  # <stem>.uk.md -> <stem>.uk.align.json, in the same release
        req = urllib.request.Request(url, headers={"User-Agent": "knyhozavr-chapters"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return None
            raise
        CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(data)
    return json.loads(cached.read_text(encoding="utf-8"))


def write_book(b: dict, chs: list[dict], rows: list[dict] | None, out: Path) -> tuple[int, int]:
    """The chapter pages and en.json of one book under out/<rel>/ (whatever was there goes first);
    returns (bytes written, paragraphs that have their original)."""
    import shutil

    folder = out / rel_path(b)
    for d in folder.glob("[0-9]*"):  # the previous version's chapters (a version may have fewer)
        if d.is_dir() and d.name.isdigit():
            shutil.rmtree(d)
    align = Aligner(rows) if rows and b.get("review") else None  # the originals only where readers proofread
    size = mapped = 0
    for n in range(1, len(chs) + 1):
        found: dict = {}
        body = render(chs[n - 1], align, found)
        page = folder / str(n) / "index.html"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(chapter_page(b, chs, n, body), encoding="utf-8")
        size += page.stat().st_size
        if found:
            en = page.parent / "en.json"
            en.write_text(json.dumps(found, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            size += en.stat().st_size
        mapped += len(found)
    return size, mapped


def write_sitemaps(state: dict) -> list[str]:
    """sitemap-chapters-N.xml in the repository from the state (books not rebuilt this time included);
    returns their names (robots.txt lists them; prerender.py writes it)."""
    for old in ROOT.glob(f"{SITEMAPS}-*.xml"):
        old.unlink()
    urls = [(f"{SITE}{s['rel']}/{n}/", s.get("date", "")) for _, s in sorted(state.items())
            for n in range(1, s["chapters"] + 1)]
    names = []
    for i in range(0, len(urls), PER_SITEMAP):
        rows = "\n".join(f"  <url><loc>{html.escape(u)}</loc>{f'<lastmod>{d}</lastmod>' if d else ''}</url>"
                         for u, d in urls[i:i + PER_SITEMAP])  # lastmod: the version's date, for IndexNow
        name = f"{SITEMAPS}-{i // PER_SITEMAP + 1}.xml"
        (ROOT / name).write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                                 '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                 + rows + "\n</urlset>\n", encoding="utf-8")
        names.append(name)
    return names


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--md-dir", type=Path)
    p.add_argument("--only", default="", help="only these books (a local try; the state is not written)")
    p.add_argument("--out", type=Path, default=ROOT,
                   help="where the chapter pages go (for R2); default: the site itself, for a local look")
    p.add_argument("--all", action="store_true", help="rebuild every book, not only new versions")
    p.add_argument("--book", default="", help="rebuild these books (ids, comma-separated) whatever changed; "
                   "the state is written, unlike --only")
    a = p.parse_args()
    only = {x for x in a.only.split(",") if x}
    force = {x.strip() for x in a.book.split(",") if x.strip()}
    catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    books = [b for b in catalog.get("books", []) if not only or b["id"] in only]
    state = {} if only else (json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {})
    ids = {b["id"] for b in books}
    # books gone from the catalog, or whose address changed: their pages leave R2
    removed = [s["rel"] for i, s in state.items() if i not in ids] if not only else []
    for i in [i for i in state if i not in ids]:
        state.pop(i)
    changed: list[str] = []
    for b in books:
        m = re.match(r"([^/]+)/", rel_path(b))
        b = {**b, "author_url": f"/{m[1]}/" if m and not rel_path(b).startswith("book/") else ""}
        rel, was = rel_path(b), state.get(b["id"])
        review = bool(b.get("review"))
        fp = b.get("fingerprint") or ""
        if was is not None and "fingerprint" not in was:
            was["fingerprint"] = fp  # built before fingerprints were recorded: as it is now
        if (was and was["tag"] == b.get("tag") and was["fingerprint"] == fp and was["rel"] == rel
                and was.get("review", False) == review and not a.all and b["id"] not in force and (ROOT / rel / "chapters.json").exists()):
            continue  # this version is in R2 already, as it is (an updated release has a new fingerprint)
        md = md_text(b, a.md_dir)
        chs = drop_book_title(chapters(md) if md else [], b.get("title") or "")
        if not chs:
            print(f"  {b['id']}: no chapters ({'no MD' if not md else 'nothing to cut'})")
            continue
        rows = align_rows(b, a.md_dir) if review else None
        used = sum(s.get("bytes", 0) for i, s in state.items() if i != b["id"])
        size, mapped = write_book(b, chs, rows, a.out)
        if used + size > LIMIT:
            import shutil
            shutil.rmtree(a.out / rel, ignore_errors=True) if a.out != ROOT else None
            print(f"::warning::{b['id']}: R2 would hold {(used + size) / 1e9:.2f} GB, over the limit: not uploaded")
            continue
        if was and was["rel"] != rel:
            removed.append(was["rel"])
        toc = [{"n": n, "title": label(c), "part": c["part"]} for n, c in enumerate(chs, 1)]
        (ROOT / rel).mkdir(parents=True, exist_ok=True)
        (ROOT / rel / "chapters.json").write_text(json.dumps(toc, ensure_ascii=False), encoding="utf-8")
        state[b["id"]] = {"tag": b.get("tag"), "rel": rel, "chapters": len(chs), "date": (b.get("date") or "")[:10],
                          "bytes": size, "review": review, "fingerprint": fp}
        changed.append(rel)
        print(f"  {b['id']}: {len(chs)} chapters, {size / 1e6:.1f} MB"
              + (f", reader review: {mapped} paragraphs with the original" if rows
                 else ", reader review without the original (no paragraph map)" if review else ""))
    for rel in removed:
        f = ROOT / rel / "chapters.json"
        if f.exists() and not any(s["rel"] == rel for s in state.values()):
            f.unlink()
    if not only:
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        # for the home page's cards ("📖 Читати"): which books can be read online, without a request per book
        (ROOT / "chapters-index.json").write_text(json.dumps(
            {i: v.get("chapters", 0) for i, v in sorted(state.items())}, separators=(",", ":")) + "\n", encoding="utf-8")
        write_sitemaps(state)
    # for the upload: what to replace and what to delete in R2 (folders of chapter pages)
    if a.out != ROOT:
        a.out.mkdir(parents=True, exist_ok=True)  # nothing new to build: the folder was never made
        (a.out / "changed.txt").write_text("".join(f"{r}\n" for r in changed), encoding="utf-8")
        (a.out / "removed.txt").write_text("".join(f"{r}\n" for r in removed), encoding="utf-8")
    total = sum(s.get("bytes", 0) for s in state.values())
    print(f"{len(changed)} books built, {len(removed)} removed; R2 holds {len(state)} books, {total / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
