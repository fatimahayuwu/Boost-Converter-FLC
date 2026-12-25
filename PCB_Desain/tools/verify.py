#!/usr/bin/env python3
"""Verifikasi skematik: ERC + cocokkan kelompok pin tiap net hasil KiCad dengan expected_nets.json.

Nama net di KiCad bisa berbeda (net tanpa label diberi nama otomatis), jadi yang dibandingkan
adalah KELOMPOK pin: setiap net rancangan harus menjadi tepat satu net di KiCad.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from gen_schematic import parse, find  # noqa: E402

CLI = r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe"
HERE = os.path.dirname(os.path.abspath(__file__))
KDIR = os.path.dirname(HERE)
SCH = os.path.join(KDIR, "boost_fuzzy.kicad_sch")
TMP = os.environ.get("VERIFY_TMP", HERE)


def run(*args):
    r = subprocess.run([CLI, *args], capture_output=True, text=True)
    if r.returncode not in (0, 5):
        print(r.stdout, r.stderr)
        raise SystemExit(f"kicad-cli gagal: {args[:3]}")


erc = os.path.join(TMP, "erc.rpt")
run("sch", "erc", "--severity-all", "-o", erc, SCH)
print(open(erc, encoding="utf-8").read())

net = os.path.join(TMP, "boost.net")
run("sch", "export", "netlist", "--format", "kicadsexpr", "-o", net, SCH)
tree = parse(open(net, encoding="utf-8").read())[0]
kicad = []
for n in find(tree, "nets")[1:]:
    nodes = frozenset((str(find(x, "ref")[1]), str(find(x, "pin")[1]))
                      for x in n if isinstance(x, list) and x[0] == "node")
    nodes = frozenset(x for x in nodes if not x[0].startswith("#"))
    if nodes:
        kicad.append((str(find(n, "name")[1]), nodes))

exp = json.load(open(os.path.join(HERE, "expected_nets.json")))
ok = True
matched = set()
for name, pins in exp["nets"].items():
    want = frozenset((r, p) for r, p in pins if not r.startswith("#"))
    first = next(iter(want))
    hit = [(kn, ks) for kn, ks in kicad if first in ks]
    if len(hit) != 1 or hit[0][1] != want:
        ok = False
        got = hit[0][1] if hit else set()
        print(f"BEDA net {name}:\n  kurang: {sorted(want - got)}\n  lebih : {sorted(got - want)}")
    else:
        matched.add(hit[0][0])
for kn, ks in kicad:
    if kn not in matched and len(ks) > 1:
        ok = False
        print(f"NET TAK TERDUGA {kn}: {sorted(ks)}")

comps = find(tree, "components")
for c in comps[1:]:
    ref = str(find(c, "ref")[1])
    fp = find(c, "footprint")
    if not ref.startswith("#") and (fp is None or not str(fp[1])):
        ok = False
        print(f"FOOTPRINT KOSONG: {ref}")

print("NETLIST COCOK" if ok else "NETLIST TIDAK COCOK")
print(f"{len(exp['nets'])} net rancangan, {len(comps) - 1} komponen")
