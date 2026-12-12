// knyhozavr.org in front of GitHub Pages: a chapter page (/<author>/<book>/<N>/) and its originals (en.json) come
// from R2, where the Prerender workflow puts them; any other address, or one R2 does not have, goes on to Pages
// unchanged. Pages are cached at Cloudflare's edge for an hour, so most views do not read R2 at all.
const CHAPTER = /^\/(.+\/\d+)\/(index\.html|en\.json)?$/;
const TYPES = { html: "text/html; charset=utf-8", json: "application/json; charset=utf-8" };

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method !== "GET" && request.method !== "HEAD") return fetch(request);
    if (/^\/.+\/\d+$/.test(url.pathname)) {
      const probe = await env.CHAPTERS.head(`${url.pathname.slice(1)}/index.html`).catch(() => null);
      if (probe) return Response.redirect(`${url.origin}${url.pathname}/${url.search}`, 301);
      return fetch(request);
    }
    const m = url.pathname.match(CHAPTER);
    if (!m) return fetch(request);
    const key = `${m[1]}/${m[2] || "index.html"}`;
    const cache = caches.default;
    const hit = await cache.match(request);
    if (hit) return hit;
    // R2 down: as if the page were not there, so Pages answers (its 404) instead of Cloudflare's "Worker threw
    // exception"; the rest of the site never comes here
    const obj = await env.CHAPTERS.get(key).catch(() => null);
    if (!obj) return fetch(request); // e.g. a book whose slug is a number: its page is on Pages
    const res = new Response(request.method === "HEAD" ? null : obj.body, {
      headers: {
        "content-type": TYPES[key.split(".").pop()],
        "cache-control": "public, max-age=3600",
        etag: obj.httpEtag,
        "x-content-type-options": "nosniff",
      },
    });
    if (request.method === "GET") ctx.waitUntil(cache.put(request, res.clone()));
    return res;
  },
};
