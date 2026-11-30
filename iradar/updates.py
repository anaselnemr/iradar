"""The updates on one change page: numbered, merged and placed.

A change stores FACTS (edits.py) - the smallest exact statements, good for
grouping one edit across hundreds of pages and useless for reading one page:
change 30950 carries 21 facts for what a person sees as two edits ("Smart TV"
replaced a category; five webinars lost their dates). The same line shows up
in the category grid, the full list and a hidden pop-up, and every piece of a
webinar card (date, time, time zone) is its own line.

This module turns one change into the list a reviewer reads:

  * library items first - an item replaced in place (one gone, one come, in
    the same list) is ONE update, and items changed the same way (five dates
    emptied) are one update with five members;
  * text lines that only restate an item (its title, a piece of its date, a
    run of its words) belong to that item;
  * a line left over in a run of changed lines where everything else
    belongs to one update belongs to it too ("On-demand" where a date went);
  * whatever is still left is grouped by run (the changed lines between two
    unchanged ones: one place on the page, one update), and identical
    leftovers in several places are one update, "in 6 places".

Each update is then PLACED on the two screenshots from textpos.json.gz (the
capture's record of where every line of text sat, from 29 Nov 2026): removed
things on BEFORE, added on AFTER, changed on both. A side whose capture
predates the record is placed "about here" from the unchanged lines around
it, when the other side has positions. Something with no box on the page is
said plainly: hidden in a closed tab or pop-up, off-screen in a carousel, or
page data that is never drawn.

Fact keys are rebuilt exactly as edits.facts() writes them, so an update
approved with an ES-wide edit can be marked done.
"""
import gzip
import json
import re
from collections import Counter
from pathlib import Path

import compare

_WORD = re.compile(r"[0-9a-z]+")
FIELD_NAMES = {"meta": "details", "type": "type", "group": "group",
               "tags": "tags", "icon": "icon", "img": "image", "desc": "description"}
CROP_W, CROP_H = 760, 250      # page CSS px around a pinned update (two sides)
CROP_W1, CROP_H1 = 1160, 300   # ... when only one side has a picture
MAP_W, MAP_H = 96, 300         # the page strip: at most this wide / tall (px)


def _norm(s):
    return compare.strip_marks(str(s or "")).casefold()


def _words(s):
    return _WORD.findall(_norm(s))


def _grams(words, k=3):
    return {tuple(words[i:i + k]) for i in range(len(words) - k + 1)}


def _sq(s):
    """The text with every space gone: "<br/> Founded" and "<br/>Founded"
    are the same thing on the page."""
    return re.sub(r"\s+", "", str(s or ""))


def _q(s, n=110):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


# ---------------------------------------------------------------- positions
def load_pos(snap_dir):
    """The capture's text positions, or None for a capture made before they
    were recorded. Adds the screenshot's own height in page px ("ih"): the
    picture is what the % coordinates are drawn on, whatever its scale."""
    if not snap_dir:
        return None
    p = Path(snap_dir) / "textpos.json.gz"
    if not p.exists():
        return None
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            tp = json.load(f)
        pw, ph = float(tp["pw"]), float(tp["ph"])
    except Exception:
        return None
    ih = ph
    try:
        import db
        from PIL import Image
        with Image.open(db.shot_path(snap_dir)) as im:
            iw, ihp = im.size
        if iw:
            ih = ihp * pw / iw
    except Exception:
        pass
    tp["ih"] = ih
    tp["_n"] = [_norm(e[0]) for e in tp.get("e", [])]
    return tp


def _find(tp, s):
    """Every box whose text is this line (or, for a long line the record cut
    at 160 characters, starts it)."""
    n = _norm(s)
    if not n:
        return []
    hits = [e for e, t in zip(tp["e"], tp["_n"]) if t == n]
    if not hits and len(n) >= 14:
        hits = [e for e, t in zip(tp["e"], tp["_n"])
                if len(t) >= 14 and (t.startswith(n[:150]) or n.startswith(t))]
    return hits


def _heading(tp, y):
    best = None
    for t, _lvl, hy in tp.get("h", []):
        if hy <= y + 4 and (best is None or hy >= best[1]):
            best = (t, hy)
    return best[0] if best else ""


# ---------------------------------------------------------------- building
class _U(dict):
    __getattr__ = dict.get


def _new(kind, verb, section="", **kw):
    u = _U(kind=kind, verb=verb, section=section, keys=[], lines=[],
           find={"old": [], "new": []}, fields=[], members=[], places=1,
           titles=set(), hunks=set(), order=10 ** 9)
    u.update(kw)
    return u


def build(old_dir, new_dir, change, settings=None, labels=None, text_hunks=None):
    """The numbered updates of one change. `text_hunks` is
    compare.text_diff's hunk list when the caller already has it."""
    settings = settings or {}
    if labels is None:
        import edits
        labels = edits._labels()
    ign = (settings.get("ignore_patterns") or "").splitlines()
    ups = []
    try:
        det = compare.library_diff_detail(old_dir, new_dir)
    except Exception:
        det = {}

    for cat, d in sorted(det.items()):
        name = labels.get(cat, cat.replace("_", " ").capitalize())
        gone = {compare._item_id(it)[0]: it for it in d["removed"]}
        came = {compare._item_id(it)[0]: it for it in d["added"]}
        for t in sorted(set(gone) & set(came)):
            it = came[t]
            ups.append(_new("item", "link changed", name, title=it.get("title"),
                            url=it.get("url"), titles={t},
                            keys=["r|%s|%s|%s" % (cat, t, compare._item_id(it)[1])],
                            find={"old": [gone[t].get("title")], "new": [it.get("title")]}))
        only_gone = {t: it for t, it in gone.items() if t not in came}
        only_came = {t: it for t, it in came.items() if t not in gone}

        def key(verb, t, it):
            return "%s|%s|%s|%s" % (verb[0], cat, t, compare._item_id(it)[1])
        if len(only_gone) == 1 and len(only_came) == 1:
            (tg, a), = only_gone.items()
            (tc, b), = only_came.items()
            ups.append(_new("item", "replaced", name, old=a.get("title"),
                            title=b.get("title"), url=b.get("url"), titles={tg, tc},
                            keys=[key("removed", tg, a), key("added", tc, b)],
                            find={"old": [a.get("title")], "new": [b.get("title")]}))
        else:
            for verb, items in (("added", only_came), ("removed", only_gone)):
                for t, it in sorted(items.items()):
                    side = "new" if verb == "added" else "old"
                    ups.append(_new("item", verb, name, title=it.get("title"),
                                    url=it.get("url"), titles={t}, keys=[key(verb, t, it)],
                                    vals=[str(v) for k, v in it.items()
                                          if k not in ("title", "url", "img", "exact")],
                                    find={"old": [], "new": [], side: [it.get("title")]}))
        groups = {}
        for it in d["changed"]:
            if cat == "price":
                f = it["fields"][0]
                ups.append(_new("price", "changed", name, title="Price",
                                fields=[(name, f[1], f[2])], keys=["c|price"]))
                continue
            sig = tuple((f[0], str(f[2])) for f in it["fields"])
            groups.setdefault(sig, []).append(it)
        for sig, items in groups.items():
            fnames = sorted({f[0] for f in sig})
            olds = [str(f[1]) for it in items for f in it["fields"]]
            news = [str(f[2]) for it in items for f in it["fields"]]
            how = ("removed" if not any(news) else "added" if not any(olds)
                   else "changed")
            u = _new("item", "changed", name, title=items[0].get("title"), how=how,
                     url=items[0].get("url"), what=", ".join(
                         FIELD_NAMES.get(f, f.replace("_", " ")) for f in fnames))
            for it in items:
                t = compare.strip_marks(str(it.get("title", ""))).lower()
                u["titles"].add(t)
                u["members"].append((it.get("title"), it.get("url"), it["fields"]))
                u["keys"].append("c|%s|%s|%s" % (cat, t, json.dumps(
                    [(f[0], str(f[2])[:200]) for f in it["fields"]], ensure_ascii=False)))
                u["find"]["old"].append(it.get("title"))
                u["find"]["new"].append(it.get("title"))
            u["places"] = len(items)
            ups.append(u)

    # ---- text lines: attach what restates an item, group the rest by hunk
    if change["text_changed"]:
        a = Counter(compare._load_text_lines(old_dir, ign))
        b = Counter(compare._load_text_lines(new_dir, ign))
        gone, came = a - b, b - a
        if text_hunks is None:
            _c, _a, _r, text_hunks = compare.text_diff(old_dir, new_dir, ign)
        # Ownership is per OCCURRENCE: "On-demand" arriving on two cards is
        # two lines with two owners, not one string with one.
        cache = {}

        def own0(x):
            if x not in cache:
                tag, l = x
                pool = gone if tag == "-" else came
                cache[x] = _owner_of(l, ups) if l in pool else None
            return cache[x]
        # runs: the changed lines between two unchanged ones - one spot on
        # the page (a webinar card's date, time and new label)
        runs, run_at = [], {}
        for h in text_hunks:
            hl, i = h["lines"], 0
            while i < len(hl):
                if hl[i][0] != " ":
                    j = i
                    while j + 1 < len(hl) and hl[j + 1][0] != " ":
                        j += 1
                    for k in range(i, j + 1):
                        run_at[(id(hl), k)] = len(runs)
                    runs.append((hl, i, j))
                    i = j + 1
                else:
                    i += 1
        occ = {}                        # (run, index in hunk) -> update
        for rn, (hl, i0, i1) in enumerate(runs):
            for k in range(i0, i1 + 1):
                u = own0(hl[k])
                if u is not None:
                    occ[(rn, k)] = u
        # inside a run, a line no item claims belongs to the item above it
        # (a card reads title, then its details), or failing that below it
        for rn, (hl, i0, i1) in enumerate(runs):
            owned = [k for k in range(i0, i1 + 1) if (rn, k) in occ]
            if not owned:
                continue
            for k in range(i0, i1 + 1):
                if (rn, k) not in occ:
                    prev = [o for o in owned if o < k]
                    src = prev[-1] if prev else owned[0]
                    occ[(rn, k)] = occ[(rn, src)]
        # a run nobody claims, right under an item - its unchanged title or
        # one of its changed lines at most three lines up - is that item's
        title_of = {}
        for u in ups:
            if u["kind"] in ("item", "price"):
                for t in u["titles"]:
                    title_of.setdefault(_norm(t), u)
        for _pass in range(2):
            for rn, (hl, i0, i1) in enumerate(runs):
                if any((rn, k) in occ for k in range(i0, i1 + 1)):
                    continue
                u = None
                for j in range(i0 - 1, max(-1, i0 - 4), -1):
                    if hl[j][0] != " ":
                        u = occ.get((run_at.get((id(hl), j)), j))
                        break
                    u = title_of.get(_norm(hl[j][1]))
                    if u is not None:
                        break
                # or a short detail one line ABOVE an item's changed lines:
                # a card that reads date, title, label (a sticky bar's copy
                # of the event) keeps its date with the label that changed
                if u is None and i1 - i0 < 3 and all(len(hl[k][1]) <= 80 for k in range(i0, i1 + 1)):
                    for j in range(i1 + 1, min(len(hl), i1 + 3)):
                        if hl[j][0] != " ":
                            u = occ.get((run_at.get((id(hl), j)), j))
                            break
                if u is not None:
                    for k in range(i0, i1 + 1):
                        occ[(rn, k)] = u
        for (rn, k), u in sorted(occ.items(), key=lambda x: x[0]):
            x = runs[rn][0][k]
            if x not in u["lines"]:
                u["lines"].append(x)
        # leftovers, one update per run, identical ones merged
        by_sig = {}
        for rn, (hl, i0, i1) in enumerate(runs):
            rest = tuple(hl[k] for k in range(i0, i1 + 1) if (rn, k) not in occ)
            if not rest:
                continue
            if rest in by_sig:
                by_sig[rest]["places"] += 1
                by_sig[rest]["hunks"].add(rn)
                continue
            rm = [l for t, l in rest if t == "-"]
            ad = [l for t, l in rest if t == "+"]
            verb = "changed" if rm and ad else ("removed" if rm else "added")
            # the same block in two places that differs by a line or two (a
            # product table shown twice, one row more in one of them) is
            # still one update to read, not two rows that look identical
            twin = next((v for k, v in by_sig.items()
                         if k[:1] == rest[:1] and v["verb"] == verb
                         and len(set(k) & set(rest)) >= 0.8 * len(set(k) | set(rest))), None)
            if twin is not None:
                twin["places"] += 1
                twin["hunks"].add(rn)
                twin["keys"] += [x for x in ["t-|" + l[:300] for l in rm] + ["t+|" + l[:300] for l in ad]
                                 if x not in twin["keys"]]
                continue
            u = _new("text", verb, lines=list(rest), hunks={rn},
                     find={"old": rm[:6], "new": ad[:6]},
                     keys=["t-|" + l[:300] for l in rm] + ["t+|" + l[:300] for l in ad])
            by_sig[rest] = u
            ups.append(u)
        for u in ups:
            if u["kind"] != "text":
                u["keys"] += ["t%s|%s" % (t, l[:300]) for t, l in u["lines"]]
    # whole components and the per-page signals, as edits.facts() names them
    have = {k for u in ups for k in u["keys"]}
    for part in (change["summary"] or "").split(" · "):
        p = part.strip()
        low = p.lower()
        if p and low.endswith((" added", " removed", " emptied", " filled")) \
                and "(" not in p and ("s|" + low) not in have:
            nm = p.rsplit(" ", 1)[0]
            verb = low.rsplit(" ", 1)[1]
            m = re.match(r"(?i)section\s+['‘“](.+?)['’”]$", nm)
            look = nm
            if m:
                look = m.group(1)
                nm = "“%s%s” section" % (look[:1].upper(), look[1:])
            side = "old" if verb in ("removed", "emptied") else "new"
            ups.append(_new("component", verb, title=nm, keys=["s|" + low],
                            find={"old": [], "new": [], side: [look]}))
    uid = change["url_id"]
    if change["images_changed"]:
        ups.append(_new("images", "changed", title="Images", keys=["i|%s" % uid],
                        added=change["images_added"] or 0,
                        removed=change["images_removed"] or 0))
    if change["visual_changed"] and not ups:
        ups.append(_new("layout", "changed", title="Layout", keys=["v|%s" % uid]))
    if not ups:
        ups.append(_new("other", "changed", title=change["summary"] or "changed",
                        keys=["x|%s" % uid]))
    # a change only in spacing ("<br/> Founded" -> "<br/>Founded") draws
    # nothing different on the page: it is listed, said so, and not pictured
    for u in ups:
        if u["verb"] != "changed" or u["kind"] not in ("item", "text", "price"):
            continue
        pairs = [(f[1], f[2]) for _t, _u, fs in (u["members"] or []) for f in fs] + \
                [(f[1], f[2]) for f in (u["fields"] or [])]
        rm = Counter(_sq(l) for t, l in u["lines"] if t == "-")
        ad = Counter(_sq(l) for t, l in u["lines"] if t == "+")
        if (pairs or rm) and rm == ad and all(_sq(o) == _sq(n) for o, n in pairs):
            u["invisible"] = True
    # the lines that went or came WITH an item but are not its title (the
    # date and time dropped off a webinar card) are shown, not swallowed. A
    # linked card added or swapped brings its own blurb - that is the card,
    # not news, so only label-like items (no link of their own) list them
    for u in ups:
        if u["kind"] == "item" and not u["members"] and not u.get("url") \
                and u["verb"] not in ("added", "removed"):
            named = {_norm(t) for t in [u.get("old"), u.get("title")] + list(u["titles"]) if t}
            u["extra"] = [x for x in u["lines"] if _norm(x[1]) not in named]
    # page order: where each update's text sits in the page's own text, so
    # the list reads top to bottom whether or not a picture could be found
    idx_new, idx_old = {}, {}
    for i, l in enumerate(compare._load_text_lines(new_dir, ign)):
        idx_new.setdefault(_norm(l), i)
    for i, l in enumerate(compare._load_text_lines(old_dir, ign)):
        idx_old.setdefault(_norm(l), i)
    for u in ups:
        cand = [idx_new.get(_norm(x)) for x in u["find"]["new"]] + \
               [idx_old.get(_norm(x)) for x in u["find"]["old"]] + \
               [idx_old.get(_norm(l)) if t == "-" else idx_new.get(_norm(l))
                for t, l in u["lines"]]
        cand = [c for c in cand if c is not None]
        if cand:
            u["order"] = min(cand)
    return ups


def _owner_of(line, ups):
    """The library update a text line only restates, if any - the most
    specific match wins: the item's exact title, then a line holding a title
    (the longest), then a piece of a changed value ("09:00" of a date), and
    only then a shared run of three words - and that only when one update
    shares the most. Two webinar titles both ending "OktoberTech Silicon
    Valley 2026" must not hand one's title line to the other."""
    n = _norm(line)
    if not n:
        return None
    w = _words(line)
    lib = [u for u in ups if u["kind"] in ("item", "price")]
    for u in lib:
        if n in u["titles"]:
            return u
    holds = [(len(t), u) for u in lib for t in u["titles"] if t and len(t) >= 6 and t in n]
    if holds:
        return max(holds, key=lambda x: x[0])[1]
    if w:
        part = []
        for u in lib:
            fields = [f for _t, _u, fs in (u["members"] or []) for f in fs] + list(u["fields"])
            fields += [("", v, "") for v in (u.get("vals") or [])]
            for f in fields:
                vw = set(_words(f[1])) | set(_words(f[2]))
                if vw and set(w) <= vw:
                    part.append(u)
                    break
        if len(part) == 1:
            return part[0]
    g = _grams(w)
    if not g:
        return None
    score = []
    for u in lib:
        best = max((len(g & _grams(_words(t))) for t in u["titles"] if t), default=0)
        if best:
            score.append((best, u))
    if not score:
        return None
    score.sort(key=lambda x: -x[0])
    if len(score) > 1 and score[1][0] == score[0][0]:
        return None
    return score[0][1]


# ---------------------------------------------------------------- placing
def place(ups, old_dir, new_dir, change_accepted=(), fact_keys=None,
          text_hunks=None, ign=None):
    """Number the updates in page order and pin each on the screenshots.
    Returns (updates, maps) where maps = {"old": {...}, "new": {...}} for the
    page strip (None for a side without positions)."""
    tps = {"old": load_pos(old_dir), "new": load_pos(new_dir)}
    lines = {"old": None, "new": None}

    def has_text(side, s):
        if lines[side] is None:
            d = old_dir if side == "old" else new_dir
            lines[side] = {_norm(l) for l in compare._load_text_lines(d, ign)}
        return _norm(s) in lines[side]

    cache_old = []

    def old_lines():
        if not cache_old:
            cache_old.append(compare._load_text_lines(old_dir, ign))
        return cache_old[0]

    cache_cnt = []

    def counts():
        if not cache_cnt:
            cache_cnt.append((Counter(_norm(l) for l in old_lines()),
                              Counter(_norm(l) for l in compare._load_text_lines(new_dir, ign))))
        return cache_cnt[0]

    acc = set(change_accepted or ())
    fk = set(fact_keys) if fact_keys is not None else None
    for u in ups:
        u["pins"] = {"old": [], "new": []}
        u["where"] = {}
        if u.get("invisible"):
            u["where"] = {"old": "spacing", "new": "spacing"}
            keys = set(u["keys"]) if fk is None else set(u["keys"]) & fk
            u["done"] = bool(keys) and keys <= acc
            continue
        for side in ("old", "new"):
            tag = "-" if side == "old" else "+"
            lines_here = [l for t, l in u["lines"] if t == tag]
            titles = [x for x in u["find"][side] if x]
            # What gets OUTLINED is what changed. An item changed in place
            # keeps its title - the title only says which card it is - so
            # there the title is an anchor, and the changed lines are boxed.
            if u["kind"] == "item" and u["verb"] == "changed":
                vals = [str(f[2] if side == "new" else f[1])
                        for _t, _u, fs in (u["members"] or []) for f in fs
                        if f[0] not in ("img", "icon")]
                box_these = lines_here + [v for v in vals if v and len(v) <= 160]
                anchor_these = titles
            else:
                box_these, anchor_these = titles + lines_here, []
            if not box_these and not anchor_these:
                continue
            tp = tps[side]
            if tp is None:
                u["where"][side] = "unrecorded"
                continue
            # "On-demand" is on every webinar card; only the ones next to this
            # update's own spot are its own - its cards' titles and the
            # unchanged lines right around each changed line
            anchors = [h for t in anchor_these for h in _find(tp, t)]
            if text_hunks:
                anchors += _context_pins(u, text_hunks, tp, limit=40)
            boxes, hidden = [], False
            for x in box_these[:12]:
                hits = _find(tp, x)
                if not hits and has_text(side, x):
                    hidden = True
                if len(hits) > 1 and anchors:
                    hits = _nearest(hits, anchors)
                boxes += hits
            if not boxes and anchor_these:
                # nothing drawn changed (a date the page no longer shows):
                # the card itself is where it happened - outlined dashed,
                # because the card is not what changed
                boxes = [h for t in anchor_these for h in _find(tp, t)]
                u.setdefault("dash", set()).add(side)
            vis = [b for b in boxes if b[1] < tp["pw"] - 4 and b[1] + b[3] > 4]
            off = len(boxes) - len(vis)
            seen, uniq = set(), []
            for b in vis:
                k = (b[1], b[2], b[3], b[4])
                if k not in seen:
                    seen.add(k)
                    uniq.append(b)
            u["pins"][side] = uniq
            u["where"][side] = ("pinned" if uniq else "offscreen" if off
                                else "hidden" if hidden else "data")
        # a side captured before positions were kept: "about here", from the
        # unchanged lines around it on the side that has them
        for side, other in (("old", "new"), ("new", "old")):
            if u["where"].get(side) == "unrecorded" and tps[other] is not None \
                    and not u["pins"][other] and text_hunks \
                    and u["where"].get(other) in (None, "data"):
                near = _context_pins(u, text_hunks, tps[other])
                if near:
                    u["pins"][other] = near
                    u["where"][other] = "about"
                    u.setdefault("dash", set()).add(other)
        if not u["pins"]["old"] and not u["pins"]["new"] and tps["new"] is not None \
                and u["where"].get("old") == "unrecorded" and "new" not in u["where"]:
            gap = _gap_pin(u, old_lines(), tps["new"], counts())
            if gap:
                u["pins"]["new"] = [gap[0]]
                u["where"]["new"] = "about"
                u["order"] = gap[1]
                u["gap"] = (gap[0], gap[2])
        if u["kind"] == "component" and not u["pins"]["old"] and not u["pins"]["new"]:
            # a section placed nowhere: its name's first mention is the menu
            # at the top of the page, not where it sat - list it last
            u["order"] = 10 ** 9 - 1
        # page order: the pin if there is one, else where the text sits
        pin = (u["pins"]["new"] or u["pins"]["old"] or [None])[0]
        side = "new" if u["pins"]["new"] else "old"
        if pin:
            tp = tps[side]
            u["y"] = pin[2] / max(tp["ih"], 1)
            if not u["section"]:
                u["section"] = _heading(tp, pin[2])
        keys = set(u["keys"]) if fk is None else set(u["keys"]) & fk
        u["done"] = bool(keys) and keys <= acc
    top = max([u["order"] for u in ups if u["order"] < 10 ** 9] or [1])
    ups.sort(key=lambda u: u["order"] if u["order"] < 10 ** 9
             else (top * u["y"] if u.get("y") is not None else 10 ** 9))
    shots = {}

    def shot(side):
        if side not in shots:
            pw = (tps[side] or tps["old"] or tps["new"] or {}).get("pw")
            shots[side] = _shot_rows(old_dir if side == "old" else new_dir, pw)
        return shots[side]
    for i, u in enumerate(ups, 1):
        u["n"] = i
        u["crops"] = {s: _crop(u["pins"][s], tps[s], CROP_W1, CROP_H1)
                      for s in ("old", "new") if u["pins"][s]}
        for s in u.get("dash", ()):
            if s in u["crops"]:
                u["crops"][s]["found"] = True    # a landmark, not the change
        for s in ("old", "new"):
            if u["where"].get(s) == "about" and s in u["crops"]:
                u["crops"][s]["boxes"] = []
        if u["verb"] == "removed" and "old" in u["crops"] and u["where"].get("old") == "pinned":
            u["crops"]["old"]["gone"] = True
        if u.get("gap") and "old" not in u["crops"] and tps["old"] is None:
            band = _gap_band(u["gap"], shot("new"), shot("old"))
            if band:
                geo = shot("old")
                c = _crop([band], {"pw": geo["pw"], "ih": geo["ih"]}, CROP_W1, CROP_H1)
                if c:
                    c["gone"] = True
                    u["crops"]["old"] = c
        # lines that went with a change the AFTER shows (a webinar card's
        # date and time, dropped as its label became "On-demand"): struck
        # through on the BEFORE between the neighbours they sat between
        if "old" not in u["crops"] and not u.get("gap") and tps["old"] is None \
                and tps["new"] is not None and u["where"].get("new") == "pinned" \
                and any(t == "-" for t, _l in u["lines"]):
            g = _near_gap(u, old_lines(), tps["new"], counts(), u["pins"]["new"][:1])
            band = None
            if g:
                cols = (min(g[0][1], g[1][1]) - 8, max(g[0][1] + g[0][3], g[1][1] + g[1][3]) + 8)
                pw = tps["new"]["pw"]
                band = _gap_band(g, _shot_rows(new_dir, pw, cols), _shot_rows(old_dir, pw, cols))
            if band:
                geo = shot("old")
                c = _crop([band], {"pw": geo["pw"], "ih": geo["ih"]}, CROP_W1, CROP_H1)
                if c:
                    c["gone"] = True
                    u["crops"]["old"] = c
        # Before AND after, always: the side with no box of its own shows the
        # same spot, found on its picture by the rows the two share
        for side, other in (("old", "new"), ("new", "old")):
            if side in u["crops"] or other not in u["crops"]:
                continue
            # the thing itself sat in the same spot when it was replaced or
            # changed in place: outline it there too, dashed (found, not read)
            same = u["kind"] == "price" or u["verb"] in ("replaced", "link changed")
            m = _mirror(u["crops"][other], shot(other), shot(side), same)
            if m:
                u["crops"][side] = m
    # the numbered dots, for the page strip and the full screenshots: from the
    # boxes where positions were recorded, else from the matched window
    maps = {}
    for side in ("old", "new"):
        tp = tps[side]
        geo = tp or shot(side)
        if not geo:
            maps[side] = None
            continue
        pw, ih = float(geo["pw"]), float(geo["ih"])
        # as tall as the list beside it, within limits: no blank gap
        cap = max(150, min(MAP_H, 40 * len(ups) + 40))
        w = min(MAP_W, cap * pw / max(ih, 1))
        dots = []
        for u in ups:
            spots = list(u["pins"][side][:6]) if tp else []
            if not spots and side in u["crops"]:
                cx, cy, cw, ch = u["crops"][side]["win"]
                spots = [[None, cx + cw / 2, cy + ch * 0.45, 0, 0]]
            mine = []
            for b in spots:
                # one dot per spot: a price and its volume price, side by
                # side, are one place on a strip this small. Kept inside the
                # picture's edges so a dot never hangs off it.
                x = min(max(100.0 * (b[1] + b[3] / 2) / pw, 3), 97)
                y = min(max(100.0 * (b[2] + b[4] / 2) / ih, 0.6), 99.4)
                if any(abs(y - d["y"]) < 4 and abs(x - d["x"]) < 30 for d in mine):
                    continue
                mine.append({"n": u["n"], "x": x, "y": y,
                             "about": u["where"].get(side) == "about"
                             or (not tp and side in u["crops"])})
                if len(mine) == 3:
                    break
            dots += mine
        maps[side] = {"w": round(w), "h": round(w * ih / pw), "dots": dots}
    return ups, maps


def _gap_pin(u, lines, tp, counts):
    """Where a removed thing sat, from the old text: the nearest line above it
    and below it that are each on the new page exactly once. When the two now
    sit together, the gap between them is where it was.

    A name can be in the old text more than once - "Design resources" is in
    the page's own menu at the top AND heads the section further down. The
    mention followed by the longest run of lines that are gone from the new
    page is the thing itself; the menu entry is followed by the next menu
    entry. A whole SECTION is only placed where such a run exists: its name
    alone in the menu is not where it was. Returns (box above, line index,
    box below) or None."""
    mine = {_norm(x) for x in u["find"]["old"] if x}
    mine |= {_norm(l) for t, l in u["lines"] if t == "-"}
    mine.discard("")
    if not mine:
        return None
    nl = [_norm(x) for x in lines]
    occ = [i for i, x in enumerate(nl) if x in mine]

    c_old, c_new = counts

    def gone_after(i):
        # lines with fewer copies on the new page than on the old one
        n = 0
        for j in range(i + 1, min(len(nl), i + 400)):
            if nl[j] not in mine and c_old[nl[j]] <= c_new[nl[j]]:
                break
            n += 1
        return n

    def one(j):
        if nl[j] in mine or not nl[j]:
            return None
        h = _find(tp, lines[j])
        return h[0] if len(h) == 1 else None
    need = 2 if u["kind"] == "component" else 0
    for i0 in sorted(occ, key=lambda i: (-gone_after(i), i))[:6]:
        if gone_after(i0) < need:
            continue
        a = next((h for h in (one(j) for j in range(i0 - 1, max(-1, i0 - 16), -1)) if h), None)
        b = next((h for h in (one(j) for j in range(i0 + 1, min(len(lines), i0 + 400))) if h), None)
        if a and b and 0 <= b[2] - a[2] <= 500:
            return a, i0, b
    return None


def _near_gap(u, lines, tp, counts, pins):
    """Like _gap_pin, for lines that went WITH something the AFTER shows (the
    date and time of a card whose label changed): the neighbours above and
    below them are taken next to that pin, not required to be unique - a
    card's title is also the page's heading. Returns (above, below) or None."""
    mine = {_norm(l) for t, l in u["lines"] if t == "-"}
    mine.discard("")
    if not mine or not pins:
        return None
    nl = [_norm(x) for x in lines]
    c_old, c_new = counts

    def gone_after(i):
        n = 0
        for j in range(i, min(len(nl), i + 40)):
            if nl[j] not in mine and c_old[nl[j]] <= c_new[nl[j]]:
                break
            n += 1
        return n

    def near(j):
        if nl[j] in mine or not nl[j]:
            return None
        h = _find(tp, lines[j])
        return _nearest(h, pins)[0] if h else None
    py = pins[0][2]
    occ = [i for i, x in enumerate(nl) if x in mine]
    for i0 in sorted(occ, key=lambda i: (-gone_after(i), i))[:4]:
        i1 = i0 + max(gone_after(i0), 1)
        a = next((h for h in (near(j) for j in range(i0 - 1, max(-1, i0 - 6), -1)) if h), None)
        b = next((h for h in (near(j) for j in range(i1, min(len(lines), i1 + 6))) if h), None)
        if a and b and a[2] <= b[2] and abs(a[2] - py) < 400 and abs(b[2] - py) < 400:
            return a, b
    return None


def _offset(src, dst, y0, y1):
    """How far rows y0..y1 (page px) of one capture moved on the other: the
    offset most of their distinctive rows agree on, or None."""
    votes, rows = Counter(), 0
    for y in range(max(0, int(y0 * src["s"])), min(len(src["sigs"]), int(y1 * src["s"]))):
        hits = dst["index"].get(src["sigs"][y])
        if not hits or len(src["index"].get(src["sigs"][y], ())) > 2 or len(hits) > 2:
            continue
        rows += 1
        for yd in hits:
            votes[yd - y] += 1
    if not votes:
        return None
    off, n = votes.most_common(1)[0]
    if n < max(6, 0.5 * rows):
        return None
    return off / dst["s"]


def _gap_band(gap, new_rows, old_rows):
    """Where a removed thing sat on a BEFORE picture that has no positions:
    the line above it and the line below it are found on the AFTER, each is
    followed back to the BEFORE by its own pixel rows, and what lies between
    them there is what went. Only for things stacked one under another (a
    list, a block): when the neighbours sit side by side - a grid, a line of
    tags - the band would cover what stayed, so nothing is marked."""
    if not new_rows or not old_rows:
        return None
    a, b = gap
    ax0, ax1, bx0, bx1 = a[1], a[1] + a[3], b[1], b[1] + b[3]
    if b[2] < a[2] + a[4] - 2 or min(ax1, bx1) - max(ax0, bx0) < 0.3 * min(a[3], b[3]):
        return None
    da = _offset(new_rows, old_rows, a[2] - 120, a[2] + a[4])
    db = _offset(new_rows, old_rows, b[2], b[2] + b[4] + 120)
    if da is None or db is None or db - da < 10:
        return None
    top, bot = a[2] + a[4] + da + 2, b[2] + db - 2
    if bot - top < 8 or bot - top > 1500:
        return None
    x0 = min(ax0, bx0)
    return [None, x0, top, max(ax1, bx1) - x0, bot - top]


def _nearest(hits, anchors):
    """Of several boxes with the same text, the one nearest each anchor."""
    def c(e):
        return (e[1] + e[3] / 2.0, e[2] + e[4] / 2.0)
    keep = []
    for a in anchors:
        ax, ay = c(a)
        best = min(hits, key=lambda h: (c(h)[0] - ax) ** 2 + (c(h)[1] - ay) ** 2)
        if best not in keep:
            keep.append(best)
    return keep


def _context_pins(u, text_hunks, tp, limit=3):
    """Boxes of the unchanged lines right around each run of the update's
    lines: the nearest one above and the nearest one below that are on the
    page, taking the pair of boxes that sit closest together (a line like
    "Webinars" appears on every card; the two neighbours together say which
    card)."""
    mine = set(u["lines"])
    out = []
    for h in text_hunks:
        hl = h["lines"]
        runs, i = [], 0
        while i < len(hl):
            if hl[i][0] != " ":
                j = i
                while j + 1 < len(hl) and hl[j + 1][0] != " ":
                    j += 1
                if any(hl[k] in mine for k in range(i, j + 1)):
                    runs.append((i, j))
                i = j + 1
            else:
                i += 1

        def near(start, step):
            j = start
            for _k in range(4):
                if not 0 <= j < len(hl):
                    return []
                if hl[j][0] == " ":
                    hits = _find(tp, hl[j][1])
                    if hits:
                        return hits
                j += step
            return []
        for i0, i1 in runs:
            up, down = near(i0 - 1, -1), near(i1 + 1, 1)
            if up and down:
                best = min(((a, b) for a in up[:40] for b in down[:40]
                            if b[2] >= a[2] - 4),
                           key=lambda p: abs(p[1][2] - p[0][2]) + abs(p[1][1] - p[0][1]),
                           default=None)
                if best:
                    out.append(best[0])
            elif len(up) == 1 or len(down) == 1:
                out.append((up or down)[0])
            if len(out) >= limit:
                return out
    return out


def _crop(pins, tp, crop_w=CROP_W, crop_h=CROP_H):
    """The window of the page shown for one update: CROP_W x CROP_H page px
    around its first box (taller if the box is), every box of it inside
    outlined. In % of the screenshot, so the template only does CSS."""
    if not pins or not tp:
        return None
    pw, ih = float(tp["pw"]), float(tp["ih"])
    b = pins[0]
    cw = min(crop_w, pw)
    ch = min(max(crop_h, b[4] + 80), ih)
    cx = min(max(b[1] + b[3] / 2 - cw / 2, 0), max(pw - cw, 0))
    cy = min(max(b[2] - (ch - b[4]) * 0.45, 0), max(ih - ch, 0))
    # pieces side by side on one line ("Online", "Webinars", "On-demand")
    # are one outline, not three touching ones
    rects = sorted([[e[1], e[2], e[1] + e[3], e[2] + e[4]] for e in pins
                    if e[1] + e[3] > cx and e[1] < cx + cw
                    and e[2] + e[4] > cy and e[2] < cy + ch],
                   key=lambda r: (r[1], r[0]))
    merged = []
    for r in rects:
        m = merged[-1] if merged else None
        if m and -4 <= r[0] - m[2] <= 14 and min(r[3], m[3]) - max(r[1], m[1]) >= \
                0.5 * min(r[3] - r[1], m[3] - m[1]):
            m[0], m[1] = min(m[0], r[0]), min(m[1], r[1])
            m[2], m[3] = max(m[2], r[2]), max(m[3], r[3])
        else:
            merged.append(list(r))
    boxes = [{"l": 100 * (r[0] - cx - 4) / cw, "t": 100 * (r[1] - cy - 3) / ch,
              "w": 100 * (r[2] - r[0] + 8) / cw, "h": 100 * (r[3] - r[1] + 6) / ch}
             for r in merged]
    return _window(cx, cy, cw, ch, pw, ih, boxes)


def _window(cx, cy, cw, ch, pw, ih, boxes):
    return {"ratio": "%.0f / %.0f" % (cw, ch),
            "size": "%.3f%%" % (100 * pw / cw),
            "pos": "%.3f%% %.3f%%" % (100 * cx / max(pw - cw, 1) if pw > cw else 0,
                                      100 * cy / max(ih - ch, 1) if ih > ch else 0),
            "boxes": boxes, "win": (cx, cy, cw, ch), "pw": pw, "ih": ih}


# ---------------------------------------------------------------- the other side
def _shot_rows(snap_dir, pw, cols=None):
    """A screenshot as one coarse token per pixel row (compare's own row
    signature), for finding the same spot on the other capture. `cols` =
    (x0, x1) in page px reads one column only: in a two-column layout a card
    on the right that lost a line moves while the text beside it does not."""
    if not snap_dir or not pw:
        return None
    try:
        import db
        from PIL import Image
        with Image.open(db.shot_path(snap_dir)) as im:
            iw, ih = im.size
            if cols:
                k = iw / float(pw)
                x0 = max(0, int(cols[0] * k))
                x1 = min(iw, int(cols[1] * k))
                if x1 - x0 < 40:
                    return None
                sigs = compare._row_signatures(im.crop((x0, 0, x1, ih)))
            else:
                sigs = compare._row_signatures(im)
    except Exception:
        return None
    if not iw:
        return None
    index = {}
    for y, sg in enumerate(sigs):
        if len(set(sg)) > 1:               # a flat row (whitespace) says nothing
            index.setdefault(sg, []).append(y)
    return {"s": iw / float(pw), "pw": float(pw), "ih": ih * float(pw) / iw,
            "sigs": sigs, "index": index}


def _mirror(crop, src, dst, keep_boxes=False):
    """The same window on the other capture. Every distinctive pixel row in
    and around the window votes for where it sits on the other picture; the
    offset most rows agree on wins. Unchanged content around an update is
    exactly what is shared, so the window lands on the same place even when
    everything above it moved. A weak vote falls back to the same coordinates
    only when the two pages are the same height - otherwise no picture rather
    than a wrong one."""
    if not crop or not src or not dst:
        return None
    cx, cy, cw, ch = crop["win"]
    a = int(cy * src["s"])
    b = int((cy + ch) * src["s"])
    pad = int(ch * src["s"])
    votes, rows = Counter(), 0
    for y in range(max(0, a - pad), min(len(src["sigs"]), b + pad)):
        hits = dst["index"].get(src["sigs"][y])
        if not hits or len(src["index"].get(src["sigs"][y], ())) > 3:
            continue
        rows += 1
        for yd in hits[:6]:
            votes[yd - y] += 1
    dy = None
    if votes:
        off, n = votes.most_common(1)[0]
        if n >= max(10, 0.25 * rows):
            dy = off / dst["s"]
    if dy is None:
        if abs(dst["ih"] - src["ih"]) > 0.02 * src["ih"]:
            return None
        dy = 0.0
    ih = dst["ih"]
    ny = min(max(cy + dy, 0), max(ih - ch, 0))
    boxes = []
    if keep_boxes and abs(ny - (cy + dy)) < 1:
        # an outline is carried over only where the rows right above and
        # right below it moved with the window: in two columns, one of
        # which lost a line, the same spot on the other picture is a
        # different line ("February 20, 2025" instead of "Online | Webinars")
        for bx in crop["boxes"]:
            y0 = cy + bx["t"] / 100.0 * ch
            y1 = y0 + bx["h"] / 100.0 * ch
            up, down = _offset(src, dst, y0 - 60, y0), _offset(src, dst, y1, y1 + 60)
            if all(o is not None and abs(o - dy) <= 3 for o in (up, down)):
                boxes.append(bx)
    w = _window(cx, ny, cw, min(ch, ih), dst["pw"], ih, boxes)
    w["found"] = True
    return w
