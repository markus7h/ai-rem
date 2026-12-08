"""Tests für pick() aus templates/graph.html: Stichwort-/Fokus-Auswahl, 500er-Limit,
Ausblenden unverbundener Knoten.

pick() ist reines Client-JS; der Test zieht die Funktion aus dem Template und
führt sie mit node aus (übersprungen, wenn node fehlt).
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node nicht installiert")


def _pick(ents, rels, seeds, depth, limit, show_iso=True):
    html = open(os.path.join(ROOT, "templates", "graph.html"), encoding="utf-8").read()
    fn = re.search(r"function pick\(.*?\n}\n", html, re.S).group(0)
    js = fn + (f"const r=pick({json.dumps(ents)},{json.dumps(rels)},"
               f"{'new Set(' + json.dumps(seeds) + ')' if seeds is not None else 'null'},"
               f"{depth},{limit},{json.dumps(show_iso)});console.log(JSON.stringify({{total:r.total,ids:r.ents.map(e=>e.id)}}));")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


ENTS = [{"id": i} for i in "abcde"]
RELS = [{"from_id": "a", "to_id": "b"}, {"from_id": "b", "to_id": "c"}, {"from_id": "d", "to_id": "e"}]


def test_no_seeds_caps_at_limit():
    assert _pick(ENTS, RELS, None, 1, 3) == {"total": 5, "ids": ["b", "a", "c"]}  # BFS ab dem Knoten mit den meisten Kanten


def test_seeds_with_neighbors_seeds_first():
    assert _pick(ENTS, RELS, ["c"], 1, 500) == {"total": 2, "ids": ["c", "b"]}
    assert _pick(ENTS, RELS, ["c"], 2, 500)["ids"] == ["c", "b", "a"]


def test_seeds_survive_limit():
    assert _pick(ENTS, RELS, ["e"], 1, 1)["ids"] == ["e"]


def test_empty_seeds_shows_nothing():
    assert _pick(ENTS, RELS, [], 1, 500) == {"total": 0, "ids": []}


def test_isolated_hidden_by_default_view():
    ents = ENTS + [{"id": "x"}]  # x hat keine Kante
    rels = RELS + [{"from_id": "c", "to_id": "zz"}, {"from_id": "x", "to_id": "x"}]  # Kante ins Unsichtbare / Selbstkante zählen nicht
    assert "x" not in _pick(ents, rels, None, 1, 500, show_iso=False)["ids"]
    assert _pick(ents, rels, None, 1, 500, show_iso=False)["total"] == 5


def test_isolated_seed_stays_visible():
    ents = ENTS + [{"id": "x"}]
    assert _pick(ents, RELS, ["x"], 1, 500, show_iso=False)["ids"] == ["x"]


def test_isolated_seed_hidden_when_others_connected():
    ents = ENTS + [{"id": "x"}]  # Stichwort trifft x (ohne Kante) und a
    assert _pick(ents, RELS, ["x", "a"], 1, 500, show_iso=False)["ids"] == ["a", "b"]
    assert "x" in _pick(ents, RELS, ["x", "a"], 1, 500, show_iso=True)["ids"]

def test_limit_does_not_strand_nodes():
    # Regression: Export-Reihenfolge p1,p2,p3,q1,q2,q3 + Limit 3 zeigte früher p1,p2,p3 ohne jede Kante
    ents = [{"id": i} for i in ["p1", "p2", "p3", "q1", "q2", "q3"]]
    rels = [{"from_id": f"p{n}", "to_id": f"q{n}"} for n in (1, 2, 3)]
    ids = _pick(ents, rels, None, 1, 3, show_iso=False)["ids"]
    shown = set(ids)
    assert ids and all(any((r["from_id"] == i and r["to_id"] in shown) or (r["to_id"] == i and r["from_id"] in shown) for r in rels) for i in ids)
