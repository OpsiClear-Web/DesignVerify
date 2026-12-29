"""Track evidence for every rule that applies to one page. Nothing counts until it is recorded,
current and checked by someone other than the maker."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from textwrap import wrap
from unicodedata import category, normalize
from urllib.parse import unquote, urljoin, urlsplit

import yaml

from decisions import QUESTIONS, near, scope_label
import intent
from primitives import UniqueLoader, load_yaml
import pagecheck
from pagecheck import HTML_LIMIT, too_large
from rulebook import TIER_ORDER
from verification.scopecheck import digest, identity


EXIT = {"verified": 0, "failed": 1, "unverified": 2}
STATUSES = ("failed", "verified", "not applicable", "unverified")
RESULTS = ("pass", "fail", "not-applicable")
_FIELDS = ("rule", "result", "where", "observed", "method", "people")
_CHANGED = {"page": "the page or a file it links to changed since this was checked",
            "brief": "the brief changed since this was checked",
            "rules": "the rulebook changed since this was checked"}
LIMIT = ("Verified means every required rule has recorded evidence for these exact files. "
         "DesignVerify can't tell whether that evidence is true.")
SCRIPTED = ("The page has scripts, which the audit doesn't run. Test the running page as well. To measure it, save it as HTML beside "
            "the page, in each state that matters, and run `check` on each copy. Record what you find in the evidence for the page itself.")


# ------------------------------------------------------------------ the gate
def sufficient(evidence):
    """`sufficient` in DesignVerify.lean without exceptions, which this ledger never grants.

    missing_blocks: absent or invalid evidence never suffices. must_pass: only `passed` does.
    """
    return evidence == "passed"


def verdict(rows, blocked=False):
    """Judge (level, evidence) pairs. As in mandatory_pass, one insufficient must blocks the whole."""
    required = [evidence for level, evidence in rows if level == "must"]
    if "failed" in required:
        return "failed"
    return "verified" if required and not blocked and all(map(sufficient, required)) else "unverified"


# ------------------------------------------------------------- exact versions
_CSS = re.compile(r"""url\(\s*["']?([^"')]+)|@import\s*["']([^"']+)""", re.I)
_MARKUP = (".html", ".htm", ".xhtml", ".svg")
_MEDIA = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".pdf",
          ".mp3", ".mp4", ".wav", ".webm")
_FILE_LIMIT, _TOTAL_LIMIT = 16 * 1024 * 1024, 64 * 1024 * 1024
_MISSING, _REMOTE, _OUTSIDE, _ABOVE = "missing", "remote", "outside the page's folder", "outside --root"
_LINKED, _LARGE, _PAGE = "a link, so not followed", "too large", "another page, only named in a script or in text"
# What visitors may get where one of these is missing.
_LOST = dict.fromkeys((".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg"), "see a broken picture") | {
    ".css": "see the page without some of its styles", ".js": "find that something doesn't work"}
# In running text, only something shaped like a path out of the folder is worth reporting, and only with the ending of a file
# that pages use. A pattern such as /\bdark\b/i.test and a font such as 1rem/1.333 are shaped like one too.
_ESCAPE = re.compile(r"(?:file:/+|[a-z]:/|/+|(?:\.\./)+)(?:[\w@%+~.-]+/+)*[\w@%+~-][\w@%+~.-]*\.(?:x?html?|css|[cm]?js|json|csv|tsv|txt|md|"
                     r"ya?ml|xml|svg|png|jpe?g|gif|webp|avif|ico|bmp|woff2?|ttf|otf|pdf|mp[34]|wav|ogg|webm|vtt|wasm|webmanifest|"
                     r"php|aspx?|jsp|cgi)", re.I)
# Drop only a plain address: a browser may read a longer "value" as code.
_ELSEWHERE = re.compile(r"""(<(?:a|area|form)\b[^<>]*?\s(?:href|action)\s*=\s*["']?)[^\s"'`<>()]*""", re.I)
# What can make a visitor's page differ from the static one that Chrome measured.
_CAVEATS = {"scripts": r"<script\b|[\s\"'/]on[a-z]+\s*=|" + r"\s*".join("javascript:"), "noscript": r"<noscript\b", "<base>": r"<base\b",
            "a redirect": r"http-equiv\s*=\s*[\"']?\s*refresh", "a shadow root": r"\bshadowrootmode\b"}
# From the start of a <link>: its first `rel`, as browsers read it, names an icon and nothing else.
_ICON = (r"""(?:\s+(?!rel\b)[^\s"'>/=]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>]+))?)*"""
         r"""\s+rel\s*=\s*(["']?)\s*(?:(?:shortcut|mask-icon|(?:apple-touch-)?icon(?:-precomposed)?)\s*)+\1(?=[\s/]|\Z)""")
# The same, inside one tag or statement: what starts it, what ends it and what to look for.
_CAVEATS_WITHIN = (("data: styles", r"<link\b", ">", rf"\A(?!{_ICON})[\s\S]*?\bdata:"), ("data: styles", "@import", ";", r"\bdata:"),
                   ("styles switched by media", r"<link\b", ">", rf"\A(?!{_ICON})[\s\S]*?\bmedia\s*="),
                   ("styles switched by media", r"<style\b", ">", r"\bmedia\s*="))


def _caveats(text):
    found = [label for label, pattern in _CAVEATS.items() if re.search(pattern, text, re.I)]
    # Splitting keeps this linear: a pattern would rescan the rest of the page from every start.
    found += (label for label, start, end, wanted in _CAVEATS_WITHIN
              if any(re.search(wanted, piece.partition(end)[0], re.I) for piece in re.split(start, text, flags=re.I)[1:]))
    return list(dict.fromkeys(found))


def _uncomment(text):
    kept, start = [], 0
    while (opened := text.find("/*", start)) >= 0 and (closed := text.find("*/", opened + 2)) >= 0:
        kept.append(text[start:opened])
        start = closed + 2
    return " ".join((*kept, text[start:]))


def _css(text):
    text = _uncomment(text)
    text = re.sub(r"\\(?:([0-9a-f]{1,6})\s?|(.))", lambda match: match[2] or chr(min(int(match[1], 16), 0x10FFFF)),
                  text, flags=re.I)
    return [first or second for first, second in _CSS.findall(text)]


def _names(text):
    """Every piece of source that could name a file. The caller keeps only names of files that exist."""
    cuts = (r"[\"'`<>\r\n?#]", r"[\"`<>\r\n?#]", r"[\s\"'`<>=?#]", r"[\s\"'`<>=,;()?#]")
    return [part for cut in cuts for part in re.split(cut, text) if len(part) < 260 and ("." in part or "/" in part)]


class _Links(HTMLParser):
    """Collect the files a page declares, so that missing and remote ones can be reported."""
    def __init__(self, text):
        super().__init__()
        self.links, self.base, self.inside = [], "", None
        # A tag that never ends does nothing in a browser. Thousands of them can keep an older Python busy for hours.
        end = text.find("<", text.rfind(">") + 1)
        self.feed(text if end < 0 else text[:end])
        self.close()

    def handle_starttag(self, tag, attrs):
        self.inside = tag
        given = {name: value for name, value in reversed(attrs) if value}
        if tag == "base":
            self.base = self.base or given.get("href", "")
            return
        rel = given.get("rel", "").lower()
        for name, value in given.items():
            if name in ("src", "poster", "background") or name == "data" and tag == "object":
                self.links.append(value)
            elif name in ("href", "xlink:href"):
                if tag not in ("a", "area", "link") or tag == "link" and re.search("stylesheet|icon|preload|manifest", rel):
                    self.links.append(value)
            elif name == "content":
                self.links += re.findall(r"^[\d.\s]*[;,]\s*url\s*=\s*[\"']?([^\"']+)", value, re.I)
            elif name in ("srcset", "imagesrcset"):
                self.links += (part for part in re.split(r"\s+|,(?=\s|$)|(?<=[xw]),", value)
                               if not re.fullmatch(r"[\d.]*[xwh]?", part))
            elif name == "style":
                self.links += _css(value)
            elif name == "srcdoc":
                inner = _Links(value)
                self.links += (urljoin(inner.base, link) for link in inner.links)

    def handle_endtag(self, tag):
        self.inside = None

    def handle_data(self, data):
        if self.inside == "style":
            self.links += _css(data)


def _join(base, link, site):
    """Resolve a link. With --root, one that starts with a single slash begins at `site`, as on a web server."""
    if site:
        link = link.replace("\\", "/")
        if re.match("/(?!/)", link):
            base, link = site, "." + link
    return urljoin(base, link)


def _prefix(folder):
    """How a file address in this folder begins, after `file://`."""
    return unquote(urlsplit(folder.as_uri()).path).rstrip("/") + "/"


def _resolve(base, link, root, site):
    """Return the link's steps below the covered folder, or else why it isn't covered and any other place on this disk.

    The page chooses this text. A share name alone makes Windows sign in to that server,
    so decide from the text, before any call that reaches the disk.
    """
    link = re.sub(r"[\t\r\n]", "", link).strip().replace("\\", "/")
    if not link or link.startswith("#"):
        return None, link, None, None
    try:
        url = _join(base, link, site)
        parts = urlsplit(url)
        path = unquote(parts.path, errors="strict")
    except ValueError:
        return None, link, _OUTSIDE, None
    if parts.scheme in ("data", "about", "blob", "javascript"):
        return None, link, None, None
    if parts.scheme != "file" and len(parts.scheme) != 1:
        return None, url, _REMOTE, None
    if parts.scheme != "file" or parts.netloc:
        return None, link, _OUTSIDE, None
    if not path.startswith(root):
        return None, link, _OUTSIDE, path
    return path[len(root):].split("/"), path[len(root):], None, None


class _Folder:
    """Find files by listing a folder. A name from the page is only compared, never opened."""
    def __init__(self, folder):
        self.folder, self.listed = folder, {}

    def entries(self, folder):
        if folder not in self.listed:
            try:
                with os.scandir(folder) as rows:
                    rows = list(rows)
            except OSError:
                rows = []
            # Windows and macOS ignore case. Where both spellings exist, the exact one wins.
            self.listed[folder] = {row.name.casefold(): row for row in rows} | {row.name: row for row in rows}
        return self.listed[folder]

    def find(self, steps):
        """Refuse links and junctions at every step, as pagecheck.local_path does."""
        folder, mode = self.folder, stat.S_IFDIR
        for step in steps:
            entries = self.entries(folder) if stat.S_ISDIR(mode) else {}
            if (entry := entries.get(step) or entries.get(step.casefold())) is None:
                return None, _MISSING
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return None, _LINKED
            folder, mode = Path(entry.path), info.st_mode
        return (folder, None) if stat.S_ISREG(mode) else (None, _MISSING)


def _read(path, limit):
    with open(path, "rb") as stream:
        data = stream.read(limit + 1)
    return data if len(data) <= limit else None


def _bases(document, page, text, site):
    """Where a name in this page may lead. A <base> can be inert or hidden from the parser, so try them all."""
    named = (re.search(r"\bhref\s*=\s*[\"']?([^\"'\s>]+)", piece.partition(">")[0], re.I)
             for piece in re.split(r"<base\b", text, flags=re.I)[1:])
    bases = tuple(dict.fromkeys((document, page, *(_join(page, match[1], site) for match in named if match))))
    if len(bases) > 10:
        raise ValueError("The page has too many different <base> addresses to follow.")
    return bases


def files(page, ours=(), top=None):
    """Hash a page and the files it loads from its own folder, or from `top`, a folder above it that --root names. Say what
    that leaves out and return the bytes.

    `ours` are the audit's own files. A page that only mentions them doesn't depend on them.
    """
    ours = {os.path.normcase(os.path.abspath(name)) for name in ours}
    covered = top or page.parent
    root, site = _prefix(covered), top and top.as_uri().rstrip("/") + "/"
    folder, left = _Folder(covered), _TOTAL_LIMIT
    found, contents, seen, omitted, queue = {}, {}, set(), set(), [(page, page.as_uri())]
    caveats, beyond = [], set()

    def follow(bases, link, document, declared):
        """Queue the file from any base that has it. Otherwise say why it is left out."""
        left_out = []
        for base in bases:
            steps, shown, reason, elsewhere = _resolve(base, link, root, site)
            if steps:
                path, reason = folder.find(steps)
                if path and not declared and os.path.normcase(path) in ours:
                    omitted.add((shown, "one of this audit's own files"))
                    left_out = None
                # In a whole site, that is nearly always where a link leads. Say so, in case a script does load it.
                elif path and not declared and top and path.suffix.lower() in _MARKUP[:3]:
                    omitted.add((shown, _PAGE))
                    left_out = None
                elif path:
                    queue.append((path, document))
                    left_out = None
            if left_out is not None and reason:
                left_out.append((shown, reason, elsewhere))
        for shown, reason, elsewhere in left_out or ():
            if declared and reason == _MISSING:
                found[shown] = None
            if declared or reason == _LINKED or reason == _OUTSIDE and _ESCAPE.fullmatch(shown):
                omitted.add((shown, _ABOVE if top and reason == _OUTSIDE else reason))
                # A path in running text is no sign that the page uses that file.
                if elsewhere and declared:
                    beyond.add(elsewhere)

    while queue:
        path, document = queue.pop()
        if (path, document) in seen:
            continue
        seen.add((path, document))
        name, suffix = path.relative_to(covered).as_posix(), path.suffix.lower()
        if name not in contents:
            data = contents[name] = _read(path, HTML_LIMIT if path == page else min(_FILE_LIMIT, left))
            if data is None:
                if path == page:
                    raise too_large(page.stat().st_size)
                omitted.add((name, _LARGE))
            else:
                left -= len(data)
                found[name] = sha256(data).hexdigest()
        data = contents[name]
        if data is None or path != page and suffix in _MEDIA:
            continue
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")
        # A script can load files relative to itself or to its page.
        links, bases = [], (path.as_uri(), document)
        if path == page or suffix in _MARKUP:
            parsed = _Links(text)
            links, document = parsed.links, _join(path.as_uri(), parsed.base.strip(), site)
            # Browsers and this parser can disagree about comments and raw text, so search the source as well.
            whole = text + "\n" + unescape(text)
            bases = _bases(document, path.as_uri(), whole, site)
            if path == page:
                caveats += _caveats(whole)
            text = _ELSEWHERE.sub(r"\1", whole)
        elif suffix == ".css":
            links = _css(text)
            caveats += (label for label in _caveats(text) if label == "data: styles")
        for link in dict.fromkeys(links):
            follow(bases[:1], link, document, True)
        for hint in dict.fromkeys(_names(text) + _css(text)):
            follow(dict.fromkeys(bases), hint, document, False)
    # The page may also embed what it names elsewhere, or name itself.
    omitted = sorted((name, reason) for name, reason in omitted if reason != _PAGE or name not in found)
    shown = page.relative_to(covered).as_posix()
    own = found.pop(shown)
    linked = sorted(found.items())
    # With --root a link can lead elsewhere, so the version differs even where the files are the same.
    return dict(hash=digest([own, linked, shown] if top else [own, linked]), files=[shown, *(name for name, value in linked if value)],
                not_covered=[f"{name} ({reason})" for name, reason in omitted],
                missing=[name for name, reason in omitted if reason == _MISSING], caveats=list(dict.fromkeys(caveats)),
                beyond=sorted(beyond), contents={name: data for name, data in contents.items() if data is not None})


def nearest_root(page, beyond):
    """The folder that --root should name to reach the most of these files, or None. This lists folders above the page and
    compares names. It opens no file, and never suggests a home folder, a whole disk or anything above them."""
    home, best, most = Path(os.path.expanduser("~")), None, 0
    for top in (page.parent, *page.parent.parents):
        if top != page.parent and (top in (home, *home.parents) or top == top.parent):
            break
        root, folder = _prefix(top), _Folder(top)
        reached = sum(folder.find((path[len(root):] if path.startswith(root) else path[1:]).split("/"))[0] is not None for path in beyond)
        if reached > most:
            best, most = top, reached
        if most == len(beyond):
            break
    return best


def copy(contents, folder):
    """Write the hashed bytes to an empty folder, so that Chrome measures those and not a later version."""
    for name, data in contents.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


def version(page_hash, brief, book, root=None, *, mode=None, steps=None):
    """Answers and claims add rules without voiding the rest, so `features`, `style`, `look`, `goal` and `row_limit_px` stay out.
    `root` is the way from the page's folder to the one that --root names."""
    context = {key: value for key, value in brief["context"].items()
               if key not in ("features", "style", "look", "goal", "row_limit_px")}
    result = dict(page=page_hash, brief=digest(context),
                  rules=digest(sorted([row["id"], row["level"], row["requirement"], row["test"]] for row in book)))
    if root:
        result["root"] = root
    if mode is not None:
        result["mode"] = mode
    if steps is not None:
        result["steps"] = steps
    return result


# ------------------------------------------------------------- evidence files
_INVISIBLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
_NOBODY = ("anonymous", "na", "none", "tbd", "unknown")


_POLISH_WORDS = frozenset({
    "looks", "look", "clean", "modern", "polished", "good", "nice", "great", "fine", "clear",
    "balanced", "intuitive", "smooth", "sleek", "aesthetic", "pretty", "readable", "easy",
    "ok", "okay", "visually", "very", "well", "designed", "design", "page", "site", "ui",
    "layout", "interface", "all", "everything", "seems", "appears", "is", "are", "was", "were",
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with", "it", "this", "that",
    "no", "issues", "problems", "faults", "found", "works", "working",
    "fluent", "crisp", "consistent", "legible", "accessible", "compliant", "usable", "obvious",
    "simple", "minimal", "neat", "tidy", "sharp", "professional", "harmonious", "effortless",
    "solid", "proper", "adequate", "appropriate", "checked", "verified", "passed", "safe", "overall",
})


def _polish_only(text):
    words = _words(text)
    return bool(words) and not any(ch.isdigit() for ch in text) and all(word in _POLISH_WORDS for word in words)


def _words(text):
    text = "".join(c for c in _INVISIBLE.sub("", normalize("NFKC", text)).casefold() if category(c) != "Cf")
    return re.findall(r"[^\W_]+", text)


def _person_key(text):
    text = _INVISIBLE.sub("", identity(text, "person")) if text.strip() else ""
    name = "".join(c for c in text if category(c)[0] in "LMN")
    return "" if name in _NOBODY else name


def _people(value):
    """Split a name into comparable identities. Spacing, case and punctuation don't make a new person."""
    # A role in brackets isn't another person, unless there is nothing else.
    outside = re.sub(r"\([^()]*\)|\[[^][]*\]", " ", value)
    parts = re.split(r"[][,;&/|+()\n]|\b(?:and|or|with|plus)\b", outside if _person_key(outside) else value, flags=re.I)
    return {name for part in parts if (name := _person_key(part))} if _person_key(value) else set()


def _raw_people(value):
    """Split a name into comparable identities without stripping parenthetical/bracketed roles."""
    parts = re.split(r"[,;&/|+\n]|\b(?:and|or|with|plus)\b", value, flags=re.I)
    return {name for part in parts if (name := _person_key(part))} if _person_key(value) else set()


def _mapping(value, label, allowed):
    value = {} if value is None else value
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected a mapping")
    for key in value:
        if key not in allowed:
            raise ValueError(f"{label}: unknown field {key!r}")
    return value


class _Records(UniqueLoader):
    """In plain text YAML drops everything from a # that follows a space. In a record or a reason that is lost evidence."""
    _DROPPED = re.compile(r"[ \t]+#|[ \t]*\n([ \t]+)#")

    def construct_mapping(self, node, deep=False):
        texts = [pair for pair in node.value if pair[0].value in ("where", "observed", "method", "made_by", "checked_by")]
        texts += (pair for key, value in node.value if key.value == "absent" and isinstance(value, yaml.MappingNode)
                  for pair in value.value)
        for key, value in texts:
            if getattr(value, "style", "") is not None:
                continue
            end = value.end_mark
            dropped = self._DROPPED.match(end.buffer, end.pointer)
            # On the next line, a # is only part of the value if it is indented further than the key.
            if dropped and (dropped[1] is None or len(dropped[1]) > key.start_mark.column):
                line = end.line + dropped[0].count("\n") + 1
                raise ValueError(f"{self.name}, line {line}: `{key.value}` is cut off at the #; put quotes around it")
        return super().construct_mapping(node, deep)


def _text(value, label):
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{label}: expected text; put it in quotes")
    return (value or "").strip()


def read(path, number, known, features):
    """Validate one evidence file against the known rule IDs and the features a brief can have."""
    try:
        document = load_yaml(Path(path), _Records)
    except (OSError, UnicodeDecodeError):
        raise ValueError(f"Could not read evidence file {number}. Use an existing local UTF-8 YAML file.") from None
    except yaml.YAMLError as exc:
        raise ValueError(f"{Path(path).name} {near(exc)}. Put double quotes around each text, or single quotes if it has a "
                         "double quote or a backslash in it.") from None
    label = Path(path).name
    document = _mapping(document, label, ("version", "made_by", "checked_by", "absent", "records"))
    stamp = _mapping(document.get("version"), f"{label}: version", (*_CHANGED, "root", "mode", "steps"))
    # This ends up in a command, so accept only a way up from the page.
    if (root := stamp.get("root")) and not (isinstance(root, str) and re.fullmatch(r"\.|\.\.(?:/\.\.)*", root)):
        raise ValueError(f"{label}: version.root: keep it as --start wrote it")
    absent = _mapping(document.get("absent"), f"{label}: absent", features)
    rows, seen = document.get("records"), set()
    if rows is not None and not isinstance(rows, list):
        raise ValueError(f"{label}: records: expected a list")
    entry = dict(name=label, version={key: _text(stamp.get(key), f"{label}: version.{key}") for key in (*_CHANGED, "root", "mode", "steps")
                                      if key in _CHANGED or stamp.get(key)},
                 absent={key: _text(value, f"{label}: absent.{key}") for key, value in absent.items()}, records=[],
                 **{key: _text(document.get(key), f"{label}: {key}") for key in ("made_by", "checked_by")})
    for index, row in enumerate(rows or (), 1):
        where = f"{label}: record {index}"
        row = _mapping(row, where, _FIELDS)
        rid = row.get("rule")
        if not isinstance(rid, str) or rid not in known:
            raise ValueError(f"{where}: unknown rule {rid!r}")
        if rid in seen:
            raise ValueError(f"{where}: {rid} is already recorded in this file")
        seen.add(rid)
        record = {key: _text(row.get(key), f"{where}: {key}") for key in _FIELDS[:-1]}
        if record["result"] and record["result"] not in RESULTS:
            raise ValueError(f"{where}: result: expected one of {', '.join(RESULTS)}, got {record['result']!r}")
        people = row.get("people")
        if people is not None and (type(people) is not int or people < 0):
            raise ValueError(f"{where}: people: expected a whole number")
        entry["records"].append(record | dict(people=people or 0))
    return entry


def _makers(sources):
    return set().union(*(_people(source["made_by"]) for source in sources))


def _raw_makers(sources):
    return set().union(*(_raw_people(source["made_by"]) for source in sources))


def _doubts(source, current, makers, raw_makers=None):
    """Reasons that nothing in this file can count in the design's favour."""
    stamp, changed = source["version"], dict(_CHANGED)
    if stamp.get("root") != current.get("root"):
        how = "without" if "root" not in stamp else "with another" if "root" in current else "with"
        changed["page"] = f"it was recorded {how} --root, so it may cover other files"
    yield from (f"the file has no version.{key}" if not stamp[key] else text
                for key, text in changed.items() if stamp[key] != current[key])
    if stamp.get("mode") != current.get("mode"):
        yield f"it was recorded with mode {stamp.get('mode') or 'default'}, not {current.get('mode') or 'default'}"
    if stamp.get("steps") != current.get("steps"):
        yield "the recorded live interaction steps changed since this was checked"
    checkers = _people(source["checked_by"])
    if not _people(source["made_by"]):
        yield "`made_by` is blank"
    if not checkers:
        yield "`checked_by` is blank"
    if checkers & makers:
        note = ""
        if raw_makers is not None and not (_raw_people(source["checked_by"]) & raw_makers):
            note = (" (parenthetical/bracketed roles are stripped when comparing identities; "
                    "use distinct session IDs for separate agent sessions)")
        yield f"{short(source['checked_by'])!r} is also named as the maker{note}"


def _outdated(source, current):
    """Is a failure in this file about an earlier page? Changing only the brief doesn't fix a page, and nor does leaving
    the version out."""
    stamp = {key: source["version"][key] for key in ("page", "rules")}
    return all(stamp.values()) and any(value != current[key] for key, value in stamp.items())


def audit(active, questions, looks, book, wording, current, measured, sources, methods):
    """Give every active rule one status. `active`, `questions` and `looks` come from the brief, `book` holds every rule,
    `wording` is all the rulebook's prose, `measured` is the page checker's report, `sources` come from read()
    and `methods` maps rules to check IDs."""
    makers = _makers(sources)
    raw_makers = _raw_makers(sources)
    judged = [(source, list(_doubts(source, current, makers, raw_makers))) for source in sources]
    rules, asked = {row["id"]: row for row in book}, {row["name"]: row for row in questions}
    said, claims, copied = defaultdict(set), {}, set()
    # Six words in a row that the rulebook also has were copied from it, whichever rule they belong to.
    for text in wording:
        words = _words(text)
        copied.update(tuple(words[i:i + 6]) for i in range(len(words) - 5))

    def claim(subject, text, vocabulary, counts):
        """Index what a statement adds to the rulebook's words and to numbers, so filler shows up as repetition."""
        own, words = set(_words(f"{subject} {vocabulary}")), _words(text)
        taken = {j for i in range(len(words) - 5) if tuple(words[i:i + 6]) in copied for j in range(i, i + 6)}
        added = " ".join(word for i, part in enumerate(words)
                         if i not in taken and part not in own and (word := re.sub(r"\d", "", part)))
        if counts:
            said[added].add(subject)
        claims[subject, text] = added

    for source, doubts in judged:
        for name, reason in source["absent"].items():
            if name in asked:
                claim(name, reason, asked[name]["question"], reason and not doubts)
        for record in source["records"]:
            if record["result"] in ("pass", "not-applicable") and record["rule"] in rules:
                rule = rules[record["rule"]]
                claim(rule["id"], record["observed"], f"{rule['title']} {rule['requirement']} {rule['test']}", not doubts)

    def repeated(subject, text):
        added = claims[subject, text]
        if not added:
            return "it adds nothing to the rulebook's own words and numbers; say what you saw on this page"
        peers = sorted(said[added] - {subject})
        if peers:
            shown = ", ".join(peers[:3]) + (f" and {len(peers) - 3} more" if len(peers) > 3 else "")
            return (f"beyond the rulebook's own words and numbers it says the same as {shown} ({short(added, 80)!r}); "
                    "add what you saw for this one, such as the element or its text")
        return ""

    found, recorded = defaultdict(list), defaultdict(list)
    for finding in measured["findings"]:
        found[finding["rule"]].append(finding)
    for source, doubts in judged:
        earlier = _outdated(source, current)
        for record in source["records"]:
            rid, result = record["rule"], record["result"]
            if rid not in rules:
                continue
            if not result and not _words(record["observed"]):
                continue
            reasons = []
            if not result:
                reasons = ["`result` is blank"]
            elif result != "fail":
                reasons = doubts + [f"`{key}` is blank" for key in ("where", "observed", "method")
                                    if not _words(record[key]) and (key, record[key]) != ("where", "*")]
                if _words(record["observed"]) and (again := repeated(rid, record["observed"])):
                    reasons.append(f"`observed`: {again}")
                if _words(record["observed"]) and _polish_only(record["observed"]):
                    reasons.append("`observed`: visual impression or polish words alone don't verify a rule (aesthetic-usability bias); "
                                   "state the concrete elements, measurements or user counts you observed")
                if result == "pass" and methods[rid] == "user-test" and not record["people"]:
                    reasons.append("a pass on this rule needs a test with people; give the number in `people`")
                if result == "not-applicable" and found[rid]:
                    reasons.append("`check` found something to review or couldn't measure it, so the rule applies")
                if result == "not-applicable" and any(look["claim"] == rid for look in looks):
                    reasons.append("the brief claims this look, so its test applies; drop the claim instead")
            recorded[rid].append(record | dict(file=source["name"], made_by=source["made_by"], checked_by=source["checked_by"],
                                               counted=not reasons, reasons=reasons, earlier_version=earlier))

    def judge(rule):
        """An earlier failure stands until counted evidence for this version settles it. A current one always stands."""
        rid = rule["id"]
        mine, records = found[rid], recorded[rid]
        counted = {row["result"] for row in records if row["counted"]} - {"fail"}
        for row in records:
            row["fixed"] = row["result"] == "fail" and row["earlier_version"] and bool(counted)
        if any(row["status"] == "FAIL" for row in mine) or any(row["result"] == "fail" and not row["fixed"] for row in records):
            evidence, status = "failed", "failed"
        elif counted:
            evidence, status = "passed", "verified" if "pass" in counted else "not applicable"
        else:
            evidence, status = "invalid" if records else "missing", "unverified"
        note = _measured(rid, mine, measured["counts"]) if status == "unverified" and rule["check"] == "in part" else ""
        return rule | dict(status=status, evidence=evidence, note=note, findings=mine, records=records)

    rows = [judge(rule) for rule in active]
    inside = {row["id"] for row in active}
    others = {rid: judge(rule) for rid, rule in rules.items() if rid not in inside and (found[rid] or recorded[rid])}

    answers = []
    for question in questions:
        name, accepted, reasons = question["name"], [], []
        for source, doubts in judged:
            if not (text := source["absent"].get(name)):
                continue
            again = repeated(name, text)
            polish = ("visual impression or polish words alone don't verify absence (aesthetic-usability bias); "
                      "state what you inspected on the page") if _words(text) and _polish_only(text) else ""
            clashes = [f"{rid} has a finding or a record, so the page seems to have it" for rid in question["rules"] if rid in others
                       and (found[rid] or others[rid]["status"] == "failed"
                            or any(row["result"] == "pass" and not row["earlier_version"] for row in recorded[rid]))]
            against = [*doubts, *filter(None, [again, polish]), *clashes]
            reasons += (f"{source['name']}: {doubt}" for doubt in against)
            if not against:
                accepted.append(text)
        answers.append(question | dict(absent=accepted[0] if accepted else None, reasons=[] if accepted else reasons))

    status = {row["id"]: row["status"] for row in rows}
    outside = [row for row in others.values() if row["status"] == "failed"]
    blocked = any(row["absent"] is None and row["must"] > 0 for row in answers) or any(row["level"] == "must" for row in outside)
    counts = {level: {status: 0 for status in STATUSES} for level in ("must", "should")}
    for row in rows:
        counts[row["level"]][row["status"]] += 1
    return dict(verdict=verdict([(row["level"], row["evidence"]) for row in rows], blocked), counts=counts, rules=rows,
                questions=answers, outside_failures=outside,
                fixed=[record for row in (*rows, *others.values()) if row["status"] != "failed"
                       for record in row["records"] if record["fixed"]],
                looks=[dict(id=look["id"], name=look["name"], claim=look["claim"], status=status[look["claim"]]) for look in looks],
                overruled=[f"{source['name']}: absent {name}: the brief says otherwise" for source in sources
                           for name, reason in source["absent"].items() if reason and name not in asked],
                not_counted=[record for row in (*rows, *others.values()) for record in row["records"] if record["reasons"]],
                sources=[{key: source[key] for key in ("name", "made_by", "checked_by")} for source in sources],
                measured=tally(measured), names=measured.get("names", {}), scope=measured["scope"], limit=LIMIT)


def step(report, sources, current):
    """Say what to do about this verdict, and whether that takes a new evidence file. None means there is nothing to run."""
    if report["verdict"] == "verified":
        return [LIMIT, "It doesn't mean that the design is safe or meets a standard. If the page, the brief or the rules change, "
                "it has to be checked again."], None
    broken = [row for row in (*report["rules"], *report["outside_failures"]) if row["status"] == "failed" and row["level"] == "must"]
    if any(finding["status"] == "FAIL" for row in broken for finding in row["findings"]) or any(
            record["result"] == "fail" and not record["earlier_version"] for row in broken for record in row["records"]):
        return ["Next: fix what failed. The fixed page needs a new evidence file, filled in by someone who didn't fix it. "
                "After the fix, run:"], True
    # A maker's file can't count, however much more they add to it.
    makers = _makers(sources)
    usable = [source for source in sources if source["version"] == current and not _people(source["checked_by"]) & makers]
    if not usable:
        return ["Next: no evidence counts for this version of the page yet. Start a file for it:"], True
    rules = {row["id"] for row in report["rules"] if row["level"] == "must" and row["status"] == "unverified"}
    rules.update(row["id"] for row in broken)
    # A yes in the brief adds rules that no file has a record for.
    if new := len(rules.difference(record["rule"] for source in usable for record in source["records"])):
        return [f"Next: {new} required rule{'s have' if new != 1 else ' has'} no record yet. Start another file, and fill in "
                "only what is still open:"], True
    questions = sum(row["absent"] is None and row["must"] > 0 for row in report["questions"])
    left = [f"{count} {noun}{'s' * (count != 1)}" for count, noun in ((len(rules), "required rule"), (questions, "question")) if count]
    stands = " What failed on an earlier version counts until someone checks it again." if broken else ""
    return [f"Next: settle what is still open in {usable[-1]['name']} ({', '.join(left)}).{stands} Then run this again:"], False


# What `check` has to sample before silence about a rule says anything. `looks` counts it for the rules of claimed looks.
_DEFAULT_SAMPLES = dict.fromkeys(("color-contrast", "color-polarity", "type-user-scaling", "type-spacing-override", "type-language",
                                  "state-orientation", "shape-text-alternatives", "shape-media-proportion", "shape-signifiers",
                                  "space-no-overlap", "state-semantic-structure", "state-bypass-blocks", "time-limits",
                                  "color-not-alone", "state-platform-conventions"), "text_runs")
_DEFAULT_SAMPLES |= dict.fromkeys(("state-target-size", "state-label-in-name", "state-focus-order", "state-accessible-names",
                                   "state-link-purpose", "state-forms", "color-forced-colors", "color-value-hierarchy"), "targets")
_SAMPLES = getattr(pagecheck, "RULE_SAMPLES", _DEFAULT_SAMPLES)


def kinds(findings):
    """Sort findings as the headline counts them. Unexercised keyboard focus review is nothing to review."""
    groups = {"failed": [], "to review": [], "not measured": []}
    for row in findings:
        if row.get("reason") or row["status"] == "UNKNOWN":
            groups["not measured"].append(row)
        elif not (row["rule"] == "state-focus-visible" and row["status"] == "REVIEW" and row["observed"] == "keyboard interaction not exercised"):
            groups["failed" if row["status"] == "FAIL" else "to review"].append(row)
    return groups


def tally(measured):
    """Count the elements that failed, need review or weren't measured, as the Audit page does. A fault of the whole page counts once."""
    found = {}
    for kind, rows in kinds(measured["findings"]).items():
        found[kind] = set()
        for row in rows:
            # A note about the whole page says nothing about how many of its elements were missed.
            if row.get("reason") and row["where"] == "document":
                continue
            places = [where.partition(" [childNodes[")[0] for where in row.get("places") or [row["where"]]]
            colours = row.get("foreground"), *row.get("background", ())
            found[kind] |= {(row["rule"], row.get("reason") or row["observed"], row.get("scheme"), colours, place)
                            for place in (["page"] if "overflow_px" in row else places)}
    return {kind: len(rows) for kind, rows in found.items()}


def _measured(rid, findings, counts):
    tally = Counter(row["status"] for row in findings)
    detail = ", ".join(f"{tally[key]} {text}" for key, text in (("REVIEW", "to review"), ("UNKNOWN", "not measured"))
                       if tally[key])
    if counts.get(_SAMPLES.get(rid)) or counts.get("looks", {}).get(rid):
        return f"partly measured: {detail}" if detail else "partly measured, no fault found"
    return detail if tally["REVIEW"] else "not measured"


# --------------------------------------------------------------------- output
def _earlier(sources, current):
    """What these files already say about each question and rule, in lines for whoever checks next.
    Also which rules have a failure that still stands, and which are settled by a file that counts."""
    said, failed, stands, settled, makers = defaultdict(list), set(), set(), set(), _makers(sources)
    for source in sources:
        outdated, counts = _outdated(source, current), not any(_doubts(source, current, makers))
        which = "this" if source["version"] == current else "an earlier" if all(source["version"].values()) else "an unnamed"
        who = f"On {which} version, {short(source['checked_by'], 120) or 'someone unnamed'}"
        holds = [] if counts else ["Check that it still holds."]
        for name, reason in source["absent"].items():
            if _words(reason):
                said[name] += [f"{who} wrote: {short(reason, 1000)}", *holds]
        for record in source["records"]:
            rid, result, observed = record["rule"], record["result"], record["observed"]
            if not result and not _words(observed):
                continue
            what = {"pass": "a pass", "fail": "a failure", "": "a note without a result"}.get(result, result)
            text = [f"{who} recorded {what} at {short(record['where']) or 'an unnamed place'}: "
                    f"{short(observed, 1000) or 'no detail given'}", *([f"Method: {short(record['method'])}"] if record["method"] else [])]
            if result == "fail":
                (failed if outdated else stands).add(rid)
                said[rid][:0] = [*text, *["Check whether it is fixed."] * outdated]
            else:
                said[rid] += [*text, *holds]
                if result and counts:
                    settled.add(rid)
    return said, (failed - settled) | stands, settled - stands


def template(current, active, questions, looks, methods, book, implied, unclaimed, sources,
             recommended=False, scripted=False, compact=False, blind=False, check_hints=None):
    """Write a blank evidence file, and count its records. Everything that would count is left for the checker to fill in.

    What earlier files say is only a comment, because someone has to look at this version again.
    `recommended` asks for those rules too. `scripted` pages need more than this file can say about each rule.
    `compact` emits a concise 1-line `# [tier · axiom · check]` header per record.
    `blind` brings previously failed rule IDs first without pasting prior observed/absent prose.
    `check_hints` maps rule IDs to read-only `# check: ...` context lines while leaving `result:` blank."""
    def comment(text, indent="  "):
        text = "".join(c if c.isprintable() else " " for c in text)
        return wrap(" ".join(text.split()), 100, initial_indent=indent + "# ", subsequent_indent=indent + "#   ",
                    break_long_words=False, break_on_hyphens=False)

    said, failed, answered = _earlier(sources, current)

    def before(name):
        if blind:
            return []
        return [line for text in said.get(name, ()) for line in comment(text)]

    def hints(rid):
        if not check_hints:
            return []
        return [line for text in check_hints.get(rid, ()) for line in comment(f"check: {text}")]

    def header(row):
        if compact:
            parts = [part for part in (row.get("tier"), row.get("axiom"), methods.get(row["id"])) if part]
            label = " · ".join(parts) if parts else row["level"]
            return [f"  # [{label}]"]
        return [*comment(row["title"]), *comment(f"To pass: {row['requirement']}"), *comment(row["test"])]

    rules = {row["id"]: row for row in book}
    # A look's tests are asked for at any level: most claims rest on a `should`.
    claimed = [(look, [look["claim"], *look["rules"]]) for look in looks]
    grouped = {rid for _, refs in claimed for rid in refs}
    required = [row["id"] for row in active if row["level"] == "must" and row["id"] not in grouped]
    others = [rid for rid in said if rid in rules and rid not in grouped.union(required)]
    rest = [row["id"] for row in active if row["id"] not in grouped.union(required, others)]
    done = [rid for rid in (*required, *others) if rid in answered]
    user_test_must = [row["id"] for row in active if row["level"] == "must" and methods.get(row["id"]) == "user-test"]
    lines = ["# Evidence for one version of one page. A blank result means not checked yet.",
             "# Above each record are the rule, what it takes to pass and how to test it.",
             "# Record what you saw, where and how, so someone else can repeat it.",
             "# Visual impression or polish words alone don't count as evidence; state concrete elements,",
             "#   measurements or user counts.",
             "# Write inside the double quotes. If your text has a double quote or a backslash in it, put",
             "#   single quotes around it instead.",
             "# Records are ordered by kind of harm. Start with what could do most harm on this page.",
             *(comment(f"Note: {len(user_test_must)} required rule{'s' if len(user_test_must) != 1 else ''} need a user test "
                       f"with people (fill in `people:` for a pass): {', '.join(user_test_must)}.", "") if user_test_must else ()),
             *(comment(f"The {len(rest)} recommended rules that aren't here don't change the verdict. To have them too, start a "
                       "file with --recommended.", "") if rest and not recommended else ()),
             *(comment(SCRIPTED, "") if scripted else ()),
             "version:", *(f'  {key}: "{value}"' for key, value in current.items()),
             'made_by: ""   # whoever made or last changed the design; separate several names with commas',
             'checked_by: ""  # someone else',
             "", *comment("The brief switched these on without asking. If one of them is wrong, record its rules as "
                          "not-applicable and say how you know.", "")]
    for name, line in implied.items():
        refs = [row["id"] for row in active if row["scope"] == scope_label(name) and row["level"] == "must"]
        lines += comment(f"{name}, by `{line}`: {QUESTIONS[name]} Its rules: {', '.join(refs)}", "")
    lines += ["", "# For each thing that the design doesn't have, say how you know, each in its own words.",
              "# Leave a don't know blank. Leave a yes blank too, and add it to `features` in the brief.", "absent:"]
    for row in questions:
        lines += [*comment(row["question"]), *before(row["name"]), f'  {row["name"]}: ""']
    if unclaimed:
        lines += ["", *comment("These are looks. Leave them blank, unless the audit says that the page measures as one that "
                               "you don't claim. Then say why not.")]
        for name in unclaimed:
            lines += [*before(name), f'  {name}: ""']
    lines += ["", "records:       # result: pass, fail or not-applicable; where: a CSS selector or page"]
    groups = [(["These failed before, so check them first."], [rid for rid in (*required, *others) if rid in failed]),
              (["The other required rules."] if failed else [], [rid for rid in required if rid not in failed | answered]),
              *(([f"Look: {look['name']}. {look['means']}"
                  + (f" The brief claims it with `{look['set_by'].replace(':', ': ')}`." if look["set_by"] else ""),
                  "The first record tests the claim."], refs) for look, refs in claimed),
              (["Not required, but checked before."], [rid for rid in others if rid not in failed | answered]),
              (["Recommended. These don't change the verdict."], rest if recommended else []),
              (["Already answered for this version. Skip these, unless the audit didn't count an answer or you saw something else."], done)]
    # A look's records stay together, so one failure brings them all forward.
    for heading, refs in sorted(groups, key=lambda group: failed.isdisjoint(group[1])):
        lines += ["", *(line for text in heading for line in comment(text))] if heading and refs else []
        for row in map(rules.get, refs):
            lines += ["", *header(row), *hints(row["id"]), *before(row["id"]),
                      f"  - rule: {row['id']}", "    result:", '    where: ""', '    observed: ""', '    method: ""']
            if methods[row["id"]] == "user-test":
                lines.append("    people:   # a pass needs people: how many took part")
    must = sum(row["level"] == "must" for row in active)
    extra = len(rest) if recommended else 0
    return "\n".join(lines) + "\n", dict(blank=len(required) + len(grouped) + len(others) + extra, required=must, checked_before=len(others),
                                         earlier=len(said), answered=len(done), recommended=extra, left_out=len(rest) - extra)


class _QuotedDumper(yaml.SafeDumper):
    """Double-quote string values so `#`, `:`, and YAML keywords can never truncate or coerce evidence."""


_QuotedDumper.add_representer(str, lambda dumper, data: dumper.represent_scalar("tag:yaml.org,2002:str", data, style='"'))


def record_entry(path, *, rule=None, result=None, where=None, observed=None, method=None,
                 people=None, absent=None, made_by=None, checked_by=None,
                 known_rules=None, features=None, methods=None):
    """Update an existing evidence YAML file atomically with quoting and immediate validation."""
    target = Path(path)
    try:
        document = load_yaml(target, _Records)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read evidence file {target.name}: {exc}") from None
    except yaml.YAMLError as exc:
        raise ValueError(f"{target.name} {near(exc)}.") from None
    if not isinstance(document, dict):
        raise ValueError(f"{target.name}: expected a YAML mapping")

    if rule is None and any(value is not None for value in (result, where, observed, method, people)):
        raise ValueError("`rule` is required when recording a rule entry")

    if made_by is not None:
        if not isinstance(made_by, str):
            raise ValueError("made_by: expected text")
        document["made_by"] = made_by.strip()
    if checked_by is not None:
        if not isinstance(checked_by, str):
            raise ValueError("checked_by: expected text")
        document["checked_by"] = checked_by.strip()

    if absent is not None:
        if not isinstance(absent, dict):
            raise ValueError("absent: expected a mapping of feature name to reason")
        existing_absent = document.get("absent")
        if existing_absent is None:
            existing_absent = {}
        elif not isinstance(existing_absent, dict):
            raise ValueError(f"{target.name}: absent: expected a mapping")
        for key, value in absent.items():
            if features is not None and key not in features:
                raise ValueError(f"absent.{key}: unknown feature {key!r}")
            if not isinstance(value, str):
                raise ValueError(f"absent.{key}: expected text")
            cleaned = value.strip()
            if _words(cleaned) and _polish_only(cleaned):
                raise ValueError(f"absent.{key}: visual impression or polish words alone don't verify absence; "
                                 "state what you inspected on the page")
            existing_absent[key] = cleaned
        document["absent"] = existing_absent

    if rule is not None:
        if not isinstance(rule, str) or (known_rules is not None and rule not in known_rules):
            raise ValueError(f"unknown rule {rule!r}")
        if result is not None and result != "" and result not in RESULTS:
            raise ValueError(f"result: expected one of {', '.join(RESULTS)}, got {result!r}")
        for field_name, field_value in (("where", where), ("observed", observed), ("method", method)):
            if field_value is not None and not isinstance(field_value, str):
                raise ValueError(f"{field_name}: expected text")
        if people is not None and (type(people) is not int or people < 0):
            raise ValueError("people: expected a whole number")

        records = document.get("records")
        if records is None:
            records = []
        elif not isinstance(records, list):
            raise ValueError(f"{target.name}: records: expected a list")
        existing = next((row for row in records if isinstance(row, dict) and row.get("rule") == rule), None)
        if existing is None:
            existing = dict(rule=rule, result="", where="", observed="", method="")
            if people is not None or (methods and methods.get(rule) == "user-test"):
                existing["people"] = 0
            records.append(existing)
        document["records"] = records

        eff_result = (result if result is not None else (existing.get("result") or ""))
        eff_observed = (observed.strip() if observed is not None else (existing.get("observed") or ""))
        if eff_result in ("pass", "not-applicable") and _words(eff_observed) and _polish_only(eff_observed):
            raise ValueError("observed: visual impression or polish words alone don't verify a rule "
                             "(aesthetic-usability bias); state the concrete elements, measurements or user counts you observed")
        eff_people = people if people is not None else (existing.get("people") or 0)
        if eff_result == "pass" and methods and methods.get(rule) == "user-test" and not eff_people:
            raise ValueError(f"{rule}: a pass on a user-test rule needs `people` > 0")

        if result is not None:
            existing["result"] = result
        if where is not None:
            existing["where"] = where.strip()
        if observed is not None:
            existing["observed"] = observed.strip()
        if method is not None:
            existing["method"] = method.strip()
        if people is not None:
            existing["people"] = people

    rendered = yaml.dump(document, Dumper=_QuotedDumper, sort_keys=False, allow_unicode=True)
    tmp_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False, suffix=".tmp") as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(rendered)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return document


def short(text, limit=300):
    """Pages and evidence files choose this text. Don't let one value bury the report."""
    return text if len(text) <= limit else text[:limit] + "…"


def listed(names, limit=10):
    return ", ".join(short(name, 120) for name in names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def lost(missing, root):
    """Name the files that aren't there, by what visitors may notice. With --root their names start there."""
    groups = defaultdict(list)
    for name in missing:
        groups[_LOST.get(os.path.splitext(name)[1].lower())].append(name)
    for harm, names in groups.items():
        yield f"Missing {'from the --root folder' if root else 'beside the page'}: {listed(names)}." + (f" Visitors may {harm}." if harm else "")


def switched(implied):
    """Name what a brief switched on without being asked, and by which of its lines."""
    lines = defaultdict(list)
    for name, line in implied.items():
        lines[line].append(name)
    return "; ".join(f"{', '.join(names)} ({line})" for line, names in lines.items())


def elements(wheres):
    """The first of the places in each element, which can hold several pieces of text."""
    first = {}
    for where in wheres:
        first.setdefault(where.partition(" [childNodes[")[0], where)
    return list(first.values())


def places(wheres, names, limit):
    """Name elements by what their author would look for, and count those that share a name. Return the rest as a number."""
    counted = Counter(names.get(where, where.partition(" [childNodes[")[0]) for where in wheres)
    first = list(counted.items())[:limit]
    return [name + (f" × {count}" if count > 1 else "") for name, count in first], len(wheres) - sum(count for _, count in first)


def located(wheres, names):
    shown, more = places(elements(wheres), names, 3)
    return ", ".join(shown) + (f" and {more} more" if more else "")


def assessment(finding):
    """The observation and limit already explain ordinary faults; preserve exceptions with their evidence."""
    decision = intent.disposition(finding)
    return decision, intent.explain(finding) if decision in ("intentional", "exempt") else ""


def seen(findings, names, limit=None):
    """Group equal measurements only within one status, disposition and reason."""
    if not findings:
        return
    alike = defaultdict(lambda: defaultdict(list))
    for finding in findings:
        decision, reason = assessment(finding)
        group = alike[finding["status"], decision, reason]
        group[finding["observed"], finding.get("expected"), finding.get("state")] += finding.get("places") or [finding["where"]]
    for (status, decision, reason), group in alike.items():
        yield f"    {status} ({decision})" + (f" — preserve: {reason}" if reason else "")
        label = "Measured" if status == "FAIL" else "Reported"
        for index, ((observed, expected, state), wheres) in enumerate(group.items()):
            if index == limit:
                yield f"    and {len(group) - index} more like this"
                break
            detail = f"; expected {expected}" if expected else ""
            where = located(wheres, names) + (f" (state: {state})" if state else "")
            yield f"    {label} {short(observed).rstrip('.')}{detail}. At {where}"


def _tally(counts):
    return ", ".join(f"{count} {status}" for status, count in counts.items())


def _failure(row, names):
    yield f"  {row['id']} [{row['level'].upper()}]: {row['title']}"
    yield from seen(row["findings"], names)
    for record in row["records"]:
        if record["result"] == "fail":
            note = " (recorded on an earlier version)" if record["earlier_version"] else ""
            yield f"    Recorded by {_said(record, note)}"


def _said(record, note=""):
    return (f"{short(record['checked_by']) or 'someone unnamed'} in {record['file']}{note}, "
            f"at {short(record['where']) or 'an unnamed place'}: {short(record['observed'], 1000) or 'no detail given'}")


def lines(report):
    must, measured = report["counts"]["must"], report["measured"]
    yield f"Verdict: {report['verdict']}"
    yield f"Required rules: {_tally(must)}, of {sum(must.values())}."
    yield f"Files covered: {listed(report['files'])}"
    if report["not_covered"]:
        yield f"Not covered by any evidence: {listed(report['not_covered'])}"
    yield from lost(report["missing"], "root" in report["version"])
    for source in report["sources"]:
        yield (f"Evidence: {source['name']}, made by {short(source['made_by']) or '(blank)'}, "
               f"checked by {short(source['checked_by']) or '(blank)'}")
    if not report["sources"]:
        yield "Evidence: none"
    yield f"Measured by `check`: {_tally(measured)}" + (". For the reasons and remedies, run:" if any(measured.values()) else "")
    if any(measured.values()):
        yield report["check"]
    yield f"Scope: {report['scope']}"
    if report["caveats"]:
        yield f"Visitors may see something else. The page has: {', '.join(report['caveats'])}."
    for look in report["looks"]:
        yield f"Look: {look['name']}, claim {look['status']} ({look['claim']})"
    yield f"Switched on by the brief: {switched(report['implied'])}"
    # A look that isn't claimed leaves nothing out.
    if off := [f"{row['scope']} ({row['rules']} rule{'s' * (row['rules'] != 1)})" for row in report["outside"] if not row["scope"].startswith("Look: ")]:
        yield "Switched off by the brief: " + "; ".join(off)

    for title, failed in (("Failed", sorted([row for row in report["rules"] if row["status"] == "failed"],
                                            key=lambda row: (0 if row["level"] == "must" else 1,
                                                             TIER_ORDER.get(row.get("tier"), len(TIER_ORDER))))),
                          ("Failed, but outside this brief. A required one blocks `verified`.", report["outside_failures"])):
        if failed:
            yield ""
            yield title
        for row in failed:
            yield from _failure(row, report["names"])

    if report["fixed"]:
        yield ""
        yield "Fixed since"
        for record in report["fixed"]:
            yield f"  {record['rule']}: found by {_said(record)}"

    blank = [record for record in report["not_counted"] if not record["result"]]
    if blank:
        yield ""
        yield "Noted without a result"
        for record in blank:
            yield f"  {record['rule']}: {_said(record)}"

    current_grouped = defaultdict(list)
    earlier_grouped = defaultdict(list)
    for record in report["not_counted"]:
        if record["result"]:
            target = earlier_grouped if record.get("earlier_version") else current_grouped
            target[record["file"], "; ".join(record["reasons"])].append(f"{record['rule']} ({record['result']})")
    if current_grouped or earlier_grouped or report["overruled"] or any(row["reasons"] for row in report["questions"]):
        yield ""
        yield "Not counted"
        for (name, reasons), records in current_grouped.items():
            yield f"  {name}: {reasons}. {listed(records, 50)}"
        for (name, reasons), records in earlier_grouped.items():
            count = len(records)
            yield f"  {name} (earlier version): {reasons}. {count} record{'s' if count != 1 else ''} superseded."
        for row in report["questions"]:
            for reason in row["reasons"]:
                yield f"  absent {row['name']}: {reason}"
        yield from (f"  {text}" for text in report["overruled"])

    if absent := [row for row in report["questions"] if row["absent"]]:
        yield ""
        yield "Recorded as absent"
        for row in absent:
            yield f"  {row['name']}: {short(row['absent'], 1000)}"

    if undecided := [row for row in report["questions"] if row["absent"] is None]:
        blocking = [row for row in undecided if row["must"] > 0]
        advisory = [row for row in undecided if row["must"] == 0]
        if blocking:
            yield ""
            yield "Open questions. Add each yes to the brief, or record why it is absent."
            for row in blocking:
                yield f"  {row['name']}: {row['question']}"
        if advisory:
            yield ""
            yield "Advisory open questions (should-only; do not block verified)."
            for row in advisory:
                yield f"  {row['name']}: {row['question']}"

    if unverified := [row for row in report["rules"] if row["status"] == "unverified" and row["level"] == "must"]:
        yield ""
        yield "Unverified, by kind of harm, not by risk on this page"
        for row in unverified:
            yield f"  {row['id']}: {row['title']}" + (f" ({row['note']})" if row["note"] else "")
            yield from seen(row["findings"], report["names"])

    yield ""
    yield f"Recommended rules, which don't change the verdict: {_tally(report['counts']['should'])}."
    for row in report["rules"]:
        if row["level"] == "should" and row["status"] == "unverified" and row["findings"]:
            yield f"  {row['id']}: {row['title']}"
            yield from seen(row["findings"], report["names"])
