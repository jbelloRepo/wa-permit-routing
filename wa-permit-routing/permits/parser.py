"""
Permit text -> legs, Washington wording.

A leg = drive on ROAD in DIR, optionally starting at a milepost, until END:
  END = exit number | milepost | junction with another road | destination

Road names come out in the same format as the database: I-5, US-2, SR 20.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

ABBREV = [
    (r"\bNORTHBOUND\b|\bNB\b", "N"),
    (r"\bSOUTHBOUND\b|\bSB\b", "S"),
    (r"\bEASTBOUND\b|\bEB\b", "E"),
    (r"\bWESTBOUND\b|\bWB\b", "W"),
    (r"\bMILE ?POST\b|\bM\.P\.?|\bMILE MARKER\b|\bMM\b", "MP"),
    (r"\bINTERSTATE\b", "I"),
    (r"\bSTATE ROUTE\b|\bSTATE HWY\b|\bSTATE HIGHWAY\b", "SR"),
    (r"\bDEST(INATION)?\b", "DEST"),
    (r"\bTHRU\b|\bTHROUGH\b|\bUNTIL\b", "TO"),
]
ROUTE = re.compile(r"^(I|US|SR|WA)[\s-]*(\d+)\b")
RULES = [
    ("EXIT", re.compile(r"^EXIT[\s#-]*(\d+)(?:-?([A-Z]))?\b")),
    ("MP", re.compile(r"^MP[\s#-]*(\d+(?:\.\d+)?)")),
    ("ROUTE", ROUTE),
    ("DIR", re.compile(r"^(N|S|E|W)\b")),
    ("TO", re.compile(r"^TO\b")),
    ("FROM", re.compile(r"^(FROM|AT)\b")),
    ("DEST", re.compile(r"^DEST\b")),
    ("SKIP", re.compile(r"^(ON|ONTO|RIGHT|LEFT|R|L|RAMP|THEN|AND|CONTINUE|TAKE)\b")),
]


def road_name(prefix: str, num: str) -> str:
    n = str(int(num))
    return {"I": f"I-{n}", "US": f"US-{n}"}.get(prefix, f"SR {n}")  # SR and WA -> SR n


@dataclass
class Leg:
    road: str
    dir: str | None = None
    start_mp: float | None = None
    end: dict | None = None       # {"kind": "exit"|"mp"|"junction"|"dest", ...}
    text: str = ""


@dataclass
class Parsed:
    legs: list[Leg] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    unparsed: list[str] = field(default_factory=list)


def normalize(s: str) -> str:
    s = " " + s.upper().replace(",", " ").replace(":", " ") + " "
    for pat, rep in ABBREV:
        s = re.sub(pat, rep, s)
    return re.sub(r"\s+", " ", s).strip()


def tokenize(seg: str):
    toks, unknown = [], []
    s = seg
    while s:
        s = s.lstrip()
        if not s:
            break
        for kind, rx in RULES:
            m = rx.match(s)
            if m:
                if kind == "ROUTE":
                    toks.append(("ROUTE", road_name(m[1], m[2])))
                elif kind == "EXIT":
                    toks.append(("EXIT", m[1] + (m[2] or "")))
                elif kind == "MP":
                    toks.append(("MP", float(m[1])))
                elif kind == "DIR":
                    toks.append(("DIR", m[1]))
                elif kind != "SKIP":
                    toks.append((kind, None))
                s = s[m.end():]
                break
        else:
            w = s.split(" ", 1)[0]
            unknown.append(w)
            s = s[len(w):]
    return toks, unknown


def build_legs(toks, seg: str) -> list[Leg]:
    legs: list[Leg] = []
    cur: Leg | None = None
    awaiting = False   # saw TO
    from_mp = False    # saw FROM/AT
    for i, (kind, val) in enumerate(toks):
        if kind == "ROUTE":
            if cur and awaiting:                         # "US-2 TO SR 20": junction
                cur.end = {"kind": "junction", "road": val}
                legs.append(cur)
                cur, awaiting = Leg(val, text=seg), False
                continue
            if cur:
                legs.append(cur)
            cur, awaiting = Leg(val, text=seg), False
        elif kind == "DIR" and cur and not cur.dir:
            cur.dir = val
        elif kind == "FROM":
            from_mp = True
        elif kind == "TO":
            awaiting = cur is not None
        elif kind == "MP" and cur:
            if awaiting:
                cur.end = {"kind": "mp", "mp": val}
                legs.append(cur)
                cur, awaiting = None, False
            elif from_mp or cur.start_mp is None:
                cur.start_mp, from_mp = val, False
        elif kind == "EXIT" and cur and awaiting:
            cur.end = {"kind": "exit", "exit": val}
            legs.append(cur)
            cur, awaiting = None, False
        elif kind == "DEST" and cur and awaiting:
            cur.end = {"kind": "dest"}
            legs.append(cur)
            cur, awaiting = None, False
    if cur:
        legs.append(cur)
    return legs


def merge(legs: list[Leg]) -> list[Leg]:
    """'I-90 E (no end)' followed by 'I-90 E to Exit 109' -> one leg."""
    out: list[Leg] = []
    for leg in legs:
        prev = out[-1] if out else None
        if prev and prev.end is None and prev.road == leg.road:
            leg.dir = leg.dir or prev.dir
            leg.start_mp = leg.start_mp if leg.start_mp is not None else prev.start_mp
            out[-1] = leg
        else:
            out.append(leg)
    return out


def parse(text: str) -> Parsed:
    p = Parsed()
    for raw in re.split(r"\.(?!\d)|;|\n", text):
        seg = normalize(raw)
        if not seg:
            continue
        toks, unknown = tokenize(seg)
        if unknown:
            p.unknown.extend(unknown)
        legs = build_legs(toks, seg)
        if not legs:
            p.unparsed.append(seg)
        p.legs.extend(legs)
    p.legs = merge(p.legs)
    return p
