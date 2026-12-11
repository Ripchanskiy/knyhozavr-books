"""Cloudflare R2 (S3 API) without dependencies: puts the chapter pages chapters.py made, deletes what left.

Usage: python .github/scripts/r2.py check
       python .github/scripts/r2.py sync <out>    (the folder of chapters.py --out: changed.txt, removed.txt)
Env:   CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET (default knyhozavr-chapters);
       locally they may sit in the repository's .env (git ignores it). Keys are never printed.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TYPES = {".html": "text/html; charset=utf-8", ".json": "application/json; charset=utf-8"}
NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def env() -> dict[str, str]:
    values = dict(os.environ)
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values.setdefault(k.strip(), v.strip())
    missing = [k for k in ("CLOUDFLARE_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY") if not values.get(k)]
    if missing:
        raise SystemExit(f"not set: {', '.join(missing)}")
    return values


class R2:
    def __init__(self, e: dict[str, str]):
        self.host = f"{e['CLOUDFLARE_ACCOUNT_ID']}.r2.cloudflarestorage.com"
        self.bucket = e.get("R2_BUCKET") or "knyhozavr-chapters"
        self.key_id, self.secret = e["R2_ACCESS_KEY_ID"], e["R2_SECRET_ACCESS_KEY"]

    def call(self, method: str, key: str = "", query: dict | None = None, body: bytes = b"",
             headers: dict | None = None) -> bytes:
        """One signed request (AWS Signature Version 4, region "auto")."""
        now = datetime.datetime.now(datetime.timezone.utc)
        stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
        path = "/" + self.bucket + ("/" + urllib.parse.quote(key, safe="/~") if key else "")
        qs = "&".join(f"{urllib.parse.quote(k, safe='~')}={urllib.parse.quote(str(v), safe='~')}"
                      for k, v in sorted((query or {}).items()))
        digest = hashlib.sha256(body).hexdigest()
        h = {"host": self.host, "x-amz-content-sha256": digest, "x-amz-date": stamp,
             **{k.lower(): v for k, v in (headers or {}).items()}}
        names = ";".join(sorted(h))
        canonical = "\n".join([method, path, qs, "".join(f"{k}:{h[k].strip()}\n" for k in sorted(h)), names, digest])
        scope = f"{day}/auto/s3/aws4_request"
        to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
        k = ("AWS4" + self.secret).encode()
        for part in (day, "auto", "s3", "aws4_request"):
            k = hmac.new(k, part.encode(), hashlib.sha256).digest()
        sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
        h["authorization"] = f"AWS4-HMAC-SHA256 Credential={self.key_id}/{scope}, SignedHeaders={names}, Signature={sig}"
        url = f"https://{self.host}{path}" + (f"?{qs}" if qs else "")
        req = urllib.request.Request(url, data=body if method in ("PUT", "POST") else None, method=method,
                                     headers={k: v for k, v in h.items() if k != "host"})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return r.read()
            except urllib.error.HTTPError as err:
                if err.code < 500 or attempt == 3:
                    raise SystemExit(f"R2 {method} {key or '/'}: HTTP {err.code} {err.read()[:300].decode(errors='replace')}")
            except (urllib.error.URLError, OSError):  # a reset or timed-out connection: try again, a bit later
                if attempt == 3:
                    raise
            time.sleep(2 ** attempt)
        return b""

    def keys(self, prefix: str) -> list[str]:
        out, token = [], None
        while True:
            q = {"list-type": "2", "prefix": prefix, **({"continuation-token": token} if token else {})}
            root = ET.fromstring(self.call("GET", query=q))
            out += [c.findtext(f"{NS}Key") for c in root.iter(f"{NS}Contents")]
            if root.findtext(f"{NS}IsTruncated") != "true":
                return out
            token = root.findtext(f"{NS}NextContinuationToken")

    def delete_prefix(self, prefix: str) -> int:
        keys = self.keys(prefix)
        for i in range(0, len(keys), 1000):
            xml = "<Delete><Quiet>true</Quiet>" + "".join(
                f"<Object><Key>{k.replace('&', '&amp;').replace('<', '&lt;')}</Key></Object>" for k in keys[i:i + 1000]
            ) + "</Delete>"
            body = xml.encode()
            self.call("POST", query={"delete": ""}, body=body,
                      headers={"content-md5": base64.b64encode(hashlib.md5(body).digest()).decode(),
                               "content-type": "application/xml"})
        return len(keys)

    def put(self, key: str, path: Path) -> None:
        self.call("PUT", key, body=path.read_bytes(),
                  headers={"content-type": TYPES.get(path.suffix, "application/octet-stream"),
                           "cache-control": "public, max-age=3600"})


def sync(r2: R2, out: Path) -> None:
    lines = lambda name: [x for x in (out / name).read_text(encoding="utf-8").split("\n") if x.strip()] \
        if (out / name).exists() else []
    removed, changed = lines("removed.txt"), lines("changed.txt")
    for rel in removed:
        print(f"removed {rel}: {r2.delete_prefix(rel + '/')} files")
    done_file = out / "uploaded.txt"  # a run that broke off goes on from where it stopped
    done = set(lines("uploaded.txt"))
    for rel in changed:
        if rel in done:
            continue
        r2.delete_prefix(rel + "/")  # the previous version may have had more chapters
        files = [p for p in (out / rel).rglob("*") if p.is_file()]
        with ThreadPoolExecutor(16) as pool:
            list(pool.map(lambda p: r2.put(p.relative_to(out).as_posix(), p), files))
        print(f"uploaded {rel}: {len(files)} files")
        with done_file.open("a", encoding="utf-8") as f:
            f.write(rel + "\n")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    r2 = R2(env())
    if cmd == "check":
        print(f"R2 bucket {r2.bucket}: reachable, {len(r2.keys(''))} files")
    elif cmd == "sync" and len(sys.argv) == 3:
        sync(r2, Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
