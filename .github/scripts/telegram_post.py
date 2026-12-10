"""Post one book release to the Telegram channel: the cover as a big photo with a caption and two buttons
(the book's page on the site, the EPUB on GitHub), and the EPUB file right under it (a reply to the photo).
If the file does not go through, the photo's EPUB button still gives the book.

Usage: python telegram_post.py <tag>   (e.g. arthur-conan-doyle-sir-nigel-v1)
       python telegram_post.py all     (every book on the site, its newest version, oldest first)
Env:   TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (@channel or -100…), GITHUB_REPOSITORY, GITHUB_TOKEN (optional),
       SITE (default https://knyhozavr.org/)
The book's data comes from the release itself: the app writes it as JSON into a comment in the release body.
One bot, a channel per language: the release names its channel (`telegram`, set per translation language in
the app's «Налаштування»). Without one, a book in Ukrainian goes to TELEGRAM_CHAT_ID (the Ukrainian channel);
a book in another language is not posted at all: the Ukrainian channel never gets English books.
The bot must be an admin of every channel.
Books translated into English get an English caption.
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.error
import urllib.request
import uuid

CAPTION_MAX = 1024  # Telegram's limit for a file's caption
RETRIES = (5, 20)  # seconds to wait before each new try when the connection to Telegram breaks
PAUSE = 8  # seconds between books of "all" (2 messages each): Telegram allows a bot ~20 messages/min in a channel


def get(url: str, token: str = "") -> bytes:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "knyhozavr-bot"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def release(repo: str, tag: str, token: str) -> dict:
    return json.loads(get(f"https://api.github.com/repos/{repo}/releases/tags/{urllib.parse.quote(tag)}", token))


def meta_and_notes(body: str) -> tuple[dict, str]:
    m = re.search(r"<!--\s*knyhozavr\s*(\{.*?\})\s*-->", body or "", re.S)
    meta = json.loads(m.group(1)) if m else {}
    notes = (body[: m.start()] if m else body or "").strip()
    return meta, notes


# what the caption says, per translation language ("uk" for releases made before the language was stored)
TEXTS = {
    "uk": {"new": "🆕 Нова версія {v}: зі схваленими правками.", "complete": "✅ Повністю вичитано",
           "machine": "Машинний переклад ({m}), вичитка триває.", "model": "мовна модель",
           "site": "📖 На сайті", "epub": "EPUB", "download": "⬇️ EPUB"},
    "en": {"new": "🆕 Version {v}: with approved corrections.", "complete": "✅ Fully proofread",
           "machine": "Machine translation ({m}), proofreading in progress.", "model": "a language model",
           "site": "📖 On the site", "epub": "EPUB", "download": "⬇️ EPUB"},
}


def texts(meta: dict) -> dict:
    return TEXTS.get(meta.get("lang") or "uk", TEXTS["uk"])


def caption(meta: dict, notes: str, tag: str) -> str:
    e = html.escape
    t = texts(meta)
    version = int(meta.get("version") or re.search(r"-v(\d+)$", tag).group(1))
    lines = [f"<b>{e(meta.get('title') or tag)}</b>"]
    if meta.get("author"):
        lines.append(e(meta["author"]))
    if meta.get("original"):
        lines.append(f"<i>{e(meta['original'])}</i>")
    lines.append("")
    if version > 1:
        lines.append(t["new"].format(v=version))
    if meta.get("complete"):
        who = ", ".join(meta.get("reviewers") or [])
        lines.append(t["complete"] + (f": {e(who)}" if who else "") + ".")
    else:
        lines.append(t["machine"].format(m=e(meta.get("models") or t["model"])))
    tags = " ".join("#" + re.sub(r"\W+", "_", c).strip("_") for c in meta.get("categories") or [])
    head = "\n".join(lines)
    tail = f"\n\n{tags}" if tags else ""
    if notes:
        room = CAPTION_MAX - len(head) - len(tail) - 4
        if room > 40:
            n = notes if len(notes) <= room else notes[: room - 1].rstrip() + "…"
            head += "\n\n" + e(n)
    return (head + tail)[:CAPTION_MAX]


def thumbnail(cover: bytes) -> bytes | None:
    """Telegram wants a JPEG up to 320 px and 200 KB; without Pillow: no thumbnail."""
    try:
        from PIL import Image
    except ImportError:
        return None
    img = Image.open(io.BytesIO(cover)).convert("RGB")
    img.thumbnail((320, 320))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()


class TelegramError(Exception):
    pass


def send(token: str, method: str, fields: dict, files: dict[str, tuple[str, bytes, str]], retry: bool = True) -> dict:
    """A Bot API call with files (sendPhoto, sendDocument) as multipart/form-data.
    A broken connection is tried again (RETRIES); a refusal from Telegram is not, except "too fast" (429)."""
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for k, v in fields.items():
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, (name, data, ctype) in files.items():
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                   f"Content-Type: {ctype}\r\n\r\n".encode())
        body.write(data)
        body.write(b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", body.getvalue(),
                                 {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    for wait in (*RETRIES, None):
        try:
            return call(req, token, method, fields, files, retry)
        except (urllib.error.URLError, ConnectionError, TimeoutError) as err:
            if isinstance(err, urllib.error.HTTPError) or wait is None:
                raise TelegramError(f"{method}: {err}") from None
            print(f"{method}: {err}; trying again in {wait} s", flush=True)
            time.sleep(wait)
    raise AssertionError("unreachable")


def call(req: urllib.request.Request, token: str, method: str, fields: dict, files: dict, retry: bool) -> dict:
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as err:  # Telegram explains what is wrong in the body (never the token)
        detail = err.read().decode(errors="replace")[:500]
        if err.code == 429 and retry:  # too fast: wait as long as Telegram asks, once
            wait = json.loads(detail).get("parameters", {}).get("retry_after", 30)
            print(f"Telegram asks to wait {wait} s", flush=True)
            time.sleep(wait + 1)
            return send(token, method, fields, files, retry=False)
        raise TelegramError(f"{method}: HTTP {err.code}: {detail}") from None


def ok(r: dict) -> dict:
    if not r.get("ok"):
        raise TelegramError(f"Telegram: {r}")
    return r


SE_EBOOK = re.compile(r"^https?://(?:www\.)?standardebooks\.org/ebooks/([a-z0-9-]+)/([a-z0-9-]+)")


def book_path(book: str, source: str) -> str:
    """The book's page on the site, by author like Standard Ebooks (the same rule as prerender.py)."""
    m = SE_EBOOK.match(source)
    return f"{m[1]}/{m[2]}" if m else f"book/{urllib.parse.quote(book)}"


def post(rel: dict, bot: str, default_chat: str, site: str) -> None:
    tag = rel["tag_name"]
    meta, notes = meta_and_notes(rel.get("body") or "")
    lang = meta.get("lang") or "uk"  # releases made before the language was stored are Ukrainian
    # the channel of the book's language, set in the app; the default channel is the Ukrainian one only
    chat = meta.get("telegram") or (default_chat if lang == "uk" else "")
    if not chat:
        print(f"{tag}: no Telegram channel for '{lang}' (set it in the app's «Налаштування»): not posted",
              flush=True)
        return
    t = texts(meta)
    book = meta.get("book") or re.sub(r"-v\d+$", "", tag)
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    epub = next((n for n in assets if n.endswith(".epub")), None)
    if not epub:
        sys.exit(f"{tag}: the release has no EPUB")
    cover = next((n for n in assets if re.search(r"\.cover\.(jpe?g|png|webp)$", n)), None)

    link = f"{site}{book_path(book, meta.get('source') or '')}/"
    buttons = json.dumps({"inline_keyboard": [[{"text": t["site"], "url": link},
                                                {"text": t["download"], "url": assets[epub]}]]},
                         ensure_ascii=False)
    text = caption(meta, notes, tag)
    cover_bytes = get(assets[cover]) if cover else None
    document = {"document": (epub, get(assets[epub]), "application/epub+zip")}
    thumb = thumbnail(cover_bytes) if cover_bytes else None
    if thumb:
        document["thumbnail"] = ("cover.jpg", thumb, "image/jpeg")

    if cover_bytes:
        # the cover as a big photo with the caption and the button (a file's thumbnail is tiny),
        # then the EPUB right under it, as a reply to that photo
        photo = ok(send(bot, "sendPhoto", {"chat_id": chat, "caption": text, "parse_mode": "HTML",
                                           "reply_markup": buttons},
                        {"photo": (cover, cover_bytes, "image/jpeg")}))
        reply = json.dumps({"message_id": photo["result"]["message_id"]})
        fields = {"chat_id": chat, "reply_parameters": reply,
                  "caption": f"{t['epub']} · {html.escape(meta.get('title') or tag)}", "parse_mode": "HTML"}
        try:
            ok(send(bot, "sendDocument", fields, document))
        except TelegramError as err:
            if "thumbnail" not in document:
                return warn(f"{tag}: the cover is posted, the EPUB is not ({err}); its button gives the file")
            print(f"{tag}: the EPUB did not go through ({err}); once more without the thumbnail", flush=True)
            del document["thumbnail"]
            try:
                ok(send(bot, "sendDocument", fields, document))
            except TelegramError as err2:
                return warn(f"{tag}: the cover is posted, the EPUB is not ({err2}); its button gives the file")
    else:  # no cover: one message, the file with the caption
        ok(send(bot, "sendDocument", {"chat_id": chat, "caption": text, "parse_mode": "HTML",
                                      "reply_markup": buttons}, document))
    print(f"posted {tag} to {chat}", flush=True)


def warn(text: str) -> None:
    """A yellow note in the Actions run: the post is there, but not whole."""
    print(f"::warning::{text}", flush=True)


def site_books(repo: str, token: str) -> list[dict]:
    """The books the site shows (catalog.json: the newest version of each, archived ones left out),
    oldest first: the channel ends with the newest one on top."""
    catalog = json.loads(get(f"https://raw.githubusercontent.com/{repo}/HEAD/catalog.json"))
    tags = [b["tag"] for b in sorted(catalog["books"], key=lambda b: b.get("date") or "")]
    return [release(repo, tag, token) for tag in tags]


def main() -> None:
    arg = sys.argv[1].strip()
    bot, chat = os.environ["TELEGRAM_BOT_TOKEN"], os.environ.get("TELEGRAM_CHAT_ID", "")
    repo, gh = os.environ["GITHUB_REPOSITORY"], os.environ.get("GITHUB_TOKEN", "")
    site = os.environ.get("SITE") or "https://knyhozavr.org/"
    if arg == "all":
        books = site_books(repo, gh)
        print(f"posting {len(books)} books", flush=True)
        for n, rel in enumerate(books):
            if n:
                time.sleep(PAUSE)
            post(rel, bot, chat, site)
        return
    if not re.search(r"-v\d+$", arg):
        sys.exit(f"{arg}: not a book release (<book>-v<N>) or \"all\"")
    post(release(repo, arg, gh), bot, chat, site)


if __name__ == "__main__":
    try:
        main()
    except TelegramError as e:
        sys.exit(str(e))
