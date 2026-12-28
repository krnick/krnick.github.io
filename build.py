#!/usr/bin/env python3
"""Build the blog: post/*.md  ->  post/*.html

    python3 build.py            build once
    python3 build.py --watch    rebuild whenever a .md or theme file changes

Stdlib only, no pip install required.

The markdown subset implemented here is exactly what the posts use: headings,
fenced code, ordered/unordered lists, tables, blockquotes, horizontal rules, images,
links, autolinks, inline code, bold, italic and bold-italic. Single newlines
inside a paragraph become <br>, matching how these posts were originally
rendered. Block-level raw HTML passes through so embeds keep working.
"""
import html
import re
import shutil
import sys
import time
from datetime import datetime
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "post"
THEME = ROOT / "theme"
ASSETS = ROOT / "assets"

# Site identity. Kept here rather than in the template so renaming is one edit.
AUTHOR = "JunWei Song"
HOME = "../index.html"


# --------------------------------------------------------------------------
# front matter
# --------------------------------------------------------------------------

def parse_front_matter(text):
    """Split '---\\nkey: value\\n---\\nbody' into (dict, body).

    Deliberately a small subset of YAML: scalars, quoted strings and inline
    [a, b] lists. That is all the posts use, and it keeps this dependency-free.
    """
    if not text.startswith("---"):
        return {}, text
    lines = text.split("\n")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, text

    meta = {}
    for line in lines[1:end]:
        if ":" not in line:
            continue
        key, _, raw = line.partition(":")
        raw = raw.strip()
        if raw.startswith("[") and raw.endswith("]"):
            items = [v.strip().strip("'\"") for v in raw[1:-1].split(",")]
            meta[key.strip()] = [v for v in items if v]
        else:
            meta[key.strip()] = raw.strip("'\"")
    return meta, "\n".join(lines[end + 1:])


def parse_date(value):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value).strip(), fmt)
        except ValueError:
            continue
    return datetime.min


# --------------------------------------------------------------------------
# inline markdown
# --------------------------------------------------------------------------

INLINE = re.compile(r"""
    (?P<code>`[^`]+`)
  | !\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)(?:\s+"[^"]*")?\)
  | \[(?P<text>[^\]]+)\]\((?P<href>[^)\s]+)(?:\s+"[^"]*")?\)
  | <(?P<auto>(?:https?|mailto):[^>\s]+)>
  | \*\*\*(?P<bolditalic>[^*]+)\*\*\*
  | \*\*(?P<bold>.+?)\*\*
  | (?<![*\w])\*(?P<italic>[^*\s][^*]*)\*(?!\*)
  | (?<![_\w])_(?P<uitalic>[^_\s][^_]*)_(?![_\w])
""", re.VERBOSE)

TAG = re.compile(r"<[^>]+>")


def esc(s):
    return html.escape(s, quote=False)


def esc_attr(s):
    return html.escape(s, quote=True)


def strip_tags(s, repl=""):
    return TAG.sub(repl, s)


def inline(text):
    """Render inline markdown. Everything not matched is HTML-escaped."""
    out, pos = [], 0
    for m in INLINE.finditer(text):
        out.append(esc(text[pos:m.start()]))
        italic = m.group("italic") or m.group("uitalic")
        if m.group("code"):
            out.append(f"<code>{esc(m.group('code')[1:-1])}</code>")
        elif m.group("src") is not None:
            out.append(f'<img src="{esc_attr(m.group("src"))}" '
                       f'alt="{esc_attr(m.group("alt"))}" loading="lazy">')
        elif m.group("href") is not None:
            out.append(f'<a href="{esc_attr(m.group("href"))}">'
                       f'{inline(m.group("text"))}</a>')
        elif m.group("auto"):
            url = m.group("auto")
            out.append(f'<a href="{esc_attr(url)}">{esc(url)}</a>')
        elif m.group("bolditalic") is not None:
            out.append(f"<strong><em>{inline(m.group('bolditalic'))}</em></strong>")
        elif m.group("bold") is not None:
            out.append(f"<strong>{inline(m.group('bold'))}</strong>")
        elif italic is not None:
            out.append(f"<em>{inline(italic)}</em>")
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


def slugify(text):
    return re.sub(r"\W+", "-", strip_tags(text)).strip("-") or "section"


# --------------------------------------------------------------------------
# block markdown
# --------------------------------------------------------------------------

FENCE = re.compile(r"^\s*(```|~~~)\s*([\w+-]*)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
HR = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
UL = re.compile(r"^\s*[-*+]\s+(.*)$")
OL = re.compile(r"^\s*\d+[.)]\s+(.*)$")
QUOTE = re.compile(r"^\s*>\s?(.*)$")
ROW = re.compile(r"^\s*\|(.*)\|\s*$")
# A line-initial HTML tag, passed through verbatim so embeds (YouTube iframes,
# etc.) survive. Autolinks like <https://…> can't match: the character after
# the name is ':', not whitespace, '/' or '>'.
RAW_HTML = re.compile(r"^\s*</?[A-Za-z][A-Za-z0-9-]*[\s/>]")

# Anything that ends a paragraph. Single source of truth for the dispatcher
# below and for the paragraph scanner, which must agree.
BLOCK_STARTS = (FENCE, HEADING, HR, RAW_HTML, UL, OL, QUOTE, ROW)


def starts_block(line):
    return any(p.match(line) for p in BLOCK_STARTS)


def render(md):
    """Render a markdown body to HTML."""
    lines = md.split("\n")
    out, i = [], 0

    while i < len(lines):
        line = lines[i]

        fence = FENCE.match(line)
        if fence:
            lang = fence.group(2)
            i += 1
            buf = []
            while i < len(lines) and not FENCE.match(lines[i]):
                buf.append(lines[i])
                i += 1
            i += 1                                   # consume closing fence
            cls = f' class="language-{esc_attr(lang)}"' if lang else ""
            code = esc("\n".join(buf))
            out.append(f"<pre><code{cls}>{code}</code></pre>")
            continue

        if not line.strip():
            i += 1
            continue

        if HR.match(line):
            out.append("<hr>")
            i += 1
            continue

        head = HEADING.match(line)
        if head:
            level = len(head.group(1))
            raw = head.group(2).strip()
            out.append(f'<h{level} id="{esc_attr(slugify(raw))}">'
                       f'{inline(raw)}</h{level}>')
            i += 1
            continue

        if RAW_HTML.match(line):
            buf = []
            while i < len(lines) and lines[i].strip():
                buf.append(lines[i])
                i += 1
            out.append("\n".join(buf))
            continue

        if QUOTE.match(line):
            buf = []
            while i < len(lines) and (q := QUOTE.match(lines[i])):
                buf.append(q.group(1))
                i += 1
            out.append(f"<blockquote>{render(chr(10).join(buf))}</blockquote>")
            continue

        if ROW.match(line):
            # Header row, |---| separator, then body rows. No escaped pipes.
            rows = []
            while i < len(lines) and (m := ROW.match(lines[i])):
                rows.append([c.strip() for c in m.group(1).split("|")])
                i += 1
            head_cells, body_rows = rows[0], rows[1:]
            if body_rows and all(re.fullmatch(r":?-+:?", c) for c in body_rows[0]):
                body_rows = body_rows[1:]
            thead = "".join(f'<th scope="col">{inline(c)}</th>' for c in head_cells)
            tbody = "".join(
                "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
                for r in body_rows)
            out.append(f'<div class="table"><table><thead><tr>{thead}</tr></thead>'
                       f"<tbody>{tbody}</tbody></table></div>")
            continue

        pattern, tag = ((UL, "ul") if UL.match(line)
                        else (OL, "ol") if OL.match(line) else (None, None))
        if pattern:
            items = []
            while i < len(lines) and (m := pattern.match(lines[i])):
                items.append(m.group(1))
                i += 1
            body = "".join(f"<li>{inline(t)}</li>" for t in items)
            out.append(f"<{tag}>{body}</{tag}>")
            continue

        # Paragraph: run to the next blank line or block-level construct.
        buf = []
        while i < len(lines) and lines[i].strip() and not starts_block(lines[i]):
            buf.append(lines[i].strip())
            i += 1
        # Single newlines are hard breaks, as in the original render.
        out.append("<p>" + "<br>\n".join(inline(b) for b in buf) + "</p>")

    return "\n".join(out)


# --------------------------------------------------------------------------
# site assembly
# --------------------------------------------------------------------------

def load_posts():
    posts = []
    for path in sorted(POSTS.glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        if not meta.get("title"):
            print(f"  ! {path.name}: no 'title' in front matter, skipped")
            continue
        if str(meta.get("draft", "")).lower() == "true":
            print(f"  - {path.name}: draft, skipped")
            continue
        posts.append({
            "slug": path.stem,
            "url": f"{path.stem}.html",
            "title": meta["title"],
            "date": parse_date(meta.get("date", "")),
            "categories": meta.get("categories") or [],
            "tags": meta.get("tags") or [],
            "description": meta.get("description", ""),
            "body": body,
            "src": path,
        })
    posts.sort(key=lambda p: p["date"], reverse=True)
    return posts


def group_by_year(posts):
    """(year, [posts]) newest first. Relies on load_posts()'s date sort."""
    return [(year, list(group))
            for year, group in groupby(posts, key=lambda p: p["date"].year)]


def sidebar(posts, current=None):
    """Left-hand article menu, grouped by year, newest first."""
    rows = [f'<a class="home" href="{HOME}">&larr; {AUTHOR}</a>',
            '<a class="all" href="index.html">all posts</a>', "<ul>"]
    for year, group in group_by_year(posts):
        rows.append(f'<li class="year">{year}</li>')
        for p in group:
            mark = (' class="current" aria-current="page"'
                    if p["slug"] == current else "")
            rows.append(f'<li><a href="{p["url"]}"{mark}>'
                        f'{esc(p["title"])}</a></li>')
    rows.append("</ul>")
    return "\n".join(rows)


PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def fill(template, **kw):
    """Substitute {{slot}} in one pass. Raises on a slot with no value."""
    out = PLACEHOLDER.sub(lambda m: kw[m.group(1)], template)
    if leftover := PLACEHOLDER.findall(out):
        raise KeyError(f"unfilled template slots: {leftover}")
    return out


def meta_line(post):
    bits = [post["date"].strftime("%Y-%m-%d")]
    bits += post["categories"]
    if post["tags"]:
        bits.append(" ".join(f"#{t}" for t in post["tags"]))
    return esc(" · ".join(bits))


def build():
    if not THEME.exists():
        sys.exit(f"missing theme directory: {THEME}")

    posts = load_posts()
    if not posts:
        sys.exit("no posts found in post/")

    shell = (THEME / "page.html").read_text(encoding="utf-8")

    ASSETS.mkdir(exist_ok=True)
    # The homepages link these too, so never hand-edit assets/ — edit theme/.
    for sheet in THEME.glob("*.css"):
        shutil.copyfile(sheet, ASSETS / sheet.name)

    for post in posts:
        body = render(post["body"])
        # Bound the tag strip: only the first 180 chars survive anyway.
        desc = post["description"] or strip_tags(body[:4096], " ")[:180].strip()
        (POSTS / post["url"]).write_text(
            fill(shell,
                 titletag=f"{esc(post['title'])} — {AUTHOR}",
                 author=AUTHOR,
                 description=esc_attr(desc),
                 ogtype="article",
                 ogtitle=esc(post["title"]),
                 heading=esc(post["title"]),
                 meta=meta_line(post),
                 sidebar=sidebar(posts, post["slug"]),
                 content=body,
                 navleft='<a href="index.html">&larr; all posts</a>',
                 navright=f"&copy; {post['date'].year} {AUTHOR}"),
            encoding="utf-8")
        print(f"  {post['src'].name}  ->  post/{post['url']}")

    chunks = []
    for year, group in group_by_year(posts):
        items = "".join(
            f'<li><a href="{p["url"]}">{esc(p["title"])}</a>'
            f'<span class="when">{p["date"]:%m-%d}</span></li>'
            for p in group)
        chunks.append(f'<h2>{year}</h2>\n<ul class="index">{items}</ul>')

    (POSTS / "index.html").write_text(
        fill(shell,
             titletag=f"Posts — {AUTHOR}",
             author=AUTHOR,
             description=f"{len(posts)} posts by {AUTHOR}.",
             ogtype="website",
             ogtitle=f"Posts — {AUTHOR}",
             heading="Posts",
             meta=f"{len(posts)} entries",
             sidebar=sidebar(posts),
             content="\n".join(chunks),
             navleft=f'<a href="{HOME}">&larr; {AUTHOR}</a>',
             navright=f"&copy; {AUTHOR}"),
        encoding="utf-8")
    print("  index          ->  post/index.html")
    print(f"\n{len(posts)} posts built.")


def watch():
    print("watching post/*.md and theme/ — Ctrl-C to stop\n")
    stamps = {}
    while True:
        current = {f: f.stat().st_mtime
                   for f in list(POSTS.glob("*.md")) + list(THEME.glob("*"))
                   if f.is_file()}
        if current != stamps:
            if stamps:
                print(f"\n[{datetime.now():%H:%M:%S}] change detected")
            try:
                build()
            except Exception as exc:                 # keep watching after errors
                print(f"  build failed: {exc}")
            stamps = current
        time.sleep(1)


if __name__ == "__main__":
    if "--watch" in sys.argv:
        try:
            watch()
        except KeyboardInterrupt:
            print("\nstopped")
    else:
        build()
