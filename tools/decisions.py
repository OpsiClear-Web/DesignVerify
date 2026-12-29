"""Select design decisions without dropping unconfirmed obligations."""
from collections import defaultdict
import re

import yaml

from primitives import load_yaml, nonblank, number


PRIORITIES = {
    "safety": "Safety and correctness",
    "access": "Accessibility and legibility",
    "task": "Task effectiveness",
    "clarity": "Comprehension and hierarchy",
    "consistency": "Consistency and efficiency",
    "expression": "Visual consistency and declared-look fidelity",
}
_RANK = {key: rank for rank, key in enumerate(PRIORITIES, 1)}
SYMPTOM_LIMIT = 70
TASKS = {
    "node-editor": ("connect", "trace", "find"),
    "form": ("submit",),
    "reader": ("read", "find"),
    "dashboard": ("compare", "find"),
}
_PRODUCT_SCOPES = {
    "node-editor": ("graph", "editing"),
    "form": ("forms", "editing"),
    "reader": ("reading",),
    "dashboard": ("data",),
}
POINTERS = ("mouse", "touch", "pen")
_INPUTS = (*POINTERS, "keyboard")
# What to ask when a brief leaves a feature or the style undecided.
QUESTIONS = {
    "agentic": "Can an automated agent execute external or state-changing tool calls on the user's behalf?",
    "ai-generated": "Was the page, layout or component code generated or heavily drafted by an AI model or generative UI?",
    "alerts": "Does it raise alarms, urgent notices, or show live values that can turn dangerous while nobody is looking?",
    "amounts": "Do people enter or read an amount where a slip of ten times does serious harm, such as a dose, a speed "
               "or a bank transfer?",
    "audio": "Does it play speech, audio feedback, earcons, alerts or haptics?",
    "authentication": "Do people sign in?",
    "automation": "Does it give advice, predictions or replies made by a machine?",
    "bulk": "Can one action change many items?",
    "data": "Does it show charts, tables or measured values?",
    "drag": "Is anything moved by dragging?",
    "editing": "Do people type, draw or change anything that they could lose? Filling in a form counts.",
    "filters": "Can people filter what they see?",
    "forms": "Do people fill in and submit fields?",
    "gestures": "Does anything need a pinch, a swipe, a drawn path or moving the device?",
    "graph": "Does it show items joined by links, as in a diagram?",
    "help": "Does it offer help or a way to contact someone?",
    "languages": "Is it offered in more than one language?",
    "maps": "Does it show geographic maps comparing areas, rates or spatial density?",
    "media": "Does it show photos, maps, medical images, icons or scannable codes whose proportions matter?",
    "motion": "Does anything animate, including scroll-linked motion or parallax?",
    "offline": "Must it cope when the connection drops?",
    "overlay": "Does it open menus, dialogs, tooltips or pop-ups of its own? A list or date picker that the browser draws doesn't count.",
    "permissions": "Does access differ between people, or can a link open a protected item?",
    "print": "Does the brief or page invite printing or exporting paginated PDFs, such as receipts, tickets or records?",
    "reading": "Do people read long passages?",
    "search": "Can people search?",
    "selling": "Does it show prices, take orders or carry adverts?",
    "sensitive": "Does it collect or show private details, such as health or payment data?",
    "sharing": "Can people export or share data?",
    "spatial": "Does it render stereoscopic 3D, VR, AR or head-tracked spatial interfaces?",
    "streaming": "Does output stream incrementally into the view, such as AI replies, live transcripts or tailing logs?",
    "style": "Is it a dense working tool? If so, set `style: utility`. Otherwise, set `style: editorial`.",
    "timed-media": "Does it show synchronized video or audio with captions or spoken dialogue?",
    "timeouts": "Can a task or session run out of time?",
    "updates": "Can live updates, reorders or remote side effects change values away from the control someone just used?",
    "voice": "Does the design include a voice-first, spoken-prompt, or conversational speech interface?",
}
_FEATURES = tuple(name for name in QUESTIONS if name != "style")
_STYLES = ("utility", "editorial")
_CONTEXT = {
    "platform": ("desktop", "mobile"),
    "product": TASKS,
    "density": ("high", "regular"),
    "audience": ("professional", "general", "beginner"),
    "theme": ("dark", "light"),
}
_OPTIONAL = ("style", "features", "look", "task", "goal", "row_limit_px")
_MEANS = {"node-editor": "items joined by lines", "form": "fields to fill in and send", "reader": "long text",
          "dashboard": "charts, tables or figures"}
_SCOPES = {
    "pointer": "Input: pointer",
    "professional": "Audience: professional",
    **{name: f"Feature: {name}" for name in _FEATURES},
    **{f"platform:{name}": f"Platform: {name}" for name in _CONTEXT["platform"]},
    **{f"style:{name}": f"Style: {name}" for name in _STYLES},
}


def scope_label(when):
    """Describe a validated decision selector, including an omitted selector."""
    if look := look_of(when):
        return f"Look: {look}"
    return "Universal" if when is None else _SCOPES[when]


def look_of(when):
    """Name the look a selector asks for, if any."""
    return when[5:] if isinstance(when, str) and when.startswith("look:") else ""


def _fields(label, record, allowed):
    if not isinstance(record, dict):
        raise ValueError(f"{label}: expected a mapping")
    if unknown := [key for key in record if key not in allowed]:
        raise ValueError(f"{label}: unknown field {', '.join(map(repr, unknown))}")


def _choice(label, value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{label}: expected one of {', '.join(choices) or '(none)'}, got {value!r}")


def _several(label, values, allowed):
    if not isinstance(values, list):
        raise ValueError(f"{label}: expected a list, such as [{', '.join(allowed[:2])}]")
    for index, value in enumerate(values):
        _choice(label, value, allowed)
        if value in values[:index]:
            raise ValueError(f"{label}: duplicate {value!r}")


def _records(path, kind):
    try:
        records = load_yaml(path)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not isinstance(records, list) or not records:
        raise ValueError(f"expected a nonempty list of {kind}")
    return records


def _looks(path):
    """Index the authored looks, checking only what selection needs."""
    looks = {}
    for index, look in enumerate(_records(path, "looks"), 1):
        _fields(f"look #{index}", look, ("id", "name", "means", "evidence", "claim", "watch", "beware", "set_by"))
        name = look.get("id")
        # The strict build writes these names into Lean, so keep them plain.
        if not isinstance(name, str) or not re.fullmatch(r"[a-z]+", name):
            raise ValueError(f"look #{index}: expected an id in lowercase letters")
        if name in looks:
            raise ValueError(f"duplicate look id: {name}")
        if (switch := look.get("set_by")) is not None:
            field, _, value = switch.partition(":") if isinstance(switch, str) else ("", "", "")
            if value not in _CONTEXT.get(field, ()):
                raise ValueError(f"{name}.set_by: expected a required brief value such as theme:dark, got {switch!r}")
        looks[name] = look
    return looks


def load_looks(path, decisions, evidence):
    """Validate each look's record and add its other rules, which only the decisions list."""
    owned = defaultdict(list)
    for decision in decisions:
        owned[look_of(decision.get("when"))] += decision["rules"]
    looks = _looks(path)
    for name, look in looks.items():
        for key in ("name", "means", "claim", "beware"):
            if not nonblank(look.get(key)):
                raise ValueError(f"{name}.{key}: expected nonempty text")
        _choice(f"{name}.claim", look["claim"], owned[name])
        for key, known in (("evidence", evidence), ("watch", owned[""])):
            refs = look.get(key)
            if not isinstance(refs, list) or not refs:
                raise ValueError(f"{name}.{key}: expected a nonempty list of IDs")
            for ref in refs:
                if not isinstance(ref, str) or ref not in known:
                    raise ValueError(f"{name}.{key}: unknown {'source' if key == 'evidence' else 'general rule'} {ref!r}")
            if len(set(refs)) != len(refs):
                raise ValueError(f"{name}.{key}: duplicate ID")
        look.update(set_by=look.get("set_by"), rules=[rid for rid in owned[name] if rid != look["claim"]])
    return list(looks.values())


def load_decisions(path, rules):
    """Validate the authored partition against the indexed rule catalog, and tie each look to what sets it."""
    decisions = _records(path, "decisions")
    looks_path = path.with_name("looks.yaml")
    looks = _looks(looks_path) if looks_path.exists() else {}
    scopes = (*_SCOPES, *(f"look:{name}" for name in looks))
    adopted = {rid for rid, rule in rules.items() if rule.get("status", "adopted") == "adopted"}
    ids, symptoms, assigned = set(), {}, {}
    for index, decision in enumerate(decisions, 1):
        _fields(f"decision #{index}", decision, ("id", "priority", "intent", "symptom", "remedy", "rules", "when"))
        name = decision.get("id")
        if not nonblank(name) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name):
            raise ValueError(f"decision #{index}: expected a lowercase kebab-case id")
        if name in ids:
            raise ValueError(f"duplicate decision id: {name}")
        ids.add(name)
        _choice(f"{name}.priority", decision.get("priority"), PRIORITIES)
        if "when" in decision:
            _choice(f"{name}.when", decision["when"], scopes)
        for key in ("intent", "symptom", "remedy"):
            if not nonblank(decision.get(key)):
                raise ValueError(f"{name}.{key}: expected nonempty text")
        symptom = decision["symptom"]
        if len(symptom) > SYMPTOM_LIMIT or not symptom.endswith("."):
            raise ValueError(f"{name}.symptom: expected a sentence of at most {SYMPTOM_LIMIT} characters "
                             "ending in a full stop")
        if symptom in symptoms:
            raise ValueError(f"duplicate symptom in decisions {symptoms[symptom]} and {name}")
        symptoms[symptom] = name
        refs = decision.get("rules")
        if not isinstance(refs, list) or not refs:
            raise ValueError(f"{name}.rules: expected a nonempty list of adopted rule IDs")
        for rid in refs:
            if not nonblank(rid) or rid not in adopted:
                raise ValueError(f"{name}.rules: unknown or unadopted rule {rid!r}")
            if rid in assigned:
                raise ValueError(f"duplicate rule {rid} in decisions {assigned[rid]} and {name}")
            if decision["remedy"].strip() == rules[rid].get("rule"):
                raise ValueError(f"{name}.remedy: give a tactic rather than repeating {rid}")
            assigned[rid] = name
    missing = adopted.difference(assigned)
    if missing:
        raise ValueError("adopted rules missing a decision: " + ", ".join(sorted(missing)))
    for decision in decisions:
        if switch := looks.get(look_of(decision.get("when")), {}).get("set_by"):
            decision["set_by"] = switch
    return decisions


def implied(context):
    """The features that are on without being listed, each with the line of the brief that switched it on."""
    lines = dict.fromkeys(_PRODUCT_SCOPES[context["product"]], f"product: {context['product']}")
    return lines | ({"search": "task: find"} if context["task"] == "find" else {})


def _either(choices):
    *others, last = choices
    return f"{', '.join(others)} or {last}" if others else last


def _asked(decisions):
    """The features that some rule depends on, in the order of their questions."""
    used = {d.get("when") for d in decisions}
    return [name for name in _FEATURES if name in used]


def blank_brief(decisions, looks, measured=(), rules=None):
    """Write a brief for someone who has read nothing else: each field blank, with its choices or its question beside it.
    `measured` names the looks that the page has. If the brief doesn't claim them, the audit will ask why.
    When `rules` is supplied, feature questions show `(+N must, M should)`; otherwise `(+N rules)`."""
    def options(rows):
        width = max(map(len, rows))
        return "\n".join(f"    #- {name.ljust(width)}  # {text}" if text else f"    #- {name}" for name, text in rows.items())

    def also(field):
        set_by = {look["set_by"]: look["id"] for look in looks if look["set_by"]}
        return "".join(f". {value} also claims the {name} look" for switch, name in set_by.items()
                       for key, value in [switch.split(":")] if key == field)

    def feature_note(name):
        rids = [rid for d in decisions if d.get("when") == name for rid in d["rules"]]
        if rules is not None:
            must = sum(rules[rid].get("level") == "must" for rid in rids if rid in rules)
            should = sum(rules[rid].get("level") == "should" for rid in rids if rid in rules)
            return f"{QUESTIONS[name]} (+{must} must, {should} should)"
        count = len(rids)
        return f"{QUESTIONS[name]} (+{count} rule{'s' if count != 1 else ''})"

    products = "\n".join(f"                 #   {name}: {means}. Switches on {' and '.join(_PRODUCT_SCOPES[name])}"
                         for name, means in _MEANS.items())
    tasks = "; ".join(f"{product}: {_either(names)}" for product, names in TASKS.items())
    claims = {look["id"]: look["means"] + (f" This page measures as {look['id']}" if look["id"] in measured else "")
              for look in looks if not look["set_by"]}
    return f"""\
# What this design is and who it is for. That decides which rules apply to it.
# After each colon, type one of the choices. In a list, delete the # in front of each one that applies.
context:
  platform:      # {_either(_CONTEXT["platform"])}: the one most people use
  product:       # the nearest of these. Each one switches some features on by itself:
{products}
  density:       # {_either(_CONTEXT["density"])}: high shows a lot of information in one view{also("density")}
  audience:      # {_either(_CONTEXT["audience"])}
  theme:         # {_either(_CONTEXT["theme"])}{also("theme")}
  input:         # everything that people use
{options(dict.fromkeys(_INPUTS))}
  features:      # every yes that isn't switched on already. The evidence file asks about the rest
{options({name: feature_note(name) for name in _asked(decisions)})}

  # The rest can stay blank.
  style:         # utility for a dense working tool, otherwise editorial (optional; adds 0 must rules)
  look:          # only what the design claims to be, because each claim is tested
{options(claims)}
  task:          # {tasks}. Blank means the first. find also switches on search
  goal:          # what people come here to do, in your own words. It changes no rule
  row_limit_px:  # the most height, in CSS px, for a row that can't grow
"""


def near(exc):
    """Say where YAML stopped and why, without the snippet and the pointer that it draws."""
    mark = getattr(exc, "problem_mark", None)
    return f"isn't valid YAML{f' near line {mark.line + 1}' if mark else ''}: {getattr(exc, 'problem', exc)}"


def load_brief(path):
    """Read a brief. A field that is left blank counts as left out."""
    try:
        document = load_yaml(path)
    except FileNotFoundError:
        raise ValueError("There is no such brief. To get a blank one, audit the page without --for.") from None
    except (OSError, UnicodeDecodeError):
        raise ValueError("Could not read the brief. Save it as a local UTF-8 file, or delete it and audit the page without "
                         "--for to get a blank one.") from None
    except yaml.YAMLError as exc:
        raise ValueError(f"The brief {near(exc)}. Put a space after each colon, close each bracket and keep the fields in "
                         "line with each other.") from None
    if document is None:
        raise ValueError("The brief is empty. Delete it, then audit the page without --for to get a blank one.")
    context = document.get("context") if isinstance(document, dict) else None
    if not isinstance(context, dict):
        return document
    return document | dict(context={key: value for key, value in context.items() if value is not None})


def context_from(document, decisions):
    """Validate explicit inputs, keeping declared features distinct from implications. One error names every fault."""
    if not isinstance(document, dict) or "context" not in document:
        raise ValueError("The brief needs `context:` at the top, with every field indented below it.")
    if extra := [key for key in document if key != "context"]:
        raise ValueError(f"Only `context:` belongs at the top level of the brief. Indent {' and '.join(map(repr, extra))} below it.")
    context, faults = document["context"] or {}, []
    if not isinstance(context, dict):
        raise ValueError("The brief needs fields such as `platform: desktop` below `context:`.")

    def check(test, *args, **options):
        try:
            test(*args, **options)
        except ValueError as exc:
            faults.append(str(exc))

    needed = {key: _either(choices) for key, choices in _CONTEXT.items()} | {"input": f"one or more of {', '.join(_INPUTS)}"}
    blank = [key for key in needed if context.get(key) in (None, "", [])]
    if blank:
        faults.append(f"The brief still needs {', '.join(f'{key} ({needed[key]})' for key in blank)}")
    check(_fields, "context", context, (*needed, *_OPTIONAL))
    for key, choices in _CONTEXT.items():
        if key not in blank:
            check(_choice, f"context.{key}", context[key], choices)
    if "style" in context:
        check(_choice, "context.style", context["style"], _STYLES)
    product = context.get("product")
    tasks = TASKS.get(product, ()) if isinstance(product, str) else ()
    task = context.get("task", next(iter(tasks), None))
    if tasks:
        check(_choice, f"context.task for {product}", task, tasks)
    if "goal" in context and not nonblank(context["goal"]):
        faults.append("context.goal: expected nonempty text")
    if "row_limit_px" in context:
        check(number, context["row_limit_px"], "context.row_limit_px", positive=True)

    features, looks = context.get("features", []), context.get("look", [])
    if "input" not in blank:
        check(_several, "context.input", context["input"], _INPUTS)
    check(_several, "context.features", features, _asked(decisions))
    switches = {look: d.get("set_by") for d in decisions if (look := look_of(d.get("when")))}
    if set_by := [name for name, switch in switches.items() if switch and isinstance(looks, list) and name in looks]:
        faults += (f"context.look: {name} follows from {switches[name].replace(':', ': ')}; don’t list it" for name in set_by)
    else:
        check(_several, "context.look", looks, [name for name, switch in switches.items() if not switch])
    if faults:
        raise ValueError(". ".join(faults) + ".")
    given = [name for name, switch in switches.items() if switch and context[switch.split(":")[0]] == switch.split(":")[1]]
    return dict(context, task=task, features=features, look=[*looks, *given])


def _scope(when, context):
    if when is None:
        return "active", "Shared across platforms and styles; check each rule’s own conditions."
    if look := look_of(when):
        # A look is a claim. Without the claim there is nothing to test, so it's never an open question.
        if look in context["look"]:
            return "active", f"The design claims the {look} look."
        return "outside", f"The design doesn’t claim the {look} look."
    if ":" in when:
        field, expected = when.split(":")
        if field not in context:
            return "conditional", f"Style is unconfirmed; set context.style to {' or '.join(_STYLES)}."
        actual = context[field]
        if actual == expected:
            return "active", f"The declared {field} is {actual}."
        return "outside", f"{field.capitalize()} is {actual}, not {expected}."
    if line := implied(context).get(when):
        return "active", f"The brief says {line}, which switches on {when}."
    if when == "professional":
        if context["audience"] == "professional":
            return "active", "The declared audience is professional."
        return "outside", f"Audience is {context['audience']}, not professional."
    if when == "pointer":
        matched = [mode for mode in context["input"] if mode in POINTERS]
        if matched:
            return "active", "Declared pointer input: " + ", ".join(matched) + "."
        return "outside", "Only keyboard input is declared."
    if when in context["features"]:
        return "active", f"Feature {when} is declared."
    return "conditional", f"Feature {when} is unconfirmed; check whether it applies."


def look_groups(look):
    """The rules of one look's audit, in the order to check them."""
    groups = (("Test the claim", [look["claim"]] if look["claim"] else []), ("Only for this look", look["rules"]),
              ("What often fails", look["watch"]))
    return [(label, rids) for label, rids in groups if rids]


def look_switch(look):
    """The line in a brief that claims this look."""
    return look["set_by"].replace(":", ": ") if look["set_by"] else f"look: [{look['id']}]"


def owners(decisions):
    """Index validated decisions by adopted rule, retaining any selection reasons."""
    return {rid: decision for decision in decisions for rid in decision["rules"]}


def select(context, decisions):
    """Keep all families in local priority order, preserving authored ties."""
    result = []
    for decision in sorted(decisions, key=lambda d: _RANK[d["priority"]]):
        status, reason = _scope(decision.get("set_by") or decision.get("when"), context)
        result.append(dict(decision, status=status, reason=reason))
    return result
