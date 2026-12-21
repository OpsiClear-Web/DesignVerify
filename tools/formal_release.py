"""Closed Lean checks of classified release evidence and validated graph queries."""

_LEVEL = {"must": ".must", "should": ".should"}
_STATUS = {None: "MISSING", ".invalid": "INVALID", ".passed": "PASS", ".failed": "FAIL"}


def _example(term, result=True):
    return f"example : {term} = {str(result).lower()} := by decide +kernel"


def coverage(scopes, rules, checked, findings, *, blocked):
    """Number all adopted rules before exclusions. Never fill gaps in the checked rows."""
    ids = {rid: i for i, rid in enumerate(sorted(rules), 1)}
    observations = {scope: {} for scope in scopes}
    for (scope, rid), (row, passed, verdict) in checked.items():
        if verdict is None:
            evidence = ".invalid"
        elif not passed or row.get("result") == "FAIL":  # Verified browser captures have no reviewer vote.
            evidence = ".failed"
        else:
            evidence = ".passed"
        observations[scope][rid] = evidence

    for scope, spec in scopes.items():
        expected, accepted = [], True
        actual = observations[scope]
        for rid, key in ids.items():
            status = findings[scope, rid]["status"]
            if rid in spec["exclude"]:
                if status != "EXCLUDED" or rid in actual:
                    raise ValueError(f"{scope}/{rid}: exclusion conflicts with findings or observations")
                continue
            excepted = rid in spec["exceptions"]
            level = _LEVEL[rules[rid]["level"]]
            expected.append(f"({key}, {level}, {str(excepted).lower()})")
            evidence = actual.get(rid)
            result = "EXCEPTION" if excepted and evidence == ".failed" else _STATUS[evidence]
            if status != result:
                raise ValueError(f"{scope}/{rid}: finding {status} conflicts with checked evidence ({result})")
            accepted &= status in ("PASS", "EXCEPTION")

        # Blocked runs retain their diagnostics and can prove a negative result, never an acceptance.
        if not accepted and not blocked:
            raise ValueError(f"{scope}: insufficient evidence for acceptance")
        observed = ", ".join(f"({ids[rid]}, {actual[rid]})" for rid in sorted(actual))
        yield _example(f"covers [{', '.join(expected)}] [{observed}]", accepted)


class Collapse:
    """Encode only node ordinals and the underlying valid directed links, never authored IDs."""
    def __init__(self, nodes, links):
        self.ids = {node: i for i, node in enumerate(sorted(nodes))}
        self.edges = str(sorted((self.ids[a], self.ids[b]) for a, targets in links.items() for b in targets))
        self.examples = []

    def path(self, src, dst, path):
        steps = [self.ids[node] for node in path]
        self.examples.append(_example(f"pathOK {self.edges} {self.ids[src]} {self.ids[dst]} {steps}"))

    def cuts(self, src, targets, reached):
        cut = str(sorted(self.ids[node] for node in reached))
        for dst in targets:
            self.examples.append(_example(f"cutOK {self.edges} {self.ids[src]} {self.ids[dst]} {cut}"))
