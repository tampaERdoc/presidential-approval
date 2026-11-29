#!/usr/bin/env python3
"""Presidential approval comparison. Weekly update.

Rebuilds the comparison page and the three figures from the Gallup approval
tables compiled by the American Presidency Project (UC Santa Barbara).

Run
    python3 -I update.py --work WORKDIR [--cutoff YYYY-MM-DD] [--history FILE]
                         [--template FILE] [--offline] [--note TEXT]

    --work      folder for this run's outputs (created if missing)
    --cutoff    keep second-term polls whose field period ended on or before this
                date (default today). Used for backfills and reruns.
    --history   history.csv from the previous run. This run's row is added to it.
    --template  page template (default page_template.html next to this script)
    --offline   reuse WORK/raw/*.html instead of fetching
    --note      text for the history row's note column

Outputs in WORKDIR
    site/index.html             page body to publish to the artifact
    figures/fig1.html ...       figure pages, rendered to PNG by render.js
    figures/manifest.json       PNG file names for render.js
    data/polls_clean.csv        every poll used, with day in term and net
    data/excluded_rows.csv      rows the cleaning rules dropped, with the reason
    data/summary_at_anchor.csv  each presidency at the comparison day
    data/lows.csv               lowest smoothed reading and worst poll, whole tenure
    data/pollsters.csv          second-term polls by pollster
    data/latest.json            headline numbers for this run
    data/history.csv            previous history rows plus this run
    data/summary.txt            plain-text summary for the weekly message
    raw/*.html                  source pages as fetched

Exit codes
    0   built normally
    3   no new second-term polls since the last history row. Nothing to publish.
    2   data problem. A page failed to fetch or parse, or a check failed. Do not publish.
"""

import argparse
import csv
import datetime as dt
import html
import json
import math
import os
import re
import subprocess
import sys
import time

import numpy as np

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover
    sys.exit("beautifulsoup4 is missing. Install with  pip install beautifulsoup4 --break-system-packages")

APP_URL = "https://www.presidency.ucsb.edu/statistics/data/{slug}-public-approval"
SUBJECT = "Trump2"
SUBJECT_START = dt.date(2025, 1, 20)

# key, APP slug, chart label, full name, party, term start, note, minimum rows expected
TERMS = [
    ("FDR", "franklin-d-roosevelt", "Roosevelt 1941", "Franklin D. Roosevelt", "D", "1941-01-20", "third term, archive covers 1941 to 1943", 15),
    ("Truman", "harry-s-truman", "Truman 1945", "Harry S. Truman", "D", "1945-04-12", "succeeded Roosevelt", 60),
    ("Eisenhower", "dwight-d-eisenhower", "Eisenhower 1953", "Dwight D. Eisenhower", "R", "1953-01-20", "", 100),
    ("Kennedy", "john-f-kennedy", "Kennedy 1961", "John F. Kennedy", "D", "1961-01-20", "", 35),
    ("Johnson", "lyndon-b-johnson", "Johnson 1963", "Lyndon B. Johnson", "D", "1963-11-22", "succeeded Kennedy", 75),
    ("Nixon", "richard-m-nixon", "Nixon 1969", "Richard Nixon", "R", "1969-01-20", "", 85),
    ("Ford", "gerald-r-ford", "Ford 1974", "Gerald R. Ford", "R", "1974-08-09", "succeeded Nixon", 30),
    ("Carter", "jimmy-carter", "Carter 1977", "Jimmy Carter", "D", "1977-01-20", "", 85),
    ("Reagan", "ronald-reagan", "Reagan 1981", "Ronald Reagan", "R", "1981-01-20", "", 125),
    ("Bush41", "george-bush", "G.H.W. Bush 1989", "George H. W. Bush", "R", "1989-01-20", "", 105),
    ("Clinton", "william-j-clinton", "Clinton 1993", "Bill Clinton", "D", "1993-01-20", "", 200),
    ("Bush43", "george-w-bush", "G.W. Bush 2001", "George W. Bush", "R", "2001-01-20", "", 270),
    ("Obama", "barack-obama", "Obama 2009", "Barack Obama", "D", "2009-01-20", "", 400),
    ("Trump1", "donald-j-trump", "Trump 2017", "Donald Trump, first term", "R", "2017-01-20", "", 130),
    ("Biden", "joseph-r-biden", "Biden 2021", "Joe Biden", "D", "2021-01-20", "", 45),
    ("Trump2", "donald-j-trump-2nd-term", "Trump 2025", "Donald Trump, second term", "R", "2025-01-20",
     "Gallup to Dec 2025, then other all-adult polls", 49),
]
KEYS = [t[0] for t in TERMS]
LOW_LABELS = {
    "FDR": "Roosevelt 1941–43", "Truman": "Truman", "Eisenhower": "Eisenhower", "Kennedy": "Kennedy",
    "Johnson": "Johnson", "Nixon": "Nixon", "Ford": "Ford", "Carter": "Carter", "Reagan": "Reagan",
    "Bush41": "G.H.W. Bush", "Clinton": "Clinton", "Bush43": "G.W. Bush", "Obama": "Obama",
    "Trump1": "Trump, 1st term", "Biden": "Biden", "Trump2": "Trump, 2nd term",
}

# Cleaning and method rules. Change these only with a dated line in HANDOFF.md.
TOTAL_MIN, TOTAL_MAX = 95, 102     # approve + disapprove + unsure must fall in this band
H_MIN, K_NEIGHBOR = 35.0, 3        # smoothing bandwidth floor (days) and neighbour count
GRID_STEP = 4                      # days between smoothed points
IN_OFFICE_SLACK = 21               # days past a term's last poll still counted as in office
HORIZON_PAD = 36                   # chart extends this many days past the comparison day
MONTH = 30.4375

POLLSTER_NAMES = [
    (r"^gallup$", "Gallup"),
    (r"^ap.?norc$", "AP-NORC"),
    (r"^cnn.?ssrs$", "CNN/SSRS"),
    (r"^marist", "Marist"),
    (r"^(abc.?wapo.?ipsos|ipsos.?wapo.?abc|iposo.?wapo|ipsos.?wapo)$", "ABC/Washington Post/Ipsos"),
    (r"^(reuters.?ipsos|ipsos.?reuters|ipsos)$", "Reuters/Ipsos"),
    (r"^pew$", "Pew"),
    (r"^verasight$", "Verasight"),
    (r"^focaldata$", "Focaldata"),
    (r"^economist.?yougov$", "Economist/YouGov"),
    (r"^cbs.?news.?yougov$|^cbsnews.?yougov$", "CBS News/YouGov"),
    (r"^marquette", "Marquette Law School"),
    (r"^issues.?(&|and).?insights", "Issues & Insights/TIPP"),
    (r"^am research", "AM Research Group"),
]


class DataProblem(Exception):
    pass


# ---------------------------------------------------------------- helpers

def pollster_name(raw):
    s = (raw or "").strip().lower()
    if not s:
        return "Not labeled"
    for pat, name in POLLSTER_NAMES:
        if re.search(pat, s):
            return name
    return raw.strip()


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%m/%d/%Y", "%m/%d/%y"):
        try:
            d = dt.datetime.strptime(s, fmt).date()
            if 1930 <= d.year <= 2100:
                return d
        except ValueError:
            pass
    return None


def to_int(s):
    digits = re.sub(r"[^\d]", "", s or "")
    return int(digits) if digits else None


def rnd(v):
    """Round half away from zero, the same rule the page's JavaScript uses."""
    return int(math.copysign(math.floor(abs(v) + 0.5), v))


def fmt_net(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    r = rnd(v)
    if r == 0:
        return "0"
    return ("+%d" % r) if r > 0 else ("−%d" % abs(r))


def long_date(d):
    return d.strftime("%B %-d, %Y")


def short_date(d):
    return d.strftime("%b %-d, %Y")


def month_year(d):
    return d.strftime("%b %Y")


def loclin(x, y, grid, hmin=H_MIN, k=K_NEIGHBOR):
    """Local-linear smoother with a Gaussian kernel whose width is at least hmin days
    and at least the distance to the k-th nearest poll."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    out = []
    for g in grid:
        dist = np.sort(np.abs(x - g))
        h = max(hmin, dist[min(k, len(dist)) - 1])
        w = np.exp(-0.5 * ((x - g) / h) ** 2)
        W = w.sum()
        xm = (w * x).sum() / W
        ym = (w * y).sum() / W
        sxx = (w * (x - xm) ** 2).sum()
        b = (w * (x - xm) * (y - ym)).sum() / sxx if sxx > 1e-9 else 0.0
        out.append(ym + b * (g - xm))
    return np.array(out)


def fetch(slug, raw_dir, offline):
    path = os.path.join(raw_dir, slug + ".html")
    if offline:
        if not os.path.exists(path):
            raise DataProblem("offline run but %s is missing" % path)
        return open(path, encoding="utf-8", errors="replace").read()
    url = APP_URL.format(slug=slug)
    last = None
    for attempt in range(4):
        try:
            res = subprocess.run(
                ["curl", "-sS", "--fail", "--max-time", "60", "-A",
                 "Mozilla/5.0 (presidential approval comparison; weekly update)", "-o", path, url],
                capture_output=True, text=True, timeout=90)
            if res.returncode == 0 and os.path.getsize(path) > 20000:
                return open(path, encoding="utf-8", errors="replace").read()
            last = res.stderr.strip() or "small or empty response"
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(3 * (attempt + 1))
    raise DataProblem("could not fetch %s (%s)" % (url, last))


def parse_table(page_html, key):
    soup = BeautifulSoup(page_html, "html.parser")
    table = soup.find("table")
    if table is None:
        raise DataProblem("no table found on the %s page" % key)
    rows = table.find_all("tr")
    header = [c.get_text(" ", strip=True).lower() for c in rows[0].find_all(["th", "td"])]
    src_idx = next((i for i, h in enumerate(header) if h.startswith("source")), None)
    out = []
    for r in rows[1:]:
        cells = [c.get_text(" ", strip=True) for c in r.find_all(["th", "td"])]
        if len(cells) < 4 or not any(cells):
            continue
        out.append(dict(
            start_raw=cells[0], end_raw=cells[1],
            approve=to_int(cells[2]), disapprove=to_int(cells[3]),
            unsure=to_int(cells[4]) if len(cells) > 4 else None,
            source=(cells[src_idx] if src_idx is not None and src_idx < len(cells) else ""),
        ))
    return out


# ---------------------------------------------------------------- main build

def build(args):
    here = os.path.dirname(os.path.abspath(__file__))
    work = os.path.abspath(args.work)
    dirs = {d: os.path.join(work, d) for d in ("raw", "data", "site", "figures")}
    for d in dirs.values():
        os.makedirs(d, exist_ok=True)
    cutoff = dt.date.fromisoformat(args.cutoff) if args.cutoff else dt.date.today()
    template_path = args.template or os.path.join(here, "page_template.html")

    # ---- fetch and clean
    polls, excluded, warnings = [], [], []
    for key, slug, label, name, party, start, note, min_rows in TERMS:
        raw = parse_table(fetch(slug, dirs["raw"], args.offline), key)
        if len(raw) < min_rows:
            raise DataProblem("%s table has %d rows, expected at least %d" % (key, len(raw), min_rows))
        tstart = dt.date.fromisoformat(start)
        for r in raw:
            sd, ed = parse_date(r["start_raw"]), parse_date(r["end_raw"])
            base = dict(pres=key, start_raw=r["start_raw"], end_raw=r["end_raw"], approve=r["approve"],
                        disapprove=r["disapprove"], unsure=r["unsure"], source=r["source"])
            if sd is None:
                excluded.append(dict(base, reason="start date unreadable"))
                continue
            if ed is None:
                ed = sd
                warnings.append("%s %s end date '%s' unreadable, used start date" % (key, r["start_raw"], r["end_raw"]))
            if ed < sd:
                warnings.append("%s %s end date before start date, used start date" % (key, r["start_raw"]))
                ed = sd
            if r["approve"] is None or r["disapprove"] is None:
                excluded.append(dict(base, reason="approve or disapprove missing"))
                continue
            total = r["approve"] + r["disapprove"] + (r["unsure"] or 0)
            if not (TOTAL_MIN <= total <= TOTAL_MAX):
                excluded.append(dict(base, reason="shares add to %d, outside %d to %d" % (total, TOTAL_MIN, TOTAL_MAX)))
                continue
            if key == SUBJECT and ed > cutoff:
                continue
            day = (sd - tstart).days + (ed - sd).days / 2.0   # midpoint of the field period
            if day < 0:
                continue
            polls.append(dict(pres=key, start=sd, end=ed, approve=r["approve"], disapprove=r["disapprove"],
                              unsure=r["unsure"], net=r["approve"] - r["disapprove"], day=day,
                              source=r["source"], pollster=pollster_name(r["source"]) if key == SUBJECT else "Gallup"))

    by = {k: sorted([p for p in polls if p["pres"] == k], key=lambda p: (p["day"], p["end"])) for k in KEYS}
    subj = by[SUBJECT]
    if not subj:
        raise DataProblem("no second-term polls on or before the cutoff")
    as_of = max(p["end"] for p in subj)
    anchor = (as_of - SUBJECT_START).days
    n_subj = len(subj)

    # ---- no-new-polls check against history
    history = []
    if args.history and os.path.exists(args.history):
        with open(args.history, newline="", encoding="utf-8") as f:
            history = list(csv.DictReader(f))
    prev = history[-1] if history else None
    if prev and prev.get("as_of") == as_of.isoformat() and int(prev.get("n_polls_t2", 0)) == n_subj:
        print("NO_NEW_POLLS as_of=%s polls=%d" % (as_of, n_subj))
        return 3
    if prev and as_of.isoformat() < prev.get("as_of", ""):
        raise DataProblem("latest poll date %s is earlier than the last history row %s" % (as_of, prev["as_of"]))

    # ---- checks on values
    for p in polls:
        if not (5 <= p["approve"] <= 95 and 0 <= p["disapprove"] <= 95):
            raise DataProblem("implausible poll %s %s %s/%s" % (p["pres"], p["start"], p["approve"], p["disapprove"]))

    horizon = max(640, int(math.ceil((anchor + HORIZON_PAD) / GRID_STEP) * GRID_STEP))
    grid = np.arange(0, horizon + 1, GRID_STEP, dtype=float)
    series, summary, lows = {}, [], []
    for key, slug, label, name, party, start, note, _ in TERMS:
        d = by[key]
        tstart = dt.date.fromisoformat(start)
        xs = [p["day"] for p in d]
        dmin, dmax = min(xs), max(xs)
        hi = dmax
        if key == SUBJECT:
            hi = anchor
        sm = {m: loclin(xs, [p[m] for p in d], grid) for m in ("net", "approve", "disapprove")}
        visible = (grid >= dmin - 0.01) & (grid <= hi + 0.01)

        def masked(arr):
            return [round(float(v), 1) if ok else None for v, ok in zip(arr, visible)]

        series[key] = dict(label=label, name=name, party=party, note=note, start=start,
                           dmin=round(dmin, 1), dmax=round(hi, 1),
                           net=masked(sm["net"]), app=masked(sm["approve"]), dis=masked(sm["disapprove"]))
        if key == SUBJECT:
            series[key]["polls"] = [dict(day=round(p["day"], 1), net=p["net"], app=p["approve"], dis=p["disapprove"],
                                         date=p["start"].isoformat(), pollster=p["pollster"]) for p in d]

        # values at the comparison day
        in_office = anchor <= dmax + IN_OFFICE_SLACK or key == SUBJECT
        at = {m: float(loclin(xs, [p[m] for p in d], [anchor])[0]) for m in ("net", "approve", "disapprove")}
        series[key]["at"] = (dict(net=round(at["net"], 1), app=round(at["approve"], 1), dis=round(at["disapprove"], 1))
                             if in_office else None)
        near = min(d, key=lambda p: (abs(p["day"] - anchor), -p["day"]))
        upto = [p for p in d if p["day"] <= anchor + 0.01]
        first = d[0]
        summary.append(dict(
            key=key, label=label, name=name, party=party, note=note, start=start, in_office=bool(in_office),
            anchor_date=short_date(tstart + dt.timedelta(days=anchor)),
            sm_net=round(at["net"], 1) if in_office else None,
            sm_app=round(at["approve"], 1) if in_office else None,
            sm_dis=round(at["disapprove"], 1) if in_office else None,
            np_start=short_date(near["start"]), np_end=short_date(near["end"]), np_day=int(round(near["day"])),
            np_app=near["approve"], np_dis=near["disapprove"], np_uns=near["unsure"], np_net=near["net"],
            np_pollster=near["pollster"],
            first_net=first["net"], first_app=first["approve"], first_dis=first["disapprove"],
            first_date=short_date(first["start"]),
            min_net=min(p["net"] for p in upto) if upto else None, n_polls=len(upto),
            last_poll=short_date(d[-1]["start"]),
        ))

        # whole-tenure lows (second term through the cutoff)
        lg = np.unique(np.append(np.arange(dmin, hi, GRID_STEP, dtype=float), hi))   # include the last day
        if len(lg) == 0:
            lg = np.array([dmin])
        lsm = loclin(xs, [p["net"] for p in d], lg)
        j = int(np.argmin(lsm))
        worst_net = min(p["net"] for p in d)
        ties = [p for p in d if p["net"] == worst_net]
        w = sorted(ties, key=lambda p: (p["approve"], p["start"]))[0]
        lows.append(dict(
            key=key, label=LOW_LABELS[key], party=party,
            sm_low=round(float(lsm[j]), 1), sm_low_month=round(lg[j] / MONTH, 1),
            sm_low_date=month_year(tstart + dt.timedelta(days=float(lg[j]))),
            worst_net=worst_net, worst_app=w["approve"], worst_dis=w["disapprove"],
            worst_date=month_year(w["start"]), worst_start=w["start"].isoformat(), worst_end=w["end"].isoformat(),
            worst_month=round(w["day"] / MONTH, 1), worst_pollster=w["pollster"], worst_ties=len(ties) - 1,
            first_poll=d[0]["start"].isoformat(), last_poll=d[-1]["start"].isoformat(),
            tenure_months=round(dmax / MONTH, 1), n=len(d),
        ))

    ranked = sorted([s for s in summary if s["in_office"]], key=lambda s: -s["sm_net"])
    for i, s in enumerate(ranked):
        s["rank"] = i + 1
    n_ranked = len(ranked)
    me = next(s for s in summary if s["key"] == SUBJECT)
    my_low = next(l for l in lows if l["key"] == SUBJECT)
    lows_sorted = sorted(lows, key=lambda l: -l["sm_low"])
    low_rank = [l["key"] for l in lows_sorted].index(SUBJECT) + 1

    # ---- domains for the charts
    subj_net = [p["net"] for p in subj]
    net_lo = min(-40, int(math.floor((min(subj_net) - 4) / 10.0) * 10))
    app_lo = min(20, int(math.floor((min(p["approve"] for p in subj) - 3) / 10.0) * 10))
    dis_hi = max(70, int(math.ceil((max(p["disapprove"] for p in subj) + 3) / 10.0) * 10))
    rank_lo = min(-40, int(math.floor((min(s["sm_net"] for s in ranked) - 6) / 10.0) * 10))
    lows_lo = min(-50, int(math.floor((min(l["worst_net"] for l in lows) - 4) / 10.0) * 10))
    domains = dict(net=[net_lo, 90], app=[app_lo, 90], dis=[0, dis_hi], rank=[rank_lo, 70], lows=[lows_lo, 50])

    # ---- history row
    built = dt.date.today()
    prev_net = float(prev["net"]) if prev and prev.get("net") not in (None, "") else None
    row = dict(run_cutoff=cutoff.isoformat(), as_of=as_of.isoformat(), anchor_day=anchor, n_polls_t2=n_subj,
               net=round(me["sm_net"], 1), approve=round(me["sm_app"], 1), disapprove=round(me["sm_dis"], 1),
               rank=me["rank"], n_ranked=n_ranked, low_smoothed=my_low["sm_low"], low_smoothed_date=my_low["sm_low_date"],
               worst_poll_net=my_low["worst_net"], worst_poll="%d/%d %s %s" % (my_low["worst_app"], my_low["worst_dis"],
                                                                                my_low["worst_pollster"], my_low["worst_date"]),
               built_on=built.isoformat(), note=args.note or "")
    history = [h for h in history if h.get("run_cutoff") != row["run_cutoff"]] + [row]
    history.sort(key=lambda h: h["run_cutoff"])
    delta = round(me["sm_net"] - prev_net, 1) if prev_net is not None else None

    # ---- pollster counts for the second term
    counts = {}
    for p in subj:
        counts[p["pollster"]] = counts.get(p["pollster"], 0) + 1
    pollsters = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

    # ---- write data files
    def write_csv(path, rows, fields):
        with open(path, "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            wr.writeheader()
            for r in rows:
                wr.writerow(r)

    write_csv(os.path.join(dirs["data"], "polls_clean.csv"),
              [dict(p, start=p["start"].isoformat(), end=p["end"].isoformat(), day=round(p["day"], 1)) for p in polls],
              ["pres", "start", "end", "approve", "disapprove", "unsure", "net", "day", "pollster", "source"])
    write_csv(os.path.join(dirs["data"], "excluded_rows.csv"), excluded,
              ["pres", "start_raw", "end_raw", "approve", "disapprove", "unsure", "source", "reason"])
    write_csv(os.path.join(dirs["data"], "summary_at_anchor.csv"), sorted(summary, key=lambda s: s.get("rank", 99)),
              ["key", "label", "party", "in_office", "rank", "anchor_date", "sm_net", "sm_app", "sm_dis", "np_start", "np_end",
               "np_app", "np_dis", "np_net", "np_pollster", "first_net", "first_date", "min_net", "n_polls"])
    write_csv(os.path.join(dirs["data"], "lows.csv"), lows_sorted,
              ["key", "label", "party", "sm_low", "sm_low_date", "sm_low_month", "worst_net", "worst_app", "worst_dis",
               "worst_date", "worst_month", "worst_pollster", "worst_ties", "first_poll", "last_poll", "n"])
    write_csv(os.path.join(dirs["data"], "pollsters.csv"), [dict(pollster=k, polls=v) for k, v in pollsters],
              ["pollster", "polls"])
    hist_fields = ["run_cutoff", "as_of", "anchor_day", "n_polls_t2", "net", "approve", "disapprove", "rank", "n_ranked",
                   "low_smoothed", "low_smoothed_date", "worst_poll_net", "worst_poll", "built_on", "note"]
    write_csv(os.path.join(dirs["data"], "history.csv"), history, hist_fields)

    next_lowest = [s for s in ranked if s["key"] != SUBJECT][::-1][:3]
    latest = dict(
        built_on=built.isoformat(), cutoff=cutoff.isoformat(), as_of=as_of.isoformat(), anchor_day=anchor,
        n_polls_t2=n_subj, net=me["sm_net"], approve=me["sm_app"], disapprove=me["sm_dis"],
        rank=me["rank"], n_ranked=n_ranked, change_since_last=delta,
        next_lowest=[dict(label=s["label"], net=s["sm_net"]) for s in next_lowest],
        lowest_smoothed=my_low["sm_low"], lowest_smoothed_date=my_low["sm_low_date"],
        worst_poll=dict(net=my_low["worst_net"], approve=my_low["worst_app"], disapprove=my_low["worst_dis"],
                        pollster=my_low["worst_pollster"], start=my_low["worst_start"], end=my_low["worst_end"],
                        tied_with=my_low["worst_ties"]),
        lowest_rank_among_16=low_rank, excluded_rows=len(excluded), warnings=warnings,
    )
    json.dump(latest, open(os.path.join(dirs["data"], "latest.json"), "w"), indent=2)

    # ---- summary text for the weekly message
    chg = ("Change since the last update %s %s." % (fmt_net(delta), "point" if delta is not None and abs(rnd(delta)) == 1 else "points")
           if delta is not None else "")
    lines = [
        "Presidential approval comparison, data through %s (day %d)." % (long_date(as_of), anchor),
        "Trump second term net approval %s (%s%% approve, %s%% disapprove), smoothed over %d all-adult polls. %s" % (
            fmt_net(me["sm_net"]), rnd(me["sm_app"]), rnd(me["sm_dis"]), n_subj, chg),
        "Rank at day %d is %d of %d. Next lowest %s." % (anchor, me["rank"], n_ranked,
                                                       ", ".join("%s %s" % (s["label"], fmt_net(s["sm_net"])) for s in next_lowest)),
        "Lowest smoothed reading so far %s (%s). Worst single poll %d/%d (%s), %s, %s." % (
            fmt_net(my_low["sm_low"]), my_low["sm_low_date"], my_low["worst_app"], my_low["worst_dis"],
            fmt_net(my_low["worst_net"]), my_low["worst_pollster"], my_low["worst_date"]),
        "Lowest-ever ranking among the 16 presidencies is %d of 16 (1 is highest)." % low_rank,
    ]
    if warnings:
        lines.append("Warnings. " + " | ".join(warnings))
    open(os.path.join(dirs["data"], "summary.txt"), "w").write("\n".join(lines) + "\n")

    # ---- page
    data = dict(anchor=anchor, horizon=horizon, step=GRID_STEP, as_of=as_of.isoformat(), as_of_long=long_date(as_of),
                order=KEYS, subject=SUBJECT, series=series, summary=summary, lows=lows_sorted, domains=domains,
                history=history, pollsters=[dict(name=k, n=v) for k, v in pollsters], excluded=len(excluded))
    text = page_text(me, ranked, next_lowest, my_low, low_rank, anchor, as_of, n_subj, n_ranked, delta, summary,
                     len(excluded), pollsters, built)
    tpl = open(template_path, encoding="utf-8").read()
    if tpl.count("__DATA__") != 1:
        raise DataProblem("template must contain __DATA__ exactly once")
    for k, v in text.items():
        tpl = tpl.replace("{{%s}}" % k, v)
    left = re.findall(r"\{\{[A-Z0-9_]+\}\}", tpl)
    if left:
        raise DataProblem("template placeholders not filled: %s" % ", ".join(sorted(set(left))))
    page = tpl.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))
    open(os.path.join(dirs["site"], "index.html"), "w", encoding="utf-8").write(page)

    # ---- figures
    write_figures(dirs["figures"], series, ranked, lows_sorted, grid, anchor, horizon, domains, as_of, me)

    print("\n".join(lines))
    print("OK as_of=%s anchor=%d polls=%d net=%s rank=%d/%d" % (as_of, anchor, n_subj, fmt_net(me["sm_net"]), me["rank"], n_ranked))
    return 0


# ---------------------------------------------------------------- page copy

def esc(s):
    return html.escape(str(s), quote=True)


DEK_NAMES = {"Trump1": "his own first term"}


def dek_name(s):
    return DEK_NAMES.get(s["key"], s["name"])


def page_text(me, ranked, next_lowest, my_low, low_rank, anchor, as_of, n_subj, n_ranked, delta, summary, n_excl,
              pollsters, built):
    net = fmt_net(me["sm_net"])
    others = [s for s in ranked if s["key"] != SUBJECT]
    lower = [s for s in others if s["sm_net"] < me["sm_net"]]
    if not lower:
        closest = next_lowest
        names = ", ".join("%s (%s)" % (dek_name(s), fmt_net(s["sm_net"])) for s in closest[:-1])
        names = (names + " and " if names else "") + "%s (%s)" % (dek_name(closest[-1]), fmt_net(closest[-1]["sm_net"]))
        compare = ("No other president since 1941 had a lower net approval at the same point in the term. "
                   "The closest were %s." % names)
    else:
        lw = ", ".join("%s (%s)" % (dek_name(s), fmt_net(s["sm_net"])) for s in sorted(lower, key=lambda s: s["sm_net"]))
        compare = "%d %s lower at the same point in the term, %s." % (
            len(lower), "president was" if len(lower) == 1 else "presidents were", lw)
    dek = ("Donald Trump's net approval stood at <b>%s</b> on %s, day %d of his second term, in a smoothed average of "
           "%d polls of adults. %s") % (net, esc(long_date(as_of)), anchor, n_subj, esc(compare))

    if delta is None:
        chg = "First weekly reading."
    elif rnd(delta) == 0:
        chg = "Unchanged from the previous weekly update."
    else:
        chg = "%s %d %s from the previous weekly update." % ("Down" if delta < 0 else "Up", abs(rnd(delta)),
                                                            "point" if abs(rnd(delta)) == 1 else "points")
    tile1_sub = "%d%% approve, %d%% disapprove in polls through %s. %s" % (
        rnd(me["sm_app"]), rnd(me["sm_dis"]), short_date(as_of), chg)
    if not lower and others:
        gap = abs(rnd(me["sm_net"] - next_lowest[0]["sm_net"]))
        tile2_sub = "Lowest of the %d presidencies with data at this point, %d points below %s." % (
            n_ranked, gap, dek_name(next_lowest[0]))
    else:
        tile2_sub = "Ranked by net approval at the same point in each presidency, highest first."
    ties = (" One other poll tied it." if my_low["worst_ties"] == 1 else
            (" %d other polls tied it." % my_low["worst_ties"] if my_low["worst_ties"] > 1 else ""))
    tile3_sub = "Reached in %s. Worst single poll %d%% approve, %d%% disapprove (%s), %s, %s.%s" % (
        my_low["sm_low_date"], my_low["worst_app"], my_low["worst_dis"], fmt_net(my_low["worst_net"]),
        my_low["worst_pollster"], my_low["worst_date"], ties)
    out_of_office = [s["label"] for s in summary if not s["in_office"]]
    ooo = ("Not ranked because their terms had ended by day %d, %s." % (anchor, ", ".join(out_of_office))
           if out_of_office else "")
    top_pollsters = ", ".join(k for k, _ in pollsters if k not in ("Gallup", "Not labeled"))
    return {
        "YEAR": str(as_of.year),
        "DEK": dek,
        "TILE1_LABEL": esc("Trump, 2nd term, net approval on day %d" % anchor),
        "TILE1_VALUE": esc(net),
        "TILE1_SUB": esc(tile1_sub),
        "TILE2_LABEL": esc("Rank at day %d" % anchor),
        "TILE2_VALUE": esc("%d of %d" % (me["rank"], n_ranked)),
        "TILE2_SUB": esc(tile2_sub),
        "TILE3_LABEL": esc("Lowest smoothed reading so far"),
        "TILE3_VALUE": esc(fmt_net(my_low["sm_low"])),
        "TILE3_SUB": esc(tile3_sub),
        "ANCHOR": str(anchor),
        "AS_OF_LONG": esc(long_date(as_of)),
        "AS_OF_SHORT": esc(short_date(as_of)),
        "BUILT": esc(long_date(built)),
        "N_POLLS": str(n_subj),
        "N_EXCLUDED": str(n_excl),
        "OUT_OF_OFFICE": esc(ooo),
        "POLLSTERS": esc(top_pollsters),
        "LOW_RANK": str(low_rank),
    }


# ---------------------------------------------------------------- figures (static SVG for PNG export)

INK, INK2, MUTED, GRIDC, BASE = "#0b0b0b", "#52514e", "#74736d", "#e1e0d9", "#c3c2b7"
RED, BLUE, GREEN, CTX = "#e34948", "#2a78d6", "#1baf7a", "#888780"
FIG_FONT = "'Source Sans 3', 'Liberation Sans', Arial, sans-serif"


def nice_ticks(lo, hi, step):
    """Multiples of step from lo to hi, so zero is always a tick when it is in range."""
    first = int(math.ceil(lo / float(step)) * step)
    return list(range(first, int(hi) + 1, step))


def _t(x, y, s, size=11, anchor="start", fill=MUTED, weight=400):
    return ('<text x="%.1f" y="%.1f" font-size="%s" text-anchor="%s" fill="%s" font-weight="%d">%s</text>'
            % (x, y, size, anchor, fill, weight, esc(s)))


def fig_trajectories(series, grid, anchor, horizon, domains):
    W, H = 680, 400
    ml, mr, mt, mb = 38, 132, 26, 40
    pw, ph = W - ml - mr, H - mt - mb
    y0, y1 = domains["net"]
    x = lambda d: ml + d / horizon * pw
    y = lambda v: mt + (y1 - v) / (y1 - y0) * ph
    o = ['<svg viewBox="0 0 %d %d" width="680" xmlns="http://www.w3.org/2000/svg" style="font-family:%s;display:block">' % (W, H, FIG_FONT)]
    o.append('<rect x="%d" y="%.1f" width="%d" height="%.1f" fill="%s" opacity="0.06"/>' % (ml, y(0), pw, y(y0) - y(0), RED))
    for tv in nice_ticks(y0, y1, 20):
        o.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke="%s" stroke-width="%s"/>' % (
            ml, ml + pw, y(tv), y(tv), BASE if tv == 0 else GRIDC, 1.5 if tv == 0 else 1))
        o.append(_t(ml - 6, y(tv) + 4, fmt_net(tv), anchor="end"))
    o.append(_t(ml + pw * 0.12, y(0) - 5, "Approve", fill=INK2, weight=600))
    o.append(_t(ml + pw * 0.12, y(0) + 13, "Disapprove", fill=INK2, weight=600))
    step_m = 3 if horizon <= 1100 else 6
    m = 0
    while m * MONTH <= horizon + 0.1:
        xx = x(m * MONTH)
        o.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke="%s"/>' % (xx, xx, mt + ph, mt + ph + 4, BASE))
        o.append(_t(xx, mt + ph + 17, str(m), anchor="middle"))
        m += step_m
    o.append(_t(ml + pw, mt + ph + 33, "Months in office", anchor="end"))
    ax = x(anchor)
    o.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke="%s" stroke-width="1"/>' % (ax, ax, mt - 4, mt + ph, INK2))
    o.append(_t(ax - 5, mt - 8, "Day %d · same point in every term" % anchor, fill=INK2, weight=600, anchor="end"))

    def path(key):
        pts = [(x(g), y(v)) for g, v in zip(grid, series[key]["net"]) if v is not None]
        at = series[key].get("at")
        if key == SUBJECT and at is not None:
            pts = [p for p in pts if p[0] < x(anchor) - 0.05] + [(x(anchor), y(at["net"]))]
        return "M" + " L".join("%.1f %.1f" % p for p in pts)

    hl = {"Trump1": BLUE, "Biden": GREEN, "Trump2": RED}
    for key in KEYS:
        if key not in hl:
            o.append('<path d="%s" fill="none" stroke="%s" stroke-width="1.4" opacity="0.5" stroke-linejoin="round"/>' % (path(key), CTX))
    for key in ("Trump1", "Biden", "Trump2"):
        o.append('<path d="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linejoin="round" stroke-linecap="round"/>' % (
            path(key), hl[key], 3 if key == "Trump2" else 2.4))
    for p in series["Trump2"]["polls"]:
        if p["day"] <= horizon and y0 <= p["net"] <= y1:
            o.append('<circle cx="%.1f" cy="%.1f" r="3" fill="%s" opacity="0.3"/>' % (x(p["day"]), y(p["net"]), RED))
    labs = []
    for key in ("Trump1", "Biden", "Trump2"):
        at = series[key].get("at")
        if at is not None:
            labs.append([key, at["net"], y(at["net"])])
    labs.sort(key=lambda t: t[2])
    ly = [t[2] for t in labs]
    for i in range(1, len(ly)):
        if ly[i] < ly[i - 1] + 16:
            ly[i] = ly[i - 1] + 16
    for (key, v, yy), l in zip(labs, ly):
        o.append('<circle cx="%.1f" cy="%.1f" r="5.5" fill="#ffffff"/><circle cx="%.1f" cy="%.1f" r="3.8" fill="%s"/>' % (ax, yy, ax, yy, hl[key]))
        if abs(l - yy) > 3:
            o.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s"/>' % (ax + 6, yy, ax + 9, l, BASE))
        o.append(_t(ax + 11, l + 4, "%s %s" % (series[key]["label"], fmt_net(v)), size=12, fill=INK, weight=600))
    o.append("</svg>")
    legend = ('<div class="legend"><span><i style="background:%s;height:3px"></i>Trump 2025</span>'
              '<span><i style="background:%s"></i>Trump 2017</span><span><i style="background:%s"></i>Biden 2021</span>'
              '<span><i style="background:%s;opacity:.6"></i>13 other presidencies, 1941 to 2009 (Gallup)</span></div>') % (RED, BLUE, GREEN, CTX)
    return legend + "".join(o)


def fig_ranking(ranked, domains):
    rowH, W = 23, 680
    ml, mr, mt, mb = 150, 60, 8, 26
    H = mt + len(ranked) * rowH + mb
    pw = W - ml - mr
    d0, d1 = domains["rank"]
    x = lambda v: ml + (v - d0) / (d1 - d0) * pw
    col = {"Trump2": RED, "Trump1": BLUE, "Biden": GREEN}
    o = ['<svg viewBox="0 0 %d %d" width="680" xmlns="http://www.w3.org/2000/svg" style="font-family:%s;display:block">' % (W, H, FIG_FONT)]
    for tv in nice_ticks(d0, d1, 20):
        o.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke="%s" stroke-width="%s"/>' % (
            x(tv), x(tv), mt, mt + len(ranked) * rowH, BASE if tv == 0 else GRIDC, 1.5 if tv == 0 else 1))
        o.append(_t(x(tv), mt + len(ranked) * rowH + 16, fmt_net(tv), anchor="middle"))
    for i, r in enumerate(ranked):
        cy = mt + i * rowH + rowH / 2
        v = r["sm_net"]
        o.append('<text x="%d" y="%.1f" font-size="12" text-anchor="end" fill="%s" font-weight="%d">%s <tspan fill="%s" font-size="11">%s</tspan></text>' % (
            ml - 8, cy + 4, INK, 600 if r["key"] == SUBJECT else 400, esc(r["label"]), MUTED, r["party"]))
        xa, xb = x(0), x(v)
        o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="14" rx="3" fill="%s" opacity="%s"/>' % (
            min(xa, xb), cy - 7, abs(xb - xa), col.get(r["key"], "#b4b2a9"), 1 if r["key"] in col else 0.85))
        o.append(_t(xb + 6 if v >= 0 else xb - 6, cy + 4, fmt_net(v), size=12, fill=INK, weight=600,
                    anchor="start" if v >= 0 else "end"))
    o.append("</svg>")
    return "".join(o)


def fig_lows(lows_sorted, domains):
    W = 680
    ml, mr, mt, mb = 150, 236, 30, 28
    rowH = 24
    H = mt + len(lows_sorted) * rowH + mb
    pw = W - ml - mr
    d0, d1 = domains["lows"]
    x = lambda v: ml + (v - d0) / (d1 - d0) * pw
    o = ['<svg viewBox="0 0 %d %d" width="680" xmlns="http://www.w3.org/2000/svg" style="font-family:%s;display:block">' % (W, H, FIG_FONT)]
    for tv in nice_ticks(d0, d1, 20):
        o.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" stroke="%s" stroke-width="%s"/>' % (
            x(tv), x(tv), mt - 6, mt + len(lows_sorted) * rowH, BASE if tv == 0 else GRIDC, 1.5 if tv == 0 else 1))
        o.append(_t(x(tv), mt + len(lows_sorted) * rowH + 16, fmt_net(tv), anchor="middle"))
    lx = ml - 2
    o.append('<circle cx="%d" cy="%d" r="4.5" fill="%s"/>' % (lx + 5, mt - 16, CTX) + _t(lx + 14, mt - 12, "Lowest smoothed reading", fill=INK2))
    o.append('<circle cx="%d" cy="%d" r="4" fill="#ffffff" stroke="%s" stroke-width="1.6"/>' % (lx + 170, mt - 16, CTX) + _t(lx + 179, mt - 12, "Single worst poll", fill=INK2))
    o.append(_t(ml + pw + 10, mt - 12, "Worst single poll, and when", fill=INK2))
    for i, r in enumerate(lows_sorted):
        cy = mt + i * rowH + rowH / 2
        sub = r["key"] == SUBJECT
        c = RED if sub else CTX
        o.append('<text x="%d" y="%.1f" font-size="12" text-anchor="end" fill="%s" font-weight="%d">%s <tspan fill="%s" font-size="11">%s</tspan></text>' % (
            ml - 8, cy + 4, INK, 600 if sub else 400, esc(r["label"]), MUTED, r["party"]))
        xa, xb = x(r["sm_low"]), x(r["worst_net"])
        o.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke="%s" stroke-width="2" opacity="%s"/>' % (xa, xb, cy, cy, c, 1 if sub else 0.55))
        o.append('<circle cx="%.1f" cy="%.1f" r="4" fill="#ffffff" stroke="%s" stroke-width="1.8"/>' % (xb, cy, c))
        o.append('<circle cx="%.1f" cy="%.1f" r="5" fill="%s"/>' % (xa, cy, c))
        right = xa > xb and r["sm_low"] < 30
        o.append(_t(xa + 9 if right else min(xa, xb) - 9, cy + 4, fmt_net(r["sm_low"]), size=12, fill=INK, weight=600,
                    anchor="start" if right else "end"))
        o.append(_t(ml + pw + 10, cy + 4, "%d/%d (%s), %s, mo %d" % (r["worst_app"], r["worst_dis"], fmt_net(r["worst_net"]),
                                                                    r["worst_date"], rnd(r["worst_month"])), fill=INK2))
    o.append("</svg>")
    return "".join(o)


FIG_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600&display=swap">
<style>
 html,body{margin:0;background:#ffffff}
 #fig{width:680px;padding:22px 20px 18px;background:#ffffff;font-family:%(font)s;color:#0b0b0b}
 h1{font-size:19px;font-weight:600;margin:0 0 4px;line-height:1.25}
 .sub{font-size:13.5px;color:#52514e;margin:0 0 12px;line-height:1.4}
 .note{font-size:11.5px;color:#74736d;margin:12px 0 0;line-height:1.4}
 .legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:#52514e;margin:0 0 6px}
 .legend span{display:flex;align-items:center;gap:6px}
 .legend i{display:inline-block;width:16px;height:2px;border-radius:2px}
 svg text{paint-order:stroke;stroke:#ffffff;stroke-width:3.5px;stroke-linejoin:round}
</style></head><body><div id="fig"><h1>%(title)s</h1><p class="sub">%(sub)s</p>%(body)s<p class="note">%(note)s</p></div></body></html>"""


def write_figures(fig_dir, series, ranked, lows_sorted, grid, anchor, horizon, domains, as_of, me):
    note = ("Data from Gallup via the American Presidency Project, UC Santa Barbara. Trump's second term uses Gallup "
            "through December 2025 and other all-adult polls after Gallup ended its series. Data through %s." % long_date(as_of))
    subj_low = next(l for l in lows_sorted if l["key"] == SUBJECT)
    figs = [
        ("fig1", "%s Net approval by months in office.png" % as_of.isoformat(),
         "Net approval by months in office, presidencies since 1941",
         "Smoothed Gallup readings for each presidency, by months since it began. Dots are individual polls behind "
         "Trump's second-term line. The vertical rule marks day %d." % anchor,
         fig_trajectories(series, grid, anchor, horizon, domains), note),
        ("fig2", "%s Net approval at day %d by president.png" % (as_of.isoformat(), anchor),
         "Net approval at day %d of each presidency" % anchor,
         "Smoothed Gallup readings at the same point in every term. Day %d of Trump's second term was %s." % (anchor, long_date(as_of)),
         fig_ranking(ranked, domains), note),
        ("fig3", "%s Lowest net approval by president.png" % as_of.isoformat(),
         "Lowest net approval reached in each presidency",
         "Gallup readings over each full tenure, sorted by the lowest smoothed reading. Trump's second term covers "
         "January 2025 to %s." % long_date(as_of),
         fig_lows(lows_sorted, domains),
         "Data from Gallup via the American Presidency Project, UC Santa Barbara. Trump's second term uses Gallup through "
         "December 2025 and other all-adult polls after Gallup ended its series, and his worst single poll is %s. The archive "
         "covers Roosevelt from 1941 to 1943 only. Data through %s." % (subj_low["worst_pollster"], long_date(as_of))),
    ]
    manifest = []
    for fid, png, title, sub, body, nt in figs:
        open(os.path.join(fig_dir, fid + ".html"), "w", encoding="utf-8").write(
            FIG_PAGE % dict(font=FIG_FONT, title=esc(title), sub=esc(sub), body=body, note=esc(nt)))
        manifest.append(dict(html=fid + ".html", png=png))
    json.dump(manifest, open(os.path.join(fig_dir, "manifest.json"), "w"), indent=2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--cutoff")
    ap.add_argument("--history")
    ap.add_argument("--template")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--note")
    args = ap.parse_args()
    try:
        code = build(args)
    except DataProblem as e:
        print("DATA_PROBLEM %s" % e)
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
