"""updates.py - one change page's updates: merged, numbered, placed.

Built from tiny snapshot dirs in a temp folder, like test_compare: no
browser, no network, no database. The cases are the real ones that made the
change page unreadable: change 30950 carried 21 facts for two edits.
"""
import gzip
import json
import tempfile
from pathlib import Path

import edits
import updates


def _snap(lines, sections=None, textpos=None):
    d = Path(tempfile.mkdtemp(prefix="ifxupd_"))
    (d / "text.txt").write_text("\n".join(lines), encoding="utf-8")
    (d / "images.json").write_text("[]", encoding="utf-8")
    (d / "sections.json").write_text(json.dumps(sections or {}), encoding="utf-8")
    if textpos is not None:
        with gzip.open(d / "textpos.json.gz", "wt", encoding="utf-8") as f:
            json.dump(textpos, f)
    return str(d)


def _change(**kw):
    c = {"text_changed": 1, "images_changed": 0, "visual_changed": 0,
         "summary": "", "url_id": 7, "images_added": 0, "images_removed": 0}
    c.update(kw)
    return c


LABELS = {"categories": "Browse by category", "news": "News & highlights",
          "documents": "Documents"}

CAT_OLD = [{"title": "PC accessories", "url": "https://x/pc"},
           {"title": "Complete system solutions for smart TVs", "url": "https://x/tv-old"},
           {"title": "Drones", "url": "https://x/drones"}]
CAT_NEW = [CAT_OLD[0], {"title": "Smart TV", "url": "https://x/tv"}, CAT_OLD[2]]
NEWS_OLD = [{"title": "Webinar %d" % i, "url": "https://x/w%d" % i,
             "meta": "Jun %d, 2026 09:00 CET" % (10 + i)} for i in range(5)]
NEWS_NEW = [dict(n, meta="") for n in NEWS_OLD]


def _pages():
    old_lines = ["Browse by category", "PC accessories",
                 "Complete system solutions for smart TVs", "Drones",
                 "All applications", "Complete system solutions for smart TVs Overview",
                 "News & highlights"]
    new_lines = ["Browse by category", "PC accessories", "Smart TV", "Drones",
                 "All applications", "Smart TV Overview", "News & highlights"]
    for i in range(5):
        old_lines += ["Webinar %d" % i, "Online", "2026, Jun %d" % (10 + i), "09:00", "CET"]
        new_lines += ["Webinar %d" % i, "Online", "On-demand"]
    return (old_lines, {"categories": CAT_OLD, "news": NEWS_OLD},
            new_lines, {"categories": CAT_NEW, "news": NEWS_NEW})


def test_twenty_facts_read_as_the_two_edits_a_person_sees():
    ol, os_, nl, ns = _pages()
    old, new = _snap(ol, os_), _snap(nl, ns)
    c = _change()
    ups = updates.build(old, new, c, {}, LABELS)
    kinds = sorted((u["kind"], u["verb"]) for u in ups)
    assert kinds == [("item", "changed"), ("item", "replaced")], kinds
    rep = next(u for u in ups if u["verb"] == "replaced")
    assert rep["old"] == "Complete system solutions for smart TVs" and rep["title"] == "Smart TV"
    news = next(u for u in ups if u["verb"] == "changed")
    assert news["places"] == 5, "five webinars changed the same way are one update"
    # the date pieces and "On-demand" ride with the webinars, not on their own
    tags = {(t, l) for t, l in news["lines"]}
    assert ("-", "09:00") in tags and ("+", "On-demand") in tags, tags


def test_every_fact_lands_in_an_update():
    """The keys are rebuilt the way edits.facts() writes them - an update
    approved with an ES-wide edit has to be recognisable."""
    ol, os_, nl, ns = _pages()
    old, new = _snap(ol, os_), _snap(nl, ns)
    c = _change()
    fk = [k for k, _l in edits.facts(old, new, c, {}, LABELS)]
    keys = {k for u in updates.build(old, new, c, {}, LABELS) for k in u["keys"]}
    assert set(fk) <= keys, set(fk) - keys


def test_an_es_wide_approved_update_is_marked_done():
    ol, os_, nl, ns = _pages()
    old, new = _snap(ol, os_), _snap(nl, ns)
    c = _change()
    fk = [k for k, _l in edits.facts(old, new, c, {}, LABELS)]
    ups = updates.build(old, new, c, {}, LABELS)
    rep = next(u for u in ups if u["verb"] == "replaced")
    accepted = [k for k in rep["keys"] if k in fk]
    ups, _maps = updates.place(ups, old, new, accepted, fk)
    assert [u["done"] for u in ups if u["verb"] == "replaced"] == [True]
    assert [u["done"] for u in ups if u["verb"] == "changed"] == [False]


def test_identical_leftover_lines_in_several_places_are_one_update():
    old = _snap(["A", "Electric vehicles", "B", "x", "y", "z", "C", "Electric vehicles", "D"])
    new = _snap(["A", "B", "x", "y", "z", "C", "D"])
    ups = updates.build(old, new, _change(), {}, {})
    assert len(ups) == 1 and ups[0]["places"] == 2, [(u["lines"], u["places"]) for u in ups]


def _tp(entries, w=1000, h=2000):
    return {"e": entries, "h": [["Browse by category", 2, 100], ["News & highlights", 2, 900]],
            "pw": w, "ph": h}


def test_an_added_item_is_pinned_on_after_and_cropped_around_its_box():
    ol, os_, nl, ns = _pages()
    new_tp = _tp([["Smart TV", 300, 220, 120, 24], ["Webinar 0", 40, 1000, 200, 20],
                  ["On-demand", 40, 1030, 90, 18]])
    old, new = _snap(ol, os_), _snap(nl, ns, new_tp)
    ups = updates.build(old, new, _change(), {}, LABELS)
    ups, maps = updates.place(ups, old, new)
    assert [u["verb"] for u in ups] == ["replaced", "changed"], "page order: the grid first"
    rep = ups[0]
    assert rep["n"] == 1 and rep["where"]["new"] == "pinned"
    assert rep["section"] == "Browse by category"
    crop = rep["crops"]["new"]
    assert crop["boxes"] and 0 <= crop["boxes"][0]["l"] < 100
    # the BEFORE capture predates positions: said, never guessed
    assert rep["where"]["old"] == "unrecorded"
    assert maps["old"] is None and {d["n"] for d in maps["new"]["dots"]} == {1, 2}


def test_a_line_in_the_text_but_not_on_screen_says_so():
    old = _snap(["Intro", "Tab content line", "End"])
    new = _snap(["Intro", "End"])
    old_tp = _tp([["Intro", 10, 10, 100, 20], ["End", 10, 60, 100, 20]])
    old = _snap(["Intro", "Tab content line", "End"], textpos=old_tp)
    ups = updates.build(old, new, _change(), {}, {})
    ups, _m = updates.place(ups, old, new)
    assert ups[0]["where"]["old"] == "hidden"


def test_a_removed_line_before_positions_existed_is_placed_about_here():
    new_tp = _tp([["Intro", 10, 400, 100, 20], ["End", 10, 460, 100, 20]])
    old = _snap(["Intro", "Gone line", "End"])
    new = _snap(["Intro", "End"], textpos=new_tp)
    import compare
    hunks = compare.text_diff(old, new)[3]
    ups = updates.build(old, new, _change(), {}, {}, text_hunks=hunks)
    ups, maps = updates.place(ups, old, new, text_hunks=hunks)
    u = ups[0]
    assert u["where"]["old"] == "unrecorded" and u["where"]["new"] == "about"
    assert maps["new"]["dots"][0]["about"]


def test_two_titles_sharing_words_keep_their_own_lines():
    """Two webinars both ending 'OktoberTech Silicon Valley 2026': each
    title line belongs to its own item, never to the first one listed."""
    a = {"title": "Enable conversational AI - OktoberTech Silicon Valley 2026", "url": "https://x/a"}
    b = {"title": "Next generation smart appliances - OktoberTech Silicon Valley 2026", "url": "https://x/b"}
    old = _snap(["News"], {"news": []})
    new = _snap(["News", a["title"], "Video", b["title"], "Video"], {"news": [a, b]})
    ups = updates.build(old, new, _change(), {}, LABELS)
    own = {u["title"]: [l for _t, l in u["lines"]] for u in ups if u["kind"] == "item"}
    assert own[a["title"]] == [a["title"]] or a["title"] in own[a["title"]]
    assert b["title"] not in own[a["title"]], own
    assert b["title"] in own[b["title"]], own


def test_outlines_merge_only_side_by_side_on_one_line():
    tp = {"pw": 1400, "ih": 1000, "e": []}
    pins = [[None, 100, 500, 60, 20], [None, 170, 500, 80, 20],      # one line: merge
            [None, 600, 480, 200, 40], [None, 300, 520, 60, 20]]     # other cards: keep
    crop = updates._crop(pins, tp, 1160, 300)
    assert len(crop["boxes"]) == 3, crop["boxes"]


def test_the_before_picture_finds_the_same_spot_after_content_moved():
    """A crop on AFTER gets its BEFORE from the old picture, matched by the
    rows the two share - here everything sits 60 px lower after a banner was
    inserted at the top."""
    import random
    from PIL import Image
    random.seed(4)
    w, h = 200, 900
    old = Image.new("L", (w, h), 255)
    px = old.load()
    for y in range(0, h, 3):                       # distinctive rows of "text"
        for x in range(random.randrange(0, 120), random.randrange(130, 200)):
            px[x, y] = random.choice((0, 60, 120))
    new = Image.new("L", (w, h + 60), 255)
    new.paste(Image.new("L", (w, 60), 30), (0, 0))  # the inserted banner
    new.paste(old, (0, 60))
    d_old, d_new = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    old.convert("RGB").save(d_old / "shot.webp", lossless=True)
    new.convert("RGB").save(d_new / "shot.webp", lossless=True)
    src = updates._shot_rows(str(d_new), 400)      # page px = 2x picture px
    dst = updates._shot_rows(str(d_old), 400)
    crop = updates._window(0, 700, 400, 200, 400, src["ih"], [])
    m = updates._mirror(crop, src, dst)
    assert m and abs(m["win"][1] - (700 - 120)) <= 2, m and m["win"]


def test_only_what_changed_is_outlined_on_the_cards_that_changed():
    """Two webinar cards lost their date and gained "On-demand"; a third
    already said "On-demand". The outlines go on the two new labels - not on
    the unchanged titles, not on the card that was already on-demand."""
    cards = ["Webinar A", "Webinar B", "Webinar C"]
    old_news = [{"title": t, "url": "https://x/%s" % t[-1], "meta": "Jun 1%d, 2026" % i}
                for i, t in enumerate(cards[:2])] + [{"title": "Webinar C", "url": "https://x/C", "meta": ""}]
    new_news = [dict(n, meta="") for n in old_news]
    old_lines, new_lines = ["News"], ["News"]
    for i, t in enumerate(cards):
        old_lines += [t, "Online", ("2026, Jun 1%d" % i) if i < 2 else "On-demand", "About " + t]
        new_lines += [t, "Online", "On-demand", "About " + t]
    e = []
    for i, t in enumerate(cards):
        x = 300 * i
        e += [[t, x, 100, 200, 20], ["Online", x, 130, 60, 16],
              ["On-demand", x + 80, 130, 70, 16], ["About " + t, x, 160, 200, 16]]
    old = _snap(old_lines, {"news": old_news})
    new = _snap(new_lines, {"news": new_news}, _tp(e))
    import compare
    hunks = compare.text_diff(old, new)[3]
    ups = updates.build(old, new, _change(), {}, LABELS, text_hunks=hunks)
    ups, _m = updates.place(ups, old, new, text_hunks=hunks)
    news = [u for u in ups if u["verb"] == "changed"]
    assert len(news) == 1 and news[0]["places"] == 2
    pins = sorted((b[0], b[1]) for b in news[0]["pins"]["new"])
    assert pins == [("On-demand", 80), ("On-demand", 380)], pins


def test_new_labels_under_a_changed_cards_title_belong_to_that_card():
    """30952: the card "Integrated GaN" lost its date; its new "Online /
    Webinars / On-demand" labels sit right under its unchanged title in the
    text, in a run of their own. They are that card's update, not a separate
    'Online added'."""
    old_news = [{"title": "Integrated GaN", "url": "https://x/g", "meta": "Aug 04, 2026 08:00 CET"}]
    new_news = [dict(old_news[0], meta="")]
    old = _snap(["News", "2026, Aug 04", "08:00", "CET", "Integrated GaN", "Learn how"], {"news": old_news})
    new = _snap(["News", "Integrated GaN", "Online", "Webinars", "On-demand", "Learn how"], {"news": new_news})
    import compare
    hunks = compare.text_diff(old, new)[3]
    ups = updates.build(old, new, _change(), {}, LABELS, text_hunks=hunks)
    assert len(ups) == 1, [(u["kind"], u["lines"]) for u in ups]
    assert ("+", "On-demand") in ups[0]["lines"]


def test_a_change_only_in_spacing_is_listed_but_never_pictured():
    """"<br/> Founded" -> "<br/>Founded" draws nothing different: a picture
    of it would point at text that did not change."""
    tp = _tp([["A", 10, 10, 100, 20], ["Hello <br/>World", 10, 40, 300, 20], ["B", 10, 70, 100, 20]])
    old = _snap(["A", "Hello <br/> World", "B"])
    new = _snap(["A", "Hello <br/>World", "B"], textpos=tp)
    ups = updates.build(old, new, _change(), {}, {})
    ups, _m = updates.place(ups, old, new)
    assert len(ups) == 1 and ups[0].get("invisible")
    assert ups[0]["where"] == {"old": "spacing", "new": "spacing"} and not ups[0]["crops"]


def _rows_pair(cut_at, cut_h):
    """Two pictures of the same 'page': AFTER is BEFORE with cut_h picture
    rows taken out at cut_at (a list entry removed)."""
    import random
    from PIL import Image
    random.seed(7)
    w, h = 200, 900
    old = Image.new("L", (w, h), 255)
    px = old.load()
    for y in range(0, h, 3):
        for x in range(random.randrange(0, 120), random.randrange(130, 200)):
            px[x, y] = random.choice((0, 60, 120))
    new = Image.new("L", (w, h - cut_h), 255)
    new.paste(old.crop((0, 0, w, cut_at)), (0, 0))
    new.paste(old.crop((0, cut_at + cut_h, w, h)), (0, cut_at))
    d_old, d_new = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    old.convert("RGB").save(d_old / "shot.webp", lossless=True)
    new.convert("RGB").save(d_new / "shot.webp", lossless=True)
    return updates._shot_rows(str(d_new), 400), updates._shot_rows(str(d_old), 400)


def test_what_went_is_found_on_a_before_picture_without_positions():
    """The line above and the line below now touch on AFTER; on BEFORE the
    removed entry lies between them - that band is what gets struck through."""
    new_rows, old_rows = _rows_pair(300, 40)     # picture px; page px are 2x
    a = [None, 20, 560, 300, 30]                 # page px, ends at 590
    b = [None, 20, 604, 300, 30]                 # just under it on AFTER
    band = updates._gap_band((a, b), new_rows, old_rows)
    assert band, "a list entry removed between two stacked lines is found"
    assert abs(band[2] - 592) <= 6 and abs(band[2] + band[4] - (604 + 80 - 2)) <= 6, band


def test_neighbours_side_by_side_mark_nothing():
    """A grid or a line of tags: the band between two neighbours side by side
    would cover what stayed, so nothing is marked rather than the wrong thing."""
    new_rows, old_rows = _rows_pair(300, 40)
    a = [None, 20, 560, 120, 30]
    b = [None, 400, 560, 120, 30]
    assert updates._gap_band((a, b), new_rows, old_rows) is None


def test_an_outline_is_carried_over_only_where_its_surroundings_moved_with_it():
    """A replaced line outlined on AFTER is outlined on BEFORE too - but only
    where the rows around it agree; right at a spot where something was cut
    the same coordinates hold a different line."""
    new_rows, old_rows = _rows_pair(300, 40)          # cut at page y 600
    def crop_at(y):
        top = y - 150
        box = {"l": 10, "t": 100.0 * (y - top) / 300, "w": 30, "h": 100.0 * 20 / 300}
        return updates._window(0, top, 400, 300, 400, new_rows["ih"], [box])
    far = updates._mirror(crop_at(250), new_rows, old_rows, keep_boxes=True)
    assert far and far["boxes"], "rows around it moved with the window: kept"
    at_cut = updates._mirror(crop_at(590), new_rows, old_rows, keep_boxes=True)
    assert at_cut is not None and not at_cut["boxes"], "below it everything moved: dropped"


def test_a_date_dropped_with_a_changed_label_is_that_labels_update():
    """32243: a webinar page's sticky bar reads date, title, label. The date
    went as the label became "On-demand"; it is the label's update, shown as
    its own line, not a second update with no picture."""
    old = _snap(["Share", "2025, Feb 20th", "Webinar: ToF", "Online | Webinars", "Register",
                 "Webinar: ToF", "2025, February 20", "09:00 ( CET )", "Online | Webinars", "Register"],
                {"subheadline": [{"title": "Online | Webinars"}]})
    new = _snap(["Share", "Webinar: ToF", "Online | Webinars | On-demand", "Register",
                 "Webinar: ToF", "Online | Webinars | On-demand", "Register"],
                {"subheadline": [{"title": "Online | Webinars | On-demand"}]})
    import compare
    hunks = compare.text_diff(old, new)[3]
    ups = updates.build(old, new, _change(), {}, {"subheadline": "Subheadline"}, text_hunks=hunks)
    assert len(ups) == 1, [(u["kind"], u["lines"]) for u in ups]
    extra = [l for t, l in ups[0]["extra"]]
    assert "2025, Feb 20th" in extra and "09:00 ( CET )" in extra, extra


def test_neighbours_of_what_went_are_taken_next_to_the_change():
    """The card's title is also the page heading, "Register" is on the page
    three times: the ones beside the changed label are the neighbours."""
    tp = updates.load_pos(_snap([], textpos=_tp(
        [["Webinar: ToF", 100, 80, 600, 40], ["Register", 100, 400, 300, 40],
         ["Webinar: ToF", 900, 570, 380, 70], ["Online | Webinars | On-demand", 900, 650, 240, 24],
         ["Register", 900, 690, 380, 40]], w=1400)))
    u = {"lines": [("-", "2025, February 20"), ("-", "09:00 ( CET )"), ("-", "Online | Webinars"),
                   ("+", "Online | Webinars | On-demand")]}
    old = ["Webinar: ToF", "Register", "Webinar: ToF", "2025, February 20", "09:00 ( CET )",
           "Online | Webinars", "Register"]
    new = ["Webinar: ToF", "Register", "Webinar: ToF", "Online | Webinars | On-demand", "Register"]
    from collections import Counter
    counts = (Counter(updates._norm(l) for l in old), Counter(updates._norm(l) for l in new))
    a, b = updates._near_gap(u, old, tp, counts, [["Online | Webinars | On-demand", 900, 650, 240, 24]])
    assert a[1:3] == [900, 570] and b[1:3] == [900, 690], (a, b)
