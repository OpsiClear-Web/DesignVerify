"""Concrete editor traces, replayed through the same pinned workflow as release."""
import json
import unittest
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from formal_graph import crossing_measure, crossing_pairs, turns
from verification.scopecheck import digest
from verification.workflow import validate_flow, verify_flows


def port(pid, side="out", data="number"):
    return dict(id=pid, side=side, type=data)


def node(box, *ports, parent=None, collapsed=False):
    return dict(parent=parent, box=box, collapsed=collapsed, ports=list(ports))


def edge(source, target, invalid=False):
    return dict(source=source, target=target, invalid=invalid)


def nested(x):
    return dict(nodes=dict(g=node([x, 0, 9, 9]), h=node([x + 1, 1, 7, 7], parent="g", collapsed=True),
                           child=node([x + 2, 2, 1, 1], parent="h"), peer=node([40, 1, 2, 2])), edges={})


def supply_chain():
    # Cedar supplies Mill via East. West's two warehouses have no connecting link.
    return dict(nodes=dict(Cedar=node([0, 3, 2, 2], port("source")),
                           East=node([3, 0, 5, 4]),
                           E1=node([4, 1, 3, 2], port("ei", "in"), port("eo"), parent="East"),
                           West=node([3, 5, 5, 7]),
                           W1=node([4, 6, 3, 2], port("wi", "in"), parent="West"),
                           W2=node([4, 9, 3, 2], port("wo"), parent="West"),
                           Mill=node([10, 1, 2, 2], port("mill", "in")),
                           Depot=node([10, 9, 2, 2], port("depot", "in"))),
                edges=dict(east=edge("source", "ei"), mill_link=edge("eo", "mill"),
                           west=edge("source", "wi"), depot_link=edge("wo", "depot")))


class GraphTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def pin(self, scope, before, *operations, capture="R"):
        flow, rows = [], []
        for i, (params, after, observed) in enumerate(operations):
            step = dict(params, id=f"op{i}")
            if i == 0 or step["kind"] == "state":
                step["before"] = before
            if step["kind"] == "state":
                step["after"] = after
            flow.append(step)
            rows.append(dict(observed, id=step["id"], ms=i + 1, before=before, after=after))
            before = after
        capabilities = {f"port-{step['edit']}" if step["kind"] == "ports" else step["kind"]
                        for step in flow if step["kind"] != "state"}
        case = dict(flow=flow, graph_operations=sorted(capabilities))
        validate_flow(case)
        proof = dict(scope=scope, case_sha256=digest(case), build="B", capture_id=capture, steps=rows)
        data = json.dumps(proof).encode()
        name = f"{scope}-{capture}.json"
        (self.root / name).write_bytes(data)
        return case, dict(artifact=name, sha256=sha256(data).hexdigest())

    def replay(self, before, *operations, certificates=None):
        case, ref = self.pin("edit", before, *operations)
        cases = dict(edit=case)
        return verify_flows(cases, cases, dict(build="B", capture_id="R", flows=dict(edit=ref)), self.root,
                            certificates=certificates)

    def test_move_nested_overlapping_selection_once_including_hidden_descendants(self):
        load = (dict(kind="state"), nested(0), {})
        move = dict(kind="move", selection=["g", "h"], delta=[20, 0])
        self.replay({"editor": "closed"}, load, (move, nested(20), {}))
        for key, x in (("child", 42), ("child", 2), ("h", 41), ("peer", 60)):
            bad = nested(20)
            bad["nodes"][key]["box"][0] = x
            with self.subTest(node=key, x=x), self.assertRaisesRegex(ValueError, "displacement"):
                self.replay({"editor": "closed"}, load, (move, bad, {}))
        before, after = nested(0), nested(20)
        before["nodes"]["child"]["box"][0] = after["nodes"]["child"]["box"][0] = 1e30
        with self.assertRaisesRegex(ValueError, "displacement"):
            self.replay(before, (move, after, {}))
        with self.assertRaisesRegex(ValueError, "ancestor and descendant"):
            self.replay(nested(0), (dict(move, selection=["g"]), nested(20), {}))
        with self.assertRaisesRegex(ValueError, "expected"):
            self.replay(nested(0), (move, nested(20), dict(passed=True)))

    def test_move_rejects_expanded_nested_group_and_separate_collapsed_root(self):
        def separate(x):
            graph = nested(x)
            graph["nodes"]["h"]["collapsed"] = False
            graph["nodes"].update(fold=node([x, 12, 5, 5], collapsed=True),
                                  hidden=node([x + 1, 13, 1, 1], parent="fold"))
            return graph

        move = dict(kind="move", selection=["g", "h", "fold"], delta=[20, 0])
        with self.assertRaisesRegex(ValueError, "nested collapsed group"):
            self.replay(separate(0), (move, separate(20), {}))

    def test_move_refits_only_unselected_ancestors_and_contains_moved_and_static_children(self):
        def grouped(x, width):
            graph = nested(x)
            graph["nodes"]["g"]["parent"] = "panel"
            graph["nodes"].update(panel=node([-1, -1, width, 11], parent="outer"),
                                  outer=node([-2, -2, width + 2, 13]),
                                  sibling=node([13, 1, 2, 2], parent="panel"))
            return graph

        move = dict(kind="move", selection=["g", "h"], delta=[20, 0])
        before, refit = grouped(0, 18), grouped(20, 31)
        self.replay(before, (move, refit, {}), certificates=[])
        for key, patch, reason in (
                ("panel", dict(box=[-1, -1, 18, 11]), "contain child g"),
                ("outer", dict(box=[-2, -2, 20, 13]), "contain child panel"),
                ("panel", dict(box=[16, -1, 14, 11]), "contain child sibling"),
                ("sibling", dict(box=[14, 1, 2, 2]), "unexpected node"),
                ("panel", dict(ports=[port("new")]), "unexpected node")):
            bad = deepcopy(refit)
            bad["nodes"][key].update(patch)
            with self.subTest(key=key, patch=patch), self.assertRaisesRegex(ValueError, reason):
                self.replay(before, (move, bad, {}), certificates=[])

    def test_move_refit_does_not_exempt_any_node_from_the_snapshot(self):
        before, after = nested(0), nested(20)
        for graph, width in ((before, 9), (after, 29)):
            graph["nodes"]["g"]["parent"] = "panel"
            graph["nodes"]["panel"] = node([0, 0, width, 9])
        move = dict(kind="move", selection=["g", "h"], delta=[20, 0])
        self.replay(before, (move, after, {}), certificates=[])
        for key in ("panel", "child", "peer"):
            bad = deepcopy(after)
            removed = bad["nodes"].pop(key)
            if key == "panel":
                bad["nodes"]["g"]["parent"] = None
            elif key == "child":
                bad["nodes"]["replacement"] = removed  # Still a valid collapsed subtree, same count.
            with self.subTest(omitted=key), self.assertRaisesRegex(ValueError, "changed node identities"):
                self.replay(before, (move, bad, {}), certificates=[])

    def test_move_refit_stops_at_the_first_collapsed_parent(self):
        before, after = nested(0), nested(20)
        for graph in (before, after):
            graph["nodes"]["g"]["parent"] = "panel"
            graph["nodes"].update(panel=node([0, 0, 29, 9], parent="fold"),
                                  fold=node([0, 0, 2, 2], parent="outer", collapsed=True),
                                  outer=node([0, 0, 4, 4]))
        move = dict(kind="move", selection=["g", "h"], delta=[20, 0])
        self.replay(before, (move, after, {}), certificates=[])
        for key in ("fold", "outer"):
            bad = deepcopy(after)
            bad["nodes"][key]["box"][2] += 1
            with self.subTest(ancestor=key), self.assertRaisesRegex(ValueError, "unexpected node"):
                self.replay(before, (move, bad, {}), certificates=[])

    def test_decimal_move_with_a_selected_grandchild(self):
        move = dict(kind="move", selection=["g", "child"], delta=[0.2, -1])
        before, after = nested(0.1), nested(0.3)
        for key in ("g", "h", "child"):
            after["nodes"][key]["box"][1] -= 1
        self.replay(before, (move, after, {}), certificates=[])
        after["nodes"]["g"]["box"][0] = 0.1 + 0.2
        with self.assertRaisesRegex(ValueError, "displacement"):
            self.replay(before, (move, after, {}))

    def test_strict_graph_structure_and_geometry_at_approval(self):
        move = dict(kind="move", selection=["g", "h"], delta=[20, 0])
        for key, patch, reason in (
                ("g", dict(parent="child"), "cycle"), ("h", dict(parent="absent"), "parent"),
                ("child", dict(collapsed=True), "only groups"), ("g", dict(collapsed=1), "boolean"),
                ("h", dict(ports=[port("peer")]), "duplicate"), ("g", dict(ports=[port("p"), port("p")]), "duplicate"),
                ("g", dict(box=[0, 1, 0, 1]), "positive"), ("h", dict(box=[True, 2, 3, 4]), "finite"),
                ("h", dict(box=[0, float("inf"), 3, 4]), "finite"), ("peer", dict(children=[]), "expected")):
            graph = nested(0)
            graph["nodes"][key].update(patch)
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, reason):
                self.replay(graph, (move, nested(20), {}))

    def test_collapse_requires_actual_directed_paths_not_the_quotient_graph(self):
        # a -> x -> c -> d reaches d, but y -> b is disconnected from x inside g.
        graph = dict(nodes=dict(g=node([3, 0, 4, 8]),
                                x=node([4, 1, 2, 2], port("xi", "in"), port("xo"), parent="g"),
                                y=node([4, 5, 2, 2], port("yo"), parent="g"),
                                a=node([0, 1, 2, 2], port("ao"), port("ai", "in"), port("text", data="string")),
                                b=node([9, 5, 2, 2], port("bi", "in")),
                                c=node([9, 1, 2, 2], port("ci", "in"), port("co")),
                                d=node([13, 1, 2, 2], port("di", "in"))),
                     edges=dict(ax=edge("ao", "xi"), yb=edge("yo", "bi"), xc=edge("xo", "ci"),
                                cd=edge("co", "di"), ca=edge("co", "ai"), ab=edge("text", "bi", invalid=True)))
        after = deepcopy(graph)
        after["nodes"]["g"]["collapsed"] = True
        step = dict(kind="collapse", group="g", queries=[["a", "b"], ["a", "d"], ["d", "a"]])
        path = ["a", "x", "c", "d"]
        self.replay(graph, (step, after, dict(paths=[None, path, None])), certificates=[])
        for paths, reason in (([["a", "g", "b"], path, None], "fictitious"),
                              ([["a", "b"], path, None], "fictitious"),
                              ([["a", "x", "y", "b"], path, None], "fictitious"),
                              ([None, None, None], "missing real"), ([None, path], "missing or extra"),
                              ([None, path, ["d", "c", "a"]], "fictitious")):
            with self.subTest(paths=paths), self.assertRaisesRegex(ValueError, reason):
                self.replay(graph, (step, after, dict(paths=paths)))
        with self.assertRaisesRegex(ValueError, "disconnected group"):
            self.replay(graph, (dict(step, queries=step["queries"][1:]), after, dict(paths=[path, None])))
        del after["edges"]["xc"]
        with self.assertRaisesRegex(ValueError, "changed edge"):
            self.replay(graph, (step, after, dict(paths=[None, path, None])))

    def test_collapse_scenarios_combine_across_groups_and_scopes_but_not_runs(self):
        graph = supply_chain()
        east = dict(kind="collapse", group="East", queries=[["Cedar", "Mill"]])
        west = dict(kind="collapse", group="West", queries=[["Cedar", "Depot"]])
        through = dict(paths=[["Cedar", "E1", "Mill"]])
        disconnected = dict(paths=[None])
        left, right = deepcopy(graph), deepcopy(graph)
        left["nodes"]["East"]["collapsed"] = right["nodes"]["West"]["collapsed"] = True
        both = deepcopy(left)
        both["nodes"]["West"]["collapsed"] = True
        self.replay(graph, (east, left, through), (west, both, disconnected), certificates=[])
        for step, after, result in ((east, left, through), (west, right, disconnected)):
            with self.subTest(group=step["group"]), self.assertRaisesRegex(ValueError, "same run"):
                self.replay(graph, (step, after, result))
        with self.assertRaisesRegex(ValueError, "at least one query"):
            self.replay(graph, (dict(east, queries=[]), left, dict(paths=[])))
        with self.assertRaisesRegex(ValueError, "fictitious"):
            self.replay(graph, (east, left, through), (west, both, dict(paths=[["Cedar", "West", "Depot"]])))

        # A second legitimate path must not replace the through-group witness on a partial repeat.
        for snapshot in (graph, left, right):
            snapshot["edges"]["direct"] = edge("source", "mill")
        cases, refs = {}, {}
        cases["east"], refs["east"] = self.pin("east", graph, (east, left, through))
        cases["west"], refs["west"] = self.pin("west", graph, (west, right, disconnected))
        primary = verify_flows(cases, cases, dict(build="B", capture_id="R", flows=refs), self.root, certificates=[])
        for result in (through, dict(paths=[["Cedar", "Mill"]])):
            _, ref = self.pin("east", graph, (east, left, result), capture="repeat")
            repeat = dict(build="B", capture_id="repeat", flows={"east": ref})
            if result == through:
                verify_flows(cases, repeat["flows"], repeat, self.root, primary_queries=primary)
            else:
                with self.assertRaisesRegex(ValueError, "repeat changed"):
                    verify_flows(cases, repeat["flows"], repeat, self.root, primary_queries=primary)

    def test_repeated_copy_remaps_subtree_internal_and_both_boundary_directions(self):
        def cluster(tag, x, keep):
            nodes = {"g" + tag: node([x, 0, 10, 4]),
                     "a" + tag: node([x + 1, 1, 2, 2], port("p" + tag), port("i" + tag, "in"), parent="g" + tag),
                     "b" + tag: node([x + 7, 1, 2, 2], port("q" + tag, "in"), port("r" + tag), parent="g" + tag)}
            edges = {"ab" + tag: edge("p" + tag, "q" + tag)}
            if keep:
                edges["bc" + tag] = edge("r" + tag, "z")
                edges["ca" + tag] = edge("w", "i" + tag)
            return nodes, edges

        nodes, edges = cluster("", 0, True)
        nodes["c"] = node([60, 1, 2, 2], port("z", "in"), port("w"))
        before = dict(nodes=nodes, edges=edges)
        for policy in ("drop", "keep"):
            approve = dict(kind="copy", selection=["g", "a"], delta=[20, 0], external=policy)
            copied = "g a b p q r i ab" + (" bc ca" if policy == "keep" else "")
            m1, m2 = ({k: k + tag for k in copied.split()} for tag in ("1", "2"))
            n1, e1 = cluster("1", 20, policy == "keep")
            first = dict(nodes=nodes | n1, edges=edges | e1)
            n2, e2 = cluster("2", 40, policy == "keep")
            second = dict(nodes=first["nodes"] | n2, edges=first["edges"] | e2)
            one = (approve, first, dict(mapping=m1))
            again = dict(approve, delta=[40, 0])
            two = (again, second, dict(mapping=m2))
            self.replay(before, one, two)
            for pid, eid in (("retired", "removed"), ("p1", "removed"), ("retired", "ab1")):
                retired = deepcopy(before)
                retired["nodes"]["c"]["ports"].append(port(pid))
                retired["edges"][eid] = edge(pid, "i")
                delete = dict(kind="ports", edit="delete", port=pid, resolution="disconnect")
                if pid == "retired" and eid == "removed":
                    self.replay(retired, (delete, before, {}), one, two)
                else:
                    for remove in (delete, dict(kind="state")):
                        with self.subTest(pid=pid, eid=eid, remove=remove), self.assertRaisesRegex(ValueError, "fresh"):
                            self.replay(retired, (remove, before, {}), one, two)
            with self.assertRaisesRegex(ValueError, "twice consecutively"):
                self.replay(before, one, (dict(kind="state"), before, {}), one)
            with self.assertRaisesRegex(ValueError, "fresh"):
                self.replay(before, one, one)
            for section, key, patch, reason in (
                    ("edges", "ab2", dict(target="q"), "copied endpoints"),
                    ("edges", "ab2", dict(source="p1"), "copied endpoints"),
                    ("nodes", "b2", dict(parent="g"), "parent"),
                    ("edges", "ab", dict(target="q1"), "original edge"),
                    ("nodes", "c", dict(box=[61, 1, 2, 2]), "original node")):
                bad = deepcopy(second)
                bad[section][key].update(patch)
                with self.subTest(policy=policy, key=key, patch=patch), self.assertRaisesRegex(ValueError, reason):
                    self.replay(before, one, (again, bad, dict(mapping=m2)))
            for mapping in (dict(m2, p="q2"), dict(m2, a="b"), dict(m2, bc="bc2") if policy == "drop" else
                            {k: v for k, v in m2.items() if k != "bc"}):
                with self.subTest(policy=policy, mapping=mapping), self.assertRaisesRegex(ValueError, "fresh|mapping"):
                    self.replay(before, one, (again, second, dict(mapping=mapping)))

    def test_port_identity_survives_reorder_removal_and_incompatibility(self):
        def state(outputs, **edges):
            return dict(nodes=dict(a=node([0, 0, 2, 2], *outputs),
                                   b=node([6, 0, 2, 2], port("u", "in"), port("v", "in"))), edges=edges)

        p, q, r = port("p"), port("q"), port("r")
        e, f = edge("p", "u"), edge("q", "v")
        before = state([p, q, r], e=e, f=f)
        reorder = dict(kind="ports", edit="reorder", node="a", order=["q", "r", "p"])
        delete = dict(kind="ports", edit="delete", port="q", resolution="disconnect")
        change = dict(kind="ports", edit="incompatible", port="p", type="text", resolution="flag")
        one = (reorder, state([q, r, p], e=e, f=f), {})
        two = (delete, state([r, p], e=e), {})
        changed = [r, port("p", data="text")]
        three = (change, state(changed, e=edge("p", "u", invalid=True)), {})
        self.replay(before, one, two, three)
        self.replay(before, one, two, (dict(change, resolution="disconnect"), state(changed), {}))
        self.replay(before, one, two)  # No type editing capability in this case.
        for i, bad, reason in ((0, state([q, r, p], e=edge("q", "u"), f=f), "retargeting"),
                               (1, state([r, p], e=e, f=edge("r", "v")), "disconnect"),
                               (1, state([r, p], e=e, f=f), "port references"),
                               (1, state([r, p]), "silent removal"),
                               (2, state(changed, e=e), "invalid flag"),
                               (2, state(changed, e=edge("r", "u")), "retargeting"),
                               (2, state(changed, e=edge("p", "v", invalid=True)), "retargeting"),
                               (2, state(changed), "silent removal")):
            ops = [one, two, three]
            ops[i] = (ops[i][0], bad, {})
            with self.subTest(step=i, bad=bad), self.assertRaisesRegex(ValueError, reason):
                self.replay(before, *ops)

    def test_directed_parallel_reciprocal_and_loop_routes_after_resize(self):
        graph = dict(nodes=dict(a=node([-2, 4, 2, 2], port("ao"), port("ai", "in")),
                                b=node([12, 4, 2, 2], port("bo"), port("bi", "in")),
                                c=node([4, -2, 2, 2], port("co")),
                                d=node([4, 10, 2, 2], port("di", "in"))),
                     edges=dict(ab=edge("ao", "bi"), ab2=edge("ao", "bi"), ba=edge("bo", "ai"),
                                loop=edge("ao", "ai"), cd=edge("co", "di")))
        step = dict(kind="route", node="b", box=[10, 4, 4, 2])
        after = deepcopy(graph)
        after["nodes"]["b"]["box"] = step["box"]
        lines = dict(ab=[[0, 5], [10, 5]], ab2=[[0, 5], [10, 5]], ba=[[10, 4], [8, 4], [0, 4]],
                     loop=[[0, 6], [1, 7], [-1, 7], [-1, 6]], cd=[[5, 0], [5, 10]])
        self.replay(graph, (step, after, dict(routes=lines)), certificates=[])
        scores = [crossing_measure(s, t) for s, t in crossing_pairs(lines.values())]
        self.assertCountEqual(scores, [1, 1, 1, None])  # Three crossings, one coincident pair.
        lines["ba"].reverse()
        with self.assertRaisesRegex(ValueError, "ba: detached source"):
            self.replay(graph, (step, after, dict(routes=lines)), certificates=[])

    def test_collapsed_route_uses_visible_aggregate_boundaries_and_source_link_ids(self):
        graph = dict(nodes=dict(left=node([-2, 1, 2, 2], port("start")),
                                g=node([2, 0, 2, 4], collapsed=True),
                                h=node([5, 0, 5, 4], parent="g", collapsed=True),
                                a=node([5, 1, 2, 2], port("ai", "in"), port("ao"), parent="h"),
                                b=node([8, 1, 1, 2], port("bi", "in"), port("bo"), parent="h"),
                                right=node([11, 1, 2, 2], port("end", "in")),
                                obstacle=node([6, 3, 2, 2])),
                     edges=dict(incoming=edge("start", "ai"), internal=edge("ao", "bi"), outgoing=edge("bo", "end")))
        step = dict(kind="route", node="right", box=[10, 1, 2, 2])
        after = deepcopy(graph)
        after["nodes"]["right"]["box"] = step["box"]
        lines = dict(incoming=[[0, 2], [2, 2]], outgoing=[[4, 2], [10, 2]])
        self.replay(graph, (step, after, dict(routes=lines)), certificates=[])
        for bad, reason in ((dict(lines, incoming=[[0, 2], [5, 2]]), "detached target"),
                            (dict(lines, outgoing=[[9, 2], [10, 2]]), "detached source"),
                            (dict(lines, outgoing=[[4, 2], [7, 4], [10, 2]]), "unrelated node obstacle"),
                            (dict(lines, internal=[[7, 2], [8, 2]]), "exactly the valid"),
                            (dict(incoming=lines["incoming"]), "exactly the valid")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, reason):
                self.replay(graph, (step, after, dict(routes=bad)))
        with self.assertRaisesRegex(ValueError, "visible node"):
            self.replay(graph, (dict(step, node="b"), after, dict(routes=lines)))
        after["edges"]["outgoing"]["source"] = "ao"
        with self.assertRaisesRegex(ValueError, "changed edge"):
            self.replay(graph, (step, after, dict(routes=lines)))

    def test_derived_crossing_can_exceed_the_raw_rational_limit(self):
        graph = dict(nodes=dict(a=node([-1, -1, 1, 2], port("ao")), b=node([2, -1, 1, 2], port("bi", "in")),
                                c=node([-1, 1, 2, 1], port("co")), d=node([-1, -2, 2, 1], port("di", "in"))),
                     edges=dict(ab=edge("ao", "bi"), cd=edge("co", "di")))
        step = dict(kind="route", node="b", box=[1, -1, 1, 2])
        after = deepcopy(graph)
        after["nodes"]["b"]["box"] = step["box"]
        slope = Fraction("0.1234567891")
        score = crossing_measure(((0, 0), (1, slope)), ((0, 1), (slope, -1)))
        self.assertEqual(score, (2 + slope ** 2) ** 2 / ((2 + slope ** 2) ** 2 + slope ** 2))
        self.assertGreater(score.denominator.bit_length(), 128)
        lines = dict(ab=[[0, 0], [1, 0.1234567891]], cd=[[0, 1], [0.1234567891, -1]])
        self.replay(graph, (step, after, dict(routes=lines)), certificates=[])
        lines["ab"][1][1] = 1e-40
        with self.assertRaisesRegex(ValueError, "128-bit"):
            self.replay(graph, (step, after, dict(routes=lines)), certificates=[])

    def test_proper_crossings_and_heading_changes_are_exact(self):
        horizontal = ((0, 0), (20, 0))
        for segment in (((4, -1), (4, 0)), ((20, 0), (23, 3)), ((8, 0), (24, 0)), ((20, -3), (20, 3))):
            with self.subTest(segment=segment):
                self.assertIsNone(crossing_measure(horizontal, segment))
        shallow = ((0, -1), (20, 1))
        self.assertEqual(crossing_measure(horizontal, shallow), Fraction(1, 101))
        self.assertEqual(crossing_measure(shallow, horizontal[::-1]), Fraction(1, 101))
        self.assertEqual(turns([(0, 0), (2, 1), (6, 3), (4, 2), (4, 0)]), 2)
        self.assertEqual(list(crossing_pairs([[(0, 0), (2, 2), (0, 2), (2, 0)]])), [])

    def test_route_after_movement_checks_every_segment_not_just_vertices(self):
        graph = dict(nodes=dict(g=node([-1, -4, 14, 10]),
                                a=node([0, 1, 2, 2], port("p"), parent="g"),
                                b=node([10, 1, 2, 2], port("q", "in"), parent="g"),
                                c=node([5, -3, 2, 2])), edges=dict(ab=edge("p", "q")))
        step = dict(kind="route", node="c", box=[5, 1, 2, 2])
        after = deepcopy(graph)
        after["nodes"]["c"]["box"] = step["box"]
        tangent = [[2, 2], [5, 1], [7, 1], [10, 2]]
        self.replay(graph, (step, after, dict(routes=dict(ab=tangent))))
        for line, reason in (([[2, 2], [10, 2]], "unrelated node c"),
                             ([[2, 2], [5, 1], [7, 3], [10, 2]], "unrelated node c"),
                             ([[2, 2], [6, 0], [6, 4], [10, 2]], "unrelated node c"),
                             ([[3, 1], [10, 1]], "detached source"), ([[2, 1], [9, 1]], "detached target"),
                             ([[2, True], [10, 1]], "finite"), ([[2, 1], [2, 1], [10, 1]], "zero-length")):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, reason):
                self.replay(graph, (step, after, dict(routes=dict(ab=line))))
        with self.assertRaisesRegex(ValueError, "exactly the valid edges"):
            self.replay(graph, (step, after, dict(routes={})))
        with self.assertRaisesRegex(ValueError, "unexpected node"):
            self.replay(graph, (step, graph, dict(routes=dict(ab=tangent))))


if __name__ == "__main__":
    unittest.main()
