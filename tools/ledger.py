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
from textwrap import wrap
from unicodedata import category, normalize
from urllib.parse import unquote, urljoin, urlsplit

from measure import UniqueLoader, load_yaml
from pagecheck import HTML_LIMIT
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
_MISSING, _REMOTE, _OUTSIDE = "missing", "remote", "outside the page's folder"
_LINKED, _LARGE = "a link, so not followed", "too large"
# In running text, only something shaped like a path out of the folder is worth reporting.
_ESCAPE = re.compile(r"(?:file:/+|[a-z]:/|/+|(?:\.\./)+)(?:[\w@%+~.-]+/+)*[\w@%+~-][\w@%+~.-]*\.\w{2,5}", re.I)
# Drop only a plain address: a browser may read a longer "value" as code.
_ELSEWHERE = re.compile(r"""(<(?:a|area|form)\b[^<>]*?\s(?:href|action)\s*=\s*["']?)[^\s"'`<>()]*""", re.I)
# What can make a visitor's page differ from the static one that Chrome measured.
_CAVEATS = {"scripts": r"<script\b|[\s\"'/]on[a-z]+\s*=|" + r"\s*".join("javascript:"), "noscript": r"<noscript\b", "<base>": r"<base\b",
            "a redirect": r"http-equiv\s*=\s*[\"']?\s*refresh", "a shadow root": r"\bshadowrootmode\b"}
# The same, inside one tag or statement: what starts it, what ends it and what to look for.
_CAVEATS_WITHIN = (("data: styles", r"<link\b", ">", r"\bdata:"), ("data: styles", "@import", ";", r"\bdata:"),
                   ("styles switched by media", r"<(?:link|style)\b", ">", r"\bmedia\s*="))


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
        self.feed(text)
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


def _resolve(base, link, root):
    """Return the link's steps below the page's folder, or else why it isn't covered.

    The page chooses this text. A share name alone makes Windows sign in to that server,
    so decide from the text, before any call that reaches the disk.
    """
    link = re.sub(r"[\t\r\n]", "", link).strip().replace("\\", "/")
    if not link or link.startswith("#"):
        return None, link, None
    try:
        url = urljoin(base, link)
        parts = urlsplit(url)
        path = unquote(parts.path, errors="strict")
    except ValueError:
        return None, link, _OUTSIDE
    if parts.scheme in ("data", "about", "blob", "javascript"):
        return None, link, None
    if parts.scheme != "file" and len(parts.scheme) != 1:
        return None, url, _REMOTE
    if parts.scheme != "file" or parts.netloc or not path.startswith(root):
        return None, link, _OUTSIDE
    return path[len(root):].split("/"), path[len(root):], None


class _Folder:
    """Find files by listing the page's folder. A name from the page is only compared, never opened."""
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


def _bases(document, page, text):
    """Where a name in this page may lead. A <base> can be inert or hidden from the parser, so try them all."""
    named = (re.search(r"\bhref\s*=\s*[\"']?([^\"'\s>]+)", piece.partition(">")[0], re.I)
             for piece in re.split(r"<base\b", text, flags=re.I)[1:])
    bases = tuple(dict.fromkeys((document, page, *(urljoin(page, match[1]) for match in named if match))))
    if len(bases) > 10:
        raise ValueError("The page has too many different <base> addresses to follow.")
    return bases


def files(page, ours=()):
    """Hash a page and the files it loads from its own folder. Say what that leaves out and return the bytes.

    `ours` are the audit's own files. A page that only mentions them doesn't depend on them.
    """
    ours = {os.path.normcase(os.path.abspath(name)) for name in ours}
    root = unquote(urlsplit(page.parent.as_uri()).path).rstrip("/") + "/"
    folder, left = _Folder(page.parent), _TOTAL_LIMIT
    found, contents, seen, omitted, queue = {}, {}, set(), set(), [(page, page.as_uri())]
    caveats = []

    def follow(bases, link, document, declared):
        """Queue the file from any base that has it. Otherwise say why it is left out."""
        left_out = []
        for base in bases:
            steps, shown, reason = _resolve(base, link, root)
            if steps:
                path, reason = folder.find(steps)
                if path and not declared and os.path.normcase(path) in ours:
                    omitted.add(f"{shown} (one of this audit's own files)")
                    left_out = None
                elif path:
                    queue.append((path, document))
                    left_out = None
            if left_out is not None and reason:
                left_out.append((shown, reason))
        for shown, reason in left_out or ():
            if declared and reason == _MISSING:
                found[shown] = None
            if declared or reason == _LINKED or reason == _OUTSIDE and _ESCAPE.fullmatch(shown):
                omitted.add(f"{shown} ({reason})")

    while queue:
        path, document = queue.pop()
        if (path, document) in seen:
            continue
        seen.add((path, document))
        name, suffix = path.relative_to(page.parent).as_posix(), path.suffix.lower()
        if name not in contents:
            data = contents[name] = _read(path, HTML_LIMIT if path == page else min(_FILE_LIMIT, left))
            if data is None:
                if path == page:
                    raise ValueError(f"The page is larger than {HTML_LIMIT // 1024 ** 2} MiB.")
                omitted.add(f"{name} ({_LARGE})")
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
            links, document = parsed.links, urljoin(path.as_uri(), parsed.base.strip())
            # Browsers and this parser can disagree about comments and raw text, so search the source as well.
            whole = text + "\n" + unescape(text)
            bases = _bases(document, path.as_uri(), whole)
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
    own = found.pop(page.name)
    linked = sorted(found.items())
    return dict(hash=digest([own, linked]), files=[page.name, *(name for name, value in linked if value)],
                not_covered=sorted(omitted), caveats=list(dict.fromkeys(caveats)),
                contents={name: data for name, data in contents.items() if data is not None})


def copy(contents, folder):
    """Write the hashed bytes to an empty folder, so that Chrome measures those and not a later version."""
    for name, data in contents.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


def version(page_hash, brief, book):
    """Answers and claims add rules without voiding the rest, so `features`, `style` and `look` stay out."""
    context = {key: value for key, value in brief["context"].items() if key not in ("features", "style", "look")}
    return dict(page=page_hash, brief=digest(context),
                rules=digest(sorted([row["id"], row["level"], row["requirement"], row["test"]] for row in book)))


# ------------------------------------------------------------- evidence files
_INVISIBLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
_NOBODY = ("anonymous", "na", "none", "tbd", "unknown")


def _words(text):
    text = "".join(c for c in _INVISIBLE.sub("", normalize("NFKC", text)).casefold() if category(c) != "Cf")
    return re.findall(r"[^\W_]+", text)


def _people(value):
    """Split a name into comparable identities. Spacing, case and punctuation don't make a new person."""
    def person(text):
        text = _INVISIBLE.sub("", identity(text, "person")) if text.strip() else ""
        name = "".join(c for c in text if category(c)[0] in "LMN")
        return "" if name in _NOBODY else name

    # A role in brackets isn't another person, unless there is nothing else.
    outside = re.sub(r"\([^()]*\)|\[[^][]*\]", " ", value)
    parts = re.split(r"[][,;&/|+()\n]|\b(?:and|or|with|plus)\b", outside if person(outside) else value, flags=re.I)
    return {name for part in parts if (name := person(part))} if person(value) else set()


def _mapping(value, label, allowed):
    value = {} if value is None else value
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected a mapping")
    for key in value:
        if key not in allowed:
            raise ValueError(f"{label}: unknown field {key!r}")
    return value


class _Records(UniqueLoader):
    """In plain text YAML drops everything from a # that follows a space. In a record that is lost evidence."""
    _DROPPED = re.compile(r"[ \t]+#|[ \t]*\n([ \t]+)#")

    def construct_mapping(self, node, deep=False):
        for key, value in node.value:
            if key.value not in ("where", "observed", "method") or getattr(value, "style", "") is not None:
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
    label = Path(path).name
    document = _mapping(document, label, ("version", "made_by", "checked_by", "absent", "records"))
    stamp = _mapping(document.get("version"), f"{label}: version", tuple(_CHANGED))
    absent = _mapping(document.get("absent"), f"{label}: absent", features)
    rows, seen = document.get("records"), set()
    if rows is not None and not isinstance(rows, list):
        raise ValueError(f"{label}: records: expected a list")
    entry = dict(name=label, version={key: _text(stamp.get(key), f"{label}: version.{key}") for key in _CHANGED},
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


def _doubts(source, current, makers):
    """Reasons that nothing in this file can count in the design's favour."""
    stamp = source["version"]
    yield from (f"the file has no version.{key}" if not stamp[key] else text
                for key, text in _CHANGED.items() if stamp[key] != current[key])
    checkers = _people(source["checked_by"])
    if not _people(source["made_by"]):
        yield "`made_by` is blank"
    if not checkers:
        yield "`checked_by` is blank"
    if checkers & makers:
        yield f"{short(source['checked_by'])!r} is also named as the maker"


def audit(active, questions, looks, book, wording, current, measured, sources, methods):
    """Give every active rule one status. `active`, `questions` and `looks` come from the brief, `book` holds every rule,
    `wording` is all the rulebook's prose, `measured` is the page checker's report, `sources` come from read()
    and `methods` maps rules to check IDs."""
    makers = set().union(*(_people(source["made_by"]) for source in sources))
    judged = [(source, list(_doubts(source, current, makers))) for source in sources]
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
            if record["result"] in ("pass", "not-applicable"):
                rule = rules[record["rule"]]
                claim(rule["id"], record["observed"], f"{rule['title']} {rule['requirement']} {rule['test']}", not doubts)

    def repeated(subject, text):
        added = claims[subject, text]
        if not added:
            return "it adds nothing to the rulebook's own words and numbers; say what you saw on this page"
        return ("beyond the rulebook's own words and numbers it says the same as another one; "
                "add what you saw for this one, such as the element or its text") if said[added] - {subject} else ""

    found, recorded = defaultdict(list), defaultdict(list)
    for finding in measured["findings"]:
        found[finding["rule"]].append(finding)
    for source, doubts in judged:
        # Changing only the brief doesn't fix a page, so it doesn't make a failure an old one.
        # Nor does leaving the version out.
        stamp = {key: source["version"][key] for key in ("page", "rules")}
        earlier = all(stamp.values()) and any(value != current[key] for key, value in stamp.items())
        for record in source["records"]:
            rid, result = record["rule"], record["result"]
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
            clashes = [f"{rid} has a finding or a record, so the page seems to have it" for rid in question["rules"] if rid in others
                       and (found[rid] or others[rid]["status"] == "failed"
                            or any(row["result"] == "pass" and not row["earlier_version"] for row in recorded[rid]))]
            against = [*doubts, *filter(None, [again]), *clashes]
            reasons += (f"{source['name']}: {doubt}" for doubt in against)
            if not against:
                accepted.append(text)
        answers.append(question | dict(absent=accepted[0] if accepted else None, reasons=[] if accepted else reasons))

    status = {row["id"]: row["status"] for row in rows}
    outside = [row for row in others.values() if row["status"] == "failed"]
    blocked = any(row["absent"] is None for row in answers) or any(row["level"] == "must" for row in outside)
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


# What `check` has to sample before silence about a rule says anything. `looks` counts it for the rules of claimed looks.
_SAMPLES = {"color-contrast": "text_runs", "type-user-scaling": "text_runs", "type-language": "text_runs",
            "state-orientation": "text_runs", "state-target-size": "targets", "state-label-in-name": "targets",
            "state-focus-order": "targets"}


def tally(measured):
    """Count the elements that failed, need review or weren't measured, as the Audit page does. A fault of the whole page counts once."""
    found, missed = {"FAIL": set(), "REVIEW": set()}, Counter()
    for row in measured["findings"]:
        places = [where.partition(" [childNodes[")[0] for where in row.get("places") or [row["where"]]]
        if reason := row.get("reason"):
            missed[reason] += row.get("count", len(places)) if reason == "styles" else len(places)
        # Nobody has tried the keyboard yet, so there is nothing to review.
        elif row["status"] in found and row["rule"] != "state-focus-visible":
            colours = row.get("foreground"), *row.get("background", ())
            found[row["status"]] |= {(row["rule"], row["observed"], colours, place) for place in (["page"] if "overflow_px" in row else places)}
    counts = measured["counts"]
    return {"failed": len(found["FAIL"]), "to review": len(found["REVIEW"]),
            "not measured": counts.get("text_unmeasured", 0) + counts.get("targets_unmeasured", 0) + missed["field"]
            + (missed["styles"] or missed["target"])}


def _measured(rid, findings, counts):
    tally = Counter(row["status"] for row in findings)
    detail = ", ".join(f"{tally[key]} {text}" for key, text in (("REVIEW", "to review"), ("UNKNOWN", "not measured"))
                       if tally[key])
    if counts.get(_SAMPLES.get(rid)) or counts.get("looks", {}).get(rid):
        return f"partly measured: {detail}" if detail else "partly measured, no fault found"
    return detail if tally["REVIEW"] else "not measured"


# --------------------------------------------------------------------- output
def template(current, active, questions, looks, methods):
    """Write a blank evidence file. Everything that would count is left for the checker to fill in."""
    def comment(text, indent=""):
        return wrap(" ".join(text.split()), 100, initial_indent=indent + "# ", subsequent_indent=indent + "#   ",
                    break_long_words=False, break_on_hyphens=False)

    lines = ["# Evidence for one version of one page. A blank result means not checked yet.",
             "# Record what you saw, where and how, so someone else can repeat it.",
             "# Records are ordered by kind of harm. Start with what could do most harm on this page.",
             "# To check another recommended rule, copy a record and change its ID.",
             "version:", *(f'  {key}: "{value}"' for key, value in current.items()),
             "made_by:      # whoever made or last changed the design; separate several names with commas",
             "checked_by:   # someone else",
             "absent:       # uncomment only what the design really doesn't have, and say how you know, each in its own words"]
    for row in questions:
        lines += comment(f"{row['name']}: {row['question']}", "  ")
    lines += ["records:       # result: pass, fail or not-applicable; where: a CSS selector or page"]
    rules = {row["id"]: row for row in active}
    # A look's tests are asked for at any level: most claims rest on a `should`.
    claimed = [(look, [look["claim"], *look["rules"]]) for look in looks]
    grouped = {rid for _, refs in claimed for rid in refs}
    groups = [([], [rid for rid, row in rules.items() if row["level"] == "must" and rid not in grouped]),
              *(([f"Look: {look['name']}. {look['means']}", "The first record tests the claim."], refs) for look, refs in claimed)]
    for heading, refs in groups:
        lines += ["", *(line for text in heading for line in comment(text, "  "))] if heading else []
        for row in map(rules.get, refs):
            lines += ["", *comment(row["title"], "  "), *comment(row["test"], "  "), f"  - rule: {row['id']}",
                      "    result:", '    where: ""', '    observed: ""', '    method: ""']
            if methods[row["id"]] == "user-test":
                lines.append("    people:   # a pass needs people: how many took part")
    return "\n".join(lines) + "\n"


def short(text, limit=300):
    """Pages and evidence files choose this text. Don't let one value bury the report."""
    return text if len(text) <= limit else text[:limit] + "…"


def listed(names, limit=10):
    return ", ".join(short(name, 120) for name in names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def places(wheres, names, limit):
    """Name elements by what their author would look for, and count those that share a name. Return the rest as a number."""
    counted = Counter(names.get(where, where.partition(" [childNodes[")[0]) for where in wheres)
    first = list(counted.items())[:limit]
    return [name + (f" × {count}" if count > 1 else "") for name, count in first], len(wheres) - sum(count for _, count in first)


def _tally(counts):
    return ", ".join(f"{count} {status}" for status, count in counts.items())


def _failure(row, names):
    yield f"  {row['id']} [{row['level'].upper()}]: {row['title']}"
    alike = defaultdict(list)
    for finding in row["findings"]:
        if finding["status"] == "FAIL":
            alike[finding["observed"], finding["expected"]] += finding.get("places") or [finding["where"]]
    for (observed, expected), wheres in alike.items():
        shown, more = places(wheres, names, 3)
        yield f"    Measured {short(observed)}; expected {expected}. At {', '.join(shown)}" + (f" and {more} more" if more else "")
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
    for source in report["sources"]:
        yield (f"Evidence: {source['name']}, made by {short(source['made_by']) or '(blank)'}, "
               f"checked by {short(source['checked_by']) or '(blank)'}")
    if not report["sources"]:
        yield "Evidence: none"
    yield f"Measured by `check`: {_tally(measured)}"
    yield f"Scope: {report['scope']}"
    if report["caveats"]:
        yield f"Visitors may see something else. The page has: {', '.join(report['caveats'])}."
    for look in report["looks"]:
        yield f"Look: {look['name']}, claim {look['status']} ({look['claim']})"
    # A look that isn't claimed leaves nothing out.
    if off := [f"{row['scope']} ({row['rules']} rule{'s' * (row['rules'] != 1)})" for row in report["outside"] if not row["scope"].startswith("Look: ")]:
        yield "Switched off by the brief: " + "; ".join(off)

    for title, failed in (("Failed", [row for row in report["rules"] if row["status"] == "failed"]),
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

    grouped = defaultdict(list)
    for record in report["not_counted"]:
        if record["result"]:
            grouped[record["file"], "; ".join(record["reasons"])].append(f"{record['rule']} ({record['result']})")
    if grouped or report["overruled"] or any(row["reasons"] for row in report["questions"]):
        yield ""
        yield "Not counted"
        for (name, reasons), records in grouped.items():
            yield f"  {name}: {reasons}. {listed(records, 5)}"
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
        yield ""
        yield "Open questions. Add each yes to the brief, or record why it is absent."
        for row in undecided:
            yield f"  {row['name']}: {row['question']}"

    if unverified := [row for row in report["rules"] if row["status"] == "unverified" and row["level"] == "must"]:
        yield ""
        yield "Unverified, by kind of harm, not by risk on this page"
        for row in unverified:
            yield f"  {row['id']}: {row['title']}" + (f" ({row['note']})" if row["note"] else "")

    yield ""
    yield f"Recommended rules, which don't change the verdict: {_tally(report['counts']['should'])}."
    yield report["limit"]
