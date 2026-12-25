#!/usr/bin/env python3
"""
Generator skematik KiCad 9 untuk proyek Boost Converter Fuzzy (ESP32).

Menghasilkan (di folder kicad/):
  boost_fuzzy.kicad_pro, boost_fuzzy.kicad_sch,
  boost_fuzzy.kicad_sym (simbol proyek), boost_fuzzy.pretty/ (footprint proyek),
  sym-lib-table, fp-lib-table, tools/expected_nets.json (untuk verifikasi)

PERINGATAN: menjalankan ulang script ini MENIMPA boost_fuzzy.kicad_sch.
"""
import copy
import json
import os
import re
import uuid

KICAD = r"C:\Program Files\KiCad\9.0\share\kicad"
SYMDIR = os.path.join(KICAD, "symbols")
FPDIR = os.path.join(KICAD, "footprints")
OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PROJ = "boost_fuzzy"
G = 2.54
NC = None

# =====================================================================
# S-expression
# =====================================================================
class Q(str):
    """Token string bertanda kutip; isinya teks mentah (sudah di-escape)."""


def q(s):
    return Q(str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n"))


TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)


def parse(text):
    stack = [[]]
    pos, n = 0, len(text)
    while pos < n:
        m = TOKEN.match(text, pos)
        if not m:
            if text[pos:].strip() == "":
                break
            raise ValueError(f"parse error @{pos}: {text[pos:pos + 40]!r}")
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            node = stack.pop()
            stack[-1].append(node)
        elif m.group(3) is not None:
            stack[-1].append(Q(m.group(3)))
        elif m.group(4) is not None:
            stack[-1].append(m.group(4))
    return stack[0]


def num(x):
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, int):
        return str(x)
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def fmt(node, ind=0):
    if isinstance(node, Q):
        return '"' + node + '"'
    if isinstance(node, (int, float)):
        return num(node)
    if isinstance(node, list):
        parts = [fmt(x, ind + 1) for x in node]
        one = "(" + " ".join(parts) + ")"
        if len(one) <= 110 or not any(isinstance(x, list) for x in node):
            return one
        pad = "\t" * (ind + 1)
        head = []
        rest = []
        for x, p in zip(node, parts):
            (rest if (isinstance(x, list) or rest) else head).append(p)
        return "(" + " ".join(head) + "".join("\n" + pad + r for r in rest) + "\n" + "\t" * ind + ")"
    return str(node)


def find(node, key):
    return next((x for x in node if isinstance(x, list) and x and x[0] == key), None)


def uid():
    return Q(str(uuid.uuid4()))


# =====================================================================
# Library
# =====================================================================
_libs = {}


def lib_symbols(lib):
    if lib not in _libs:
        path = os.path.join(SYMDIR, lib + ".kicad_sym")
        with open(path, encoding="utf-8") as f:
            tree = parse(f.read())[0]
        _libs[lib] = {str(n[1]): n for n in tree if isinstance(n, list) and n and n[0] == "symbol"}
    return _libs[lib]


def get_flat(lib, name):
    syms = lib_symbols(lib)
    if name not in syms:
        raise KeyError(f"Simbol {lib}:{name} tidak ditemukan")
    node = copy.deepcopy(syms[name])
    ext = find(node, "extends")
    if not ext:
        return node
    parent = get_flat(lib, str(ext[1]))
    pname = str(parent[1])
    child_props = {str(p[1]): p for p in node if isinstance(p, list) and p[0] == "property"}
    new, used = ["symbol", Q(name)], set()
    for item in parent[2:]:
        if isinstance(item, list) and item[0] == "property" and str(item[1]) in child_props:
            new.append(child_props[str(item[1])])
            used.add(str(item[1]))
        elif isinstance(item, list) and item[0] == "symbol":
            sub = copy.deepcopy(item)
            sub[1] = Q(name + str(sub[1])[len(pname):])
            new.append(sub)
        else:
            new.append(item)
    extra = [p for k, p in child_props.items() if k not in used]
    idx = next((i for i, it in enumerate(new) if isinstance(it, list) and it[0] == "symbol"), len(new))
    new[idx:idx] = extra
    return new


def sym_pins(flat):
    name = str(flat[1])
    pins = []
    for sub in flat:
        if not (isinstance(sub, list) and sub and sub[0] == "symbol"):
            continue
        u, s = str(sub[1])[len(name) + 1:].split("_")
        for p in sub:
            if isinstance(p, list) and p and p[0] == "pin":
                at = find(p, "at")
                h = find(p, "hide")
                pins.append(dict(
                    unit=int(u), style=int(s), type=str(p[1]),
                    x=float(at[1]), y=float(at[2]), rot=int(float(at[3])) % 360 if len(at) > 3 else 0,
                    name=str(find(p, "name")[1]), num=str(find(p, "number")[1]),
                    hidden=("hide" in p) or (h is not None and str(h[1]) == "yes")))
    return pins


def fp_ok(fp):
    lib, name = fp.split(":")
    if lib == PROJ:
        return True
    return os.path.exists(os.path.join(FPDIR, lib + ".pretty", name + ".kicad_mod"))


def pick_fp(*cands):
    for c in cands:
        if fp_ok(c):
            return c
    print(f"PERINGATAN: footprint tidak ditemukan: {cands}")
    return cands[0]


# =====================================================================
# Simbol proyek (modul & IC custom)
# =====================================================================
def _font():
    return ["effects", ["font", ["size", 1.27, 1.27]]]


def _prop(key, val, x, y, hide=False, justify=None):
    eff = ["effects", ["font", ["size", 1.27, 1.27]]]
    if justify:
        eff.append(["justify", *justify])
    if hide:
        eff.append(["hide", "yes"])
    return ["property", Q(key), q(val), ["at", x, y, 0], eff]


def ic_symbol(name, ref, value, fp, desc, left=(), right=(), top=(), bottom=(), width=12.7, min_rows=1):
    rows = max(len(left), len(right), min_rows)
    top_y = ((rows - 1) // 2) * G
    hw = width / 2
    ybody_t = top_y + G
    ybody_b = top_y - (rows - 1) * G - G
    pins = []

    def add(num_, pname, typ, x, y, rot):
        pins.append(["pin", typ, "line", ["at", x, y, rot], ["length", G],
                     ["name", q(pname), _font()], ["number", q(num_), _font()]])

    for i, (n_, pn, t) in enumerate(left):
        add(n_, pn, t, -(hw + G), top_y - i * G, 0)
    for i, (n_, pn, t) in enumerate(right):
        add(n_, pn, t, hw + G, top_y - i * G, 180)
    for i, (n_, pn, t) in enumerate(top):
        add(n_, pn, t, (i - (len(top) - 1) / 2) * 2 * G, ybody_t + G, 270)
    for i, (n_, pn, t) in enumerate(bottom):
        add(n_, pn, t, (i - (len(bottom) - 1) / 2) * 2 * G, ybody_b - G, 90)
    ytxt_t = ybody_t + (G + 1.27 if top else 1.27)
    if bottom:  # value di kanan bawah agar tidak menabrak label pin bawah
        val_prop = _prop("Value", value, hw + 1.27, ybody_b - 1.27, justify=["left", "top"])
    else:
        val_prop = _prop("Value", value, -hw, ybody_b - 1.27, justify=["left", "top"])
    return ["symbol", Q(name), ["pin_names", ["offset", 1.016]],
            ["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"],
            _prop("Reference", ref, -hw, ytxt_t, justify=["left", "bottom"]),
            val_prop,
            _prop("Footprint", fp, 0, 0, hide=True),
            _prop("Datasheet", "", 0, 0, hide=True),
            _prop("Description", desc, 0, 0, hide=True),
            ["symbol", Q(name + "_0_1"),
             ["rectangle", ["start", -hw, ybody_t], ["end", hw, ybody_b],
              ["stroke", ["width", 0.254], ["type", "default"]], ["fill", ["type", "background"]]]],
            ["symbol", Q(name + "_1_1"), *pins]]


FP_ESP = f"{PROJ}:ESP32_DevKit_V1_30pin"
FP_INA = "Connector_PinSocket_2.54mm:PinSocket_1x08_P2.54mm_Vertical"
FP_MP = "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical"
FP_DIP8 = "Package_DIP:DIP-8_W7.62mm"

P, PI, PO, BI, IN_, OUT_, OC, NCT = ("passive", "power_in", "power_out", "bidirectional",
                                     "input", "output", "open_collector", "no_connect")

CUSTOM = [
    ic_symbol("ESP32_DevKit_V1_30pin", "U", "ESP32_DevKit_V1_30pin", FP_ESP,
              "ESP32 DevKit V1 30 pin (ESP32-WROOM-32), dipasang di 2x header female",
              left=[("1", "EN", IN_), ("2", "VP", IN_), ("3", "VN", IN_), ("4", "D34", IN_),
                    ("5", "D35", IN_), ("6", "D32", BI), ("7", "D33", BI), ("8", "D25", BI),
                    ("9", "D26", BI), ("10", "D27", BI), ("11", "D14", BI), ("12", "D12", BI),
                    ("13", "D13", BI), ("14", "GND", PI), ("15", "VIN", PI)],
              right=[("16", "D23", BI), ("17", "D22", BI), ("18", "TX0", BI), ("19", "RX0", BI),
                     ("20", "D21", BI), ("21", "D19", BI), ("22", "D18", BI), ("23", "D5", BI),
                     ("24", "TX2", BI), ("25", "RX2", BI), ("26", "D4", BI), ("27", "D2", BI),
                     ("28", "D15", BI), ("29", "GND", PI), ("30", "3V3", PO)],
              width=15.24),
    ic_symbol("INA226_Module", "U", "INA226_Module", FP_INA,
              "Modul INA226. COCOKKAN urutan pin dengan modulmu.",
              left=[("8", "IN+", P), ("1", "VCC", PI), ("2", "GND", PI), ("3", "SCL", IN_),
                    ("4", "SDA", BI)],
              right=[("7", "IN-", P), ("6", "VBS", IN_), ("5", "ALE", OC)],
              width=10.16),
    ic_symbol("MP1584_Module", "U", "MP1584_Module", FP_MP,
              "Modul buck MP1584 (setel tegangan output sebelum dipasang)",
              left=[("1", "IN+", PI), ("2", "IN-", P)],
              right=[("3", "OUT+", PO), ("4", "OUT-", P)], width=17.78),
    ic_symbol("TC4420", "U", "TC4420", FP_DIP8, "Gate driver MOSFET 6 A non-inverting",
              left=[("2", "IN", IN_), ("3", "NC", NCT)],
              right=[("6", "OUT", OUT_), ("7", "OUT", P)],  # pin ganda: passive agar ERC bersih
              top=[("1", "VDD", PI), ("8", "VDD", PI)],
              bottom=[("4", "GND", PI), ("5", "GND", PI)], width=20.32, min_rows=5),
    ic_symbol("TC4427A", "U", "TC4427A", FP_DIP8,
              "Gate driver ganda 1.5 A non-inverting (A dan B diparalel)",
              left=[("2", "INA", IN_), ("4", "INB", IN_), ("1", "NC", NCT)],
              right=[("7", "OUTA", OUT_), ("5", "OUTB", P), ("8", "NC", NCT)],  # OUTB passive: diparalel
              top=[("6", "VDD", PI)],
              bottom=[("3", "GND", PI)], width=17.78, min_rows=4),
]
_libs[PROJ] = {str(s[1]): s for s in CUSTOM}


# =====================================================================
# Skematik
# =====================================================================
OUTWARD = {0: (-1, 0), 180: (1, 0), 90: (0, 1), 270: (0, -1)}
LBL = {(-1, 0): (180, ["right", "bottom"]), (1, 0): (0, ["left", "bottom"]),
       (0, 1): (270, ["right", "bottom"]), (0, -1): (90, ["left", "bottom"])}


DIRS = {"L": (-1, 0), "R": (1, 0), "D": (0, 1), "U": (0, -1)}
_COS = {0: 1, 90: 0, 180: -1, 270: 0}
_SIN = {0: 0, 90: 1, 180: 0, 270: -1}


def _mm(v):
    return round(v * G, 4)


class Sch:
    """Skematik dengan koordinat dalam satuan grid (1 grid = 2.54 mm).

    place()      menaruh simbol (boleh diputar 0/90/180/270) dan mencatat net tiap pin.
    wire()       menggambar kabel (polyline) antar titik grid.
    P()          posisi pin (grid) untuk dipakai wire().
    label_pin()  kabel pendek + label net di ujung pin (untuk sambungan antar blok).
    save()       memecah kabel di titik T dan menambah junction otomatis.
    """

    def __init__(self):
        self.root = str(uuid.uuid4())
        self.items = []
        self.libsyms = {}
        self.netpins = {}
        self.footprints = {}
        self.pins = {}       # (ref, num) -> (gx, gy, (dx, dy))
        self.pinnet = {}     # (ref, num) -> net
        self.pinname = {}    # (ref, name) -> [num]
        self.segs = []       # [(x1, y1, x2, y2)] dalam mm
        self.labels = []     # (net, x, y, dir)

    # ---------- primitif ----------
    def wire(self, *pts):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if x1 != x2 and y1 != y2:
                raise ValueError(f"kabel harus horizontal/vertikal: {(x1, y1)} -> {(x2, y2)}")
            if (x1, y1) != (x2, y2):
                self.segs.append((_mm(x1), _mm(y1), _mm(x2), _mm(y2)))

    def label_at(self, net, gx, gy, d):
        self.labels.append((net, _mm(gx), _mm(gy), DIRS[d]))

    def P(self, ref, key):
        key = str(key)
        if (ref, key) not in self.pins:
            nums = self.pinname.get((ref, key), [])
            if len(nums) != 1:
                raise KeyError(f"pin {ref}:{key} tidak ada / ambigu {nums}")
            key = nums[0]
        x, y, _ = self.pins[(ref, key)]
        return (x, y)

    def _num(self, ref, key):
        key = str(key)
        if (ref, key) in self.pins:
            return key
        nums = self.pinname.get((ref, key), [])
        if len(nums) != 1:
            raise KeyError(f"pin {ref}:{key} tidak ada / ambigu {nums}")
        return nums[0]

    def label_pin(self, ref, key, length=1, net=None):
        num = self._num(ref, key)
        x, y, (dx, dy) = self.pins[(ref, num)]
        net = net or self.pinnet[(ref, num)]
        ex, ey = x + dx * length, y + dy * length
        self.wire((x, y), (ex, ey))
        d = {(-1, 0): "L", (1, 0): "R", (0, 1): "D", (0, -1): "U"}[(dx, dy)]
        self.label_at(net, ex, ey, d)

    def text(self, s, gx, gy, size=1.27, bold=False):
        font = ["font", ["size", size, size]]
        if bold:
            font += [["thickness", 0.4], ["bold", "yes"]]
        self.items.append(["text", q(s), ["exclude_from_sim", "no"], ["at", gx * G, gy * G, 0],
                           ["effects", font, ["justify", "left", "top"]], ["uuid", uid()]])

    def box(self, gx1, gy1, gx2, gy2, title):
        self.items.append(["rectangle", ["start", gx1 * G, gy1 * G], ["end", gx2 * G, gy2 * G],
                           ["stroke", ["width", 0.254], ["type", "dash"]], ["fill", ["type", "none"]],
                           ["uuid", uid()]])
        self.text(title, gx1 + 1, gy1 + 1, size=2.0, bold=True)

    # ---------- simbol ----------
    def place(self, ref, lib_id, value, fp, gx, gy, pins, unit=1, rot=0):
        lib, name = lib_id.split(":")
        flat = get_flat(lib, name)
        if lib_id not in self.libsyms:
            emb = copy.deepcopy(flat)
            emb[1] = Q(lib_id)
            self.libsyms[lib_id] = emb
        X, Y = gx * G, gy * G
        ca, sa = _COS[rot], _SIN[rot]

        def tr(x, y):  # koordinat pustaka (y ke atas) -> skematik (mm, y ke bawah)
            return X + (x * ca - y * sa), Y - (x * sa + y * ca)

        allp = [p for p in sym_pins(flat) if p["unit"] in (0, unit) and p["style"] in (0, 1)]
        assigned = {}
        for key, net in pins.items():
            hits = [p for p in allp if p["num"] == key] or [p for p in allp if p["name"] == key]
            if not hits:
                raise ValueError(f"{ref}: pin '{key}' tidak ada. Pin tersedia: "
                                 f"{[(p['num'], p['name']) for p in allp]}")
            for p in hits:
                assigned[p["num"]] = (p, net)
        missing = [(p["num"], p["name"]) for p in allp if p["num"] not in assigned]
        if missing:
            raise ValueError(f"{ref} unit {unit}: pin belum dihubungkan: {missing}")

        pts = []
        for pnum, (p, net) in assigned.items():
            px, py = tr(p["x"], p["y"])
            pts.append((px, py))
            d = OUTWARD[(p["rot"] + rot) % 360]
            self.pins[(ref, pnum)] = (round(px / G, 4), round(py / G, 4), d)
            self.pinname.setdefault((ref, p["name"]), []).append(pnum)
            if p["hidden"]:
                print(f"PERINGATAN: {ref} pin {pnum} tersembunyi")
            if net is NC:
                self.items.append(["no_connect", ["at", round(px, 4), round(py, 4)], ["uuid", uid()]])
            else:
                self.pinnet[(ref, pnum)] = net
                self.netpins.setdefault(net, []).append([ref, pnum])

        node = ["symbol", ["lib_id", Q(lib_id)], ["at", X, Y, rot], ["unit", unit],
                ["exclude_from_sim", "no"],
                ["in_bom", str(find(flat, "in_bom")[1]) if find(flat, "in_bom") else "yes"],
                ["on_board", str(find(flat, "on_board")[1]) if find(flat, "on_board") else "yes"],
                ["dnp", "no"], ["uuid", uid()]]

        # posisi teks Reference/Value
        custom = {}
        if rot in (90, 270):
            xs = {round(x, 3) for x, _ in pts}
            ys = {round(y, 3) for _, y in pts}
            if len(pts) == 2 and len(ys) == 1:      # jadi horizontal: teks di atas / bawah
                custom = {"Reference": (X, Y - 2.2, ["center"]), "Value": (X, Y + 2.2, ["center"])}
            elif len(pts) == 2 and len(xs) == 1:    # jadi vertikal: teks di kanan
                j = ["right"] if rot == 90 else ["left"]  # justify ikut terputar bersama simbol
                custom = {"Reference": (X + 1.8, Y - 0.8, j), "Value": (X + 1.8, Y + 0.8, j)}
            else:                                   # 3+ pin: teks di atas
                custom = {"Reference": (X, Y - 8.0, ["center"]), "Value": (X, Y - 6.0, ["center"])}

        override = {"Reference": ref, "Value": value}
        if fp is not None:
            override["Footprint"] = fp
        for prop in flat:
            if not (isinstance(prop, list) and prop[0] == "property"):
                continue
            k = str(prop[1])
            at = find(prop, "at")
            val = q(override[k]) if k in override else prop[2]
            rest = [x for x in prop[3:] if not (isinstance(x, list) and x[0] == "at")]
            if k in custom:
                cx, cy, just = custom[k]
                eff = ["effects", ["font", ["size", 1.27, 1.27]]]
                if just != ["center"]:  # rata tengah = tanpa justify
                    eff.append(["justify", *just])
                # sudut teks disimpan relatif terhadap rotasi simbol: 90 -> tampil horizontal
                node.append(["property", Q(k), val, ["at", round(cx, 4), round(cy, 4), 90], eff])
            else:
                px, py = tr(float(at[1]), float(at[2]))
                ang = (float(at[3]) if len(at) > 3 else 0) + rot
                ang = ang % 180
                node.append(["property", Q(k), val, ["at", round(px, 4), round(py, 4), ang], *rest])
        for p in allp:
            node.append(["pin", Q(p["num"]), ["uuid", uid()]])
        node.append(["instances", ["project", Q(PROJ),
                                   ["path", Q("/" + self.root), ["reference", Q(ref)], ["unit", unit]]]])
        self.items.append(node)
        if not ref.startswith("#"):
            self.footprints[ref] = fp

    # ---------- simpan ----------
    def _finish_wires(self):
        pinpts = {(round(x * G, 4), round(y * G, 4)) for (x, y, _) in self.pins.values()}
        lblpts = {(x, y) for _, x, y, _ in self.labels}
        segs = list(self.segs)
        changed = True
        while changed:
            changed = False
            ends = {p for s in segs for p in ((s[0], s[1]), (s[2], s[3]))} | pinpts | lblpts
            out = []
            for (x1, y1, x2, y2) in segs:
                cut = None
                for (px, py) in ends:
                    if x1 == x2 == px and min(y1, y2) < py < max(y1, y2):
                        cut = (px, py)
                    elif y1 == y2 == py and min(x1, x2) < px < max(x1, x2):
                        cut = (px, py)
                    if cut:
                        break
                if cut:
                    out += [(x1, y1, cut[0], cut[1]), (cut[0], cut[1], x2, y2)]
                    changed = True
                else:
                    out.append((x1, y1, x2, y2))
            segs = out
        count = {}
        for (x1, y1, x2, y2) in segs:
            for p in ((x1, y1), (x2, y2)):
                count[p] = count.get(p, 0) + 1
        for p in pinpts:
            if p in count:
                count[p] += 1
        items = []
        for (x1, y1, x2, y2) in segs:
            items.append(["wire", ["pts", ["xy", x1, y1], ["xy", x2, y2]],
                          ["stroke", ["width", 0], ["type", "default"]], ["uuid", uid()]])
        for (x, y), n in count.items():
            if n >= 3:
                items.append(["junction", ["at", x, y], ["diameter", 0], ["color", 0, 0, 0, 0],
                              ["uuid", uid()]])
        for net, x, y, d in self.labels:
            ang, just = LBL[d]
            items.append(["label", q(net), ["at", x, y, ang], ["fields_autoplaced", "yes"],
                          ["effects", ["font", ["size", 1.27, 1.27]], ["justify", *just]],
                          ["uuid", uid()]])
        return items

    def save(self, path, title, comment=""):
        doc = ["kicad_sch", ["version", 20250114], ["generator", Q("eeschema")],
               ["generator_version", Q("9.0")], ["uuid", Q(self.root)], ["paper", Q("A2")],
               ["title_block", ["title", q(title)], ["date", q("2026-12-03")], ["rev", q("1")],
                ["comment", 1, q(comment)]],
               ["lib_symbols", *self.libsyms.values()],
               *self.items, *self._finish_wires(),
               ["sheet_instances", ["path", Q("/"), ["page", Q("1")]]],
               ["embedded_fonts", "no"]]
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(fmt(doc) + "\n")


# =====================================================================
# Footprint proyek: ESP32 DevKit V1 30 pin
# =====================================================================
def esp32_footprint():
    pads = []
    for i in range(15):
        for col, base in ((0.0, 1), (25.4, 16)):
            n = base + i
            shape = "rect" if n == 1 else "circle"
            pads.append(f'\t(pad "{n}" thru_hole {shape} (at {num(col)} {num(i * G)}) (size 1.7 1.7) '
                        f'(drill 1) (layers "*.Cu" "*.Mask") (uuid "{uuid.uuid4()}"))')
    body = "\n".join(pads)
    return f'''(footprint "ESP32_DevKit_V1_30pin"
	(version 20240108)
	(generator "pcbnew")
	(generator_version "8.0")
	(layer "F.Cu")
	(descr "ESP32 DevKit V1 30 pin, 2x15 header, jarak baris 25.4 mm. UKUR board-mu sebelum cetak PCB.")
	(tags "ESP32 DevKit")
	(property "Reference" "REF**" (at 12.7 -9.5 0) (layer "F.SilkS") (uuid "{uuid.uuid4()}")
		(effects (font (size 1 1) (thickness 0.15))))
	(property "Value" "ESP32_DevKit_V1_30pin" (at 12.7 41 0) (layer "F.Fab") (uuid "{uuid.uuid4()}")
		(effects (font (size 1 1) (thickness 0.15))))
	(attr through_hole)
	(fp_rect (start -1.45 -8) (end 26.85 43.5) (stroke (width 0.12) (type solid)) (fill none) (layer "F.SilkS") (uuid "{uuid.uuid4()}"))
	(fp_rect (start -1.7 -8.25) (end 27.1 43.75) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd") (uuid "{uuid.uuid4()}"))
	(fp_text user "ANTENA" (at 12.7 -5 0) (layer "F.SilkS") (uuid "{uuid.uuid4()}")
		(effects (font (size 1 1) (thickness 0.15))))
	(fp_text user "USB" (at 12.7 41 0) (layer "F.SilkS") (uuid "{uuid.uuid4()}")
		(effects (font (size 1 1) (thickness 0.15))))
{body}
)
'''



def write_project():
    os.makedirs(os.path.join(OUT, f"{PROJ}.pretty"), exist_ok=True)
    with open(os.path.join(OUT, f"{PROJ}.pretty", "ESP32_DevKit_V1_30pin.kicad_mod"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(esp32_footprint())
    lib = ["kicad_symbol_lib", ["version", 20241209], ["generator", Q("kicad_symbol_editor")],
           ["generator_version", Q("9.0")], *CUSTOM]
    with open(os.path.join(OUT, f"{PROJ}.kicad_sym"), "w", encoding="utf-8", newline="\n") as f:
        f.write(fmt(lib) + "\n")
    with open(os.path.join(OUT, "sym-lib-table"), "w", encoding="utf-8", newline="\n") as f:
        f.write('(sym_lib_table\n  (version 7)\n  (lib (name "boost_fuzzy")(type "KiCad")'
                '(uri "${KIPRJMOD}/boost_fuzzy.kicad_sym")(options "")(descr "Simbol proyek"))\n)\n')
    with open(os.path.join(OUT, "fp-lib-table"), "w", encoding="utf-8", newline="\n") as f:
        f.write('(fp_lib_table\n  (version 7)\n  (lib (name "boost_fuzzy")(type "KiCad")'
                '(uri "${KIPRJMOD}/boost_fuzzy.pretty")(options "")(descr "Footprint proyek"))\n)\n')
    pro = os.path.join(OUT, f"{PROJ}.kicad_pro")
    if not os.path.exists(pro):
        with open(pro, "w", encoding="utf-8") as f:
            json.dump({"meta": {"filename": f"{PROJ}.kicad_pro", "version": 1}}, f, indent=2)


if __name__ == "__main__":
    import circuit  # isi rangkaian ada di circuit.py
    write_project()
    sch = circuit.build()
    sch.save(os.path.join(OUT, f"{PROJ}.kicad_sch"), circuit.TITLE, circuit.COMMENT)
    with open(os.path.join(os.path.dirname(__file__), "expected_nets.json"), "w") as f:
        json.dump({"nets": sch.netpins, "footprints": sch.footprints}, f, indent=1)
    print(f"OK: {len(sch.netpins)} net, {len(sch.footprints)} komponen")
