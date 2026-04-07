"""Generate a Sankey diagram of the job search pipeline funnel.

Queries Supabase for counts at each stage:
  Sources → Location Filter → Title Filter → Location Buckets → Scores → Applied → Outcome

Outputs an interactive HTML file in reports/.
"""

import json
import os
from datetime import datetime

import requests
from dotenv import load_dotenv

load_dotenv()

SUPABASE_ACCESS_TOKEN = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
PROJECT_REF = "your-project-ref"


def run_sql(sql: str):
    """Execute SQL via Supabase Management API and return result."""
    resp = requests.post(
        f"https://api.supabase.com/v1/projects/{PROJECT_REF}/database/query",
        headers={
            "Authorization": f"Bearer {SUPABASE_ACCESS_TOKEN}",
            "Content-Type": "application/json",
        },
        json={"query": sql},
    )
    resp.raise_for_status()
    return resp.json()


def fetch_all_data() -> dict:
    """Fetch all counts needed for the Sankey diagram."""
    sql = """
    SELECT json_build_object(
        'total_visible', count(*) FILTER (WHERE is_hidden = false),
        'total_all', count(*),
        'hidden', count(*) FILTER (WHERE is_hidden = true),

        -- By source (visible only)
        'src_greenhouse', count(*) FILTER (WHERE is_hidden = false AND source = 'greenhouse_api'),
        'src_lever', count(*) FILTER (WHERE is_hidden = false AND source = 'lever_api'),
        'src_ashby', count(*) FILTER (WHERE is_hidden = false AND source = 'ashby_api'),
        'src_workday', count(*) FILTER (WHERE is_hidden = false AND source = 'workday_api'),
        'src_builtin', count(*) FILTER (WHERE is_hidden = false AND source = 'builtin'),
        'src_chiefofstaff', count(*) FILTER (WHERE is_hidden = false AND source = 'chiefofstaff_network'),
        'src_wellfound', count(*) FILTER (WHERE is_hidden = false AND source = 'wellfound_api'),
        'src_yc', count(*) FILTER (WHERE is_hidden = false AND source = 'yc_discovered'),
        'src_other', count(*) FILTER (WHERE is_hidden = false AND source NOT IN (
            'greenhouse_api','lever_api','ashby_api','workday_api',
            'builtin','chiefofstaff_network','wellfound_api','yc_discovered'
        )),

        -- Location filter (visible only)
        'no_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NULL),
        'has_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL),

        -- Title filter (among location-pass, visible)
        'fails_title', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND passes_title_filter = false),
        'passes_title', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true)),

        -- Per-bucket totals (title-pass, visible)
        'au_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true)),
        'rm_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true)),
        'sf_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true)),
        'se_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true)),

        -- Per-bucket score tiers (title-pass, visible)
        'au_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
        'au_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
        'au_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
        'au_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
        'au_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score IS NULL),

        'rm_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
        'rm_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
        'rm_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
        'rm_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
        'rm_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score IS NULL),

        'sf_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
        'sf_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
        'sf_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
        'sf_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
        'sf_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score IS NULL),

        'se_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
        'se_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
        'se_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
        'se_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
        'se_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score IS NULL)
    ) AS data
    FROM jobs;
    """
    rows = run_sql(sql)
    funnel = rows[0]["data"] if rows else {}

    # Application stages
    sql_apps = """
    SELECT json_build_object(
        'total', count(*),
        'saved', count(*) FILTER (WHERE stage = 'saved'),
        'applied', count(*) FILTER (WHERE stage = 'applied'),
        'rejected', count(*) FILTER (WHERE stage = 'rejected'),
        'offer', count(*) FILTER (WHERE stage = 'offer'),
        'closed', count(*) FILTER (WHERE stage = 'closed')
    ) AS data
    FROM applications;
    """
    rows2 = run_sql(sql_apps)
    apps = rows2[0]["data"] if rows2 else {}

    # Application score distribution (actual, not estimated)
    sql_app_scores = """
    SELECT
        CASE
            WHEN j.resume_fit_score BETWEEN 9 AND 10 THEN 's910'
            WHEN j.resume_fit_score BETWEEN 7 AND 8 THEN 's78'
            WHEN j.resume_fit_score = 6 THEN 's6'
            WHEN j.resume_fit_score BETWEEN 1 AND 5 THEN 's15'
            ELSE 'unscored'
        END AS tier,
        count(*) AS cnt
    FROM applications a
    JOIN jobs j ON j.id = a.job_id
    GROUP BY 1;
    """
    rows3 = run_sql(sql_app_scores)
    app_scores = {row["tier"]: row["cnt"] for row in rows3}

    return {"funnel": funnel, "apps": apps, "app_scores": app_scores}


# ── Palette ──────────────────────────────────────────────────────────
_C = {
    "source":       "#5B8DB8",
    "source_minor": "#8BADC4",
    "pass":         "#3A9A5B",
    "drop":         "#D4645C",
    "muted":        "#BFBFBF",
    "austin":       "#E8873A",
    "remote":       "#6E8BA6",
    "sfny":         "#D4A843",
    "seattle":      "#5BA8A0",
    "score_weak":   "#D4645C",
    "score_mid":    "#D4A843",
    "score_good":   "#3A9A5B",
    "score_great":  "#2E6B9E",
    "unscored":     "#BFBFBF",
    "applied":      "#7B68AE",
    "waiting":      "#B0A3D4",
    "rejected":     "#D4645C",
    "offer":        "#3A9A5B",
    "closed":       "#BFBFBF",
}


def _rgba(hex_color: str, alpha: float = 0.4) -> str:
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _label(name: str, count: int, pct: float | None = None) -> str:
    s = f"{name}  ({count:,}"
    if pct is not None:
        s += f" · {pct:.0f}%"
    return s + ")"


def build_sankey(data: dict):
    """Build Sankey diagram with explicit positioning, counts on labels, and
    a separate application-stage callout to handle the scale difference."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    f = data["funnel"]
    a = data["apps"]
    asc = data.get("app_scores", {})

    total = f.get("total_visible", 0)
    has_loc = f.get("has_location", 0)
    no_loc = f.get("no_location", 0)
    passes_title = f.get("passes_title", 0)
    fails_title = f.get("fails_title", 0)

    au = f.get("au_total", 0)
    rm = f.get("rm_total", 0)
    sf = f.get("sf_total", 0)
    se = f.get("se_total", 0)

    apps_total = a.get("total", 0)
    app_applied = a.get("applied", 0)
    app_saved = a.get("saved", 0)
    app_rejected = a.get("rejected", 0)
    app_offer = a.get("offer", 0)
    app_closed = a.get("closed", 0)
    app_waiting = app_applied + app_saved

    # Actual application-to-score tier mapping
    app_from_s910 = asc.get("s910", 0)
    app_from_s78 = asc.get("s78", 0)
    app_from_s6 = asc.get("s6", 0)
    app_from_s15 = asc.get("s15", 0)
    app_from_unscored = asc.get("unscored", 0)

    # Source data (filter out zeros)
    sources_raw = [
        ("Greenhouse",   f.get("src_greenhouse", 0), _C["source"]),
        ("Lever",        f.get("src_lever", 0),      _C["source"]),
        ("Ashby",        f.get("src_ashby", 0),      _C["source"]),
        ("Workday",      f.get("src_workday", 0),    _C["source_minor"]),
        ("BuiltIn",      f.get("src_builtin", 0),    _C["source_minor"]),
        ("CoS Network",  f.get("src_chiefofstaff", 0), _C["source_minor"]),
        ("Other",        f.get("src_other", 0),       _C["muted"]),
    ]
    sources = [(name, count, color) for name, count, color in sources_raw if count > 0]

    # ── Build node list ──
    nodes = []
    node_colors = []
    node_x = []
    node_y = []
    idx = {}

    def add_node(key, label, color, x, y):
        idx[key] = len(nodes)
        nodes.append(label)
        node_colors.append(color)
        node_x.append(x)
        node_y.append(y)

    # Column x-positions
    X_SRC   = 0.001
    X_ALL   = 0.14
    X_LOC   = 0.28
    X_TITLE = 0.42
    X_BKT   = 0.56
    X_SCORE = 0.72
    X_APP   = 0.86
    X_OUT   = 0.999

    # Sources
    n = len(sources)
    for i, (name, count, color) in enumerate(sources):
        y = 0.05 + 0.90 * i / max(n - 1, 1) if n > 1 else 0.5
        add_node(f"s{i}", _label(name, count), color, X_SRC, y)

    # All visible
    add_node("all", _label("Visible Jobs", total), _C["pass"], X_ALL, 0.42)

    # Location filter
    loc_pct = has_loc / total * 100 if total else 0
    add_node("loc_y", _label("Has Location", has_loc, loc_pct), _C["pass"], X_LOC, 0.32)
    add_node("loc_n", _label("No Location", no_loc), _C["drop"], X_LOC, 0.88)

    # Title filter
    title_pct = passes_title / has_loc * 100 if has_loc else 0
    add_node("ttl_y", _label("Title Pass", passes_title, title_pct), _C["pass"], X_TITLE, 0.28)
    add_node("ttl_n", _label("Title Fail", fails_title), _C["drop"], X_TITLE, 0.82)

    # Buckets
    for bkey, bname, bcount, bcolor, by in [
        ("b_au", "Austin",  au, _C["austin"], 0.08),
        ("b_rm", "Remote",  rm, _C["remote"], 0.28),
        ("b_sf", "SF / NY", sf, _C["sfny"], 0.52),
        ("b_se", "Seattle", se, _C["seattle"], 0.76),
    ]:
        bpct = bcount / passes_title * 100 if passes_title else 0
        add_node(bkey, _label(bname, bcount, bpct), bcolor, X_BKT, by)

    # Score tiers
    total_unscored = f.get("au_unscored", 0) + f.get("rm_unscored", 0) + f.get("sf_unscored", 0) + f.get("se_unscored", 0)
    total_s15 = f.get("au_s15", 0) + f.get("rm_s15", 0) + f.get("sf_s15", 0) + f.get("se_s15", 0)
    total_s6 = f.get("au_s6", 0) + f.get("rm_s6", 0) + f.get("sf_s6", 0) + f.get("se_s6", 0)
    total_s78 = f.get("au_s78", 0) + f.get("rm_s78", 0) + f.get("sf_s78", 0) + f.get("se_s78", 0)
    total_s910 = f.get("au_s910", 0) + f.get("rm_s910", 0) + f.get("sf_s910", 0) + f.get("se_s910", 0)
    scored = total_s15 + total_s6 + total_s78 + total_s910

    for skey, sname, scount, scolor, sy in [
        ("sc910", "Score 9-10",  total_s910,    _C["score_great"], 0.05),
        ("sc78",  "Score 7-8",   total_s78,     _C["score_good"],  0.25),
        ("sc6",   "Score 6",     total_s6,      _C["score_mid"],   0.48),
        ("sc15",  "Score 1-5",   total_s15,     _C["score_weak"],  0.62),
        ("scna",  "Unscored",    total_unscored, _C["unscored"],   0.85),
    ]:
        spct = scount / passes_title * 100 if passes_title else 0
        add_node(skey, _label(sname, scount, spct), scolor, X_SCORE, sy)

    # Applications & outcomes
    add_node("app", _label("Applied", apps_total), _C["applied"], X_APP, 0.20)

    outcome_nodes = [
        ("o_rej",  "Rejected", app_rejected, _C["rejected"], 0.08),
        ("o_wait", "Waiting",  app_waiting,  _C["waiting"],  0.22),
        ("o_offer","Offer",    app_offer,    _C["offer"],    0.36),
        ("o_close","Closed",   app_closed,   _C["closed"],   0.50),
    ]
    for okey, oname, ocount, ocolor, oy in outcome_nodes:
        if ocount > 0:
            add_node(okey, _label(oname, ocount), ocolor, X_OUT, oy)

    # ── Links ──
    lsrc, ltgt, lval, lcol = [], [], [], []

    def link(sk, tk, v, color=None):
        if v <= 0 or sk not in idx or tk not in idx:
            return
        lsrc.append(idx[sk])
        ltgt.append(idx[tk])
        lval.append(v)
        lcol.append(_rgba(color or node_colors[idx[tk]], 0.35))

    # Sources → All
    for i, (_, count, color) in enumerate(sources):
        link(f"s{i}", "all", count, color)

    # All → Location
    link("all", "loc_y", has_loc, _C["pass"])
    link("all", "loc_n", no_loc, _C["drop"])

    # Location → Title
    link("loc_y", "ttl_y", passes_title, _C["pass"])
    link("loc_y", "ttl_n", fails_title, _C["drop"])

    # Title → Buckets
    link("ttl_y", "b_au", au, _C["austin"])
    link("ttl_y", "b_rm", rm, _C["remote"])
    link("ttl_y", "b_sf", sf, _C["sfny"])
    link("ttl_y", "b_se", se, _C["seattle"])

    # Buckets → Scores (actual per-bucket data)
    for bkey, prefix in [("b_au", "au"), ("b_rm", "rm"), ("b_sf", "sf"), ("b_se", "se")]:
        for skey, suffix, sc in [
            ("sc910", "s910", _C["score_great"]),
            ("sc78",  "s78",  _C["score_good"]),
            ("sc6",   "s6",   _C["score_mid"]),
            ("sc15",  "s15",  _C["score_weak"]),
            ("scna",  "unscored", _C["unscored"]),
        ]:
            link(bkey, skey, f.get(f"{prefix}_{suffix}", 0), sc)

    # Scores → Applied (actual distribution from joined query)
    link("sc910", "app", app_from_s910, _C["applied"])
    link("sc78",  "app", app_from_s78,  _C["applied"])
    link("sc6",   "app", app_from_s6,   _C["applied"])
    link("sc15",  "app", app_from_s15,  _C["applied"])
    link("scna",  "app", app_from_unscored, _C["applied"])

    # Applied → Outcomes
    link("app", "o_rej",   app_rejected, _C["rejected"])
    link("app", "o_wait",  app_waiting,  _C["waiting"])
    link("app", "o_offer", app_offer,    _C["offer"])
    link("app", "o_close", app_closed,   _C["closed"])

    # ── Column headers as annotations ──
    today = datetime.now().strftime("%B %d, %Y")
    hidden = f.get("hidden", 0)
    conversion = apps_total / total * 100 if total else 0
    heard_back = app_rejected + app_offer
    response_rate = heard_back / apps_total * 100 if apps_total else 0

    col_headers = [
        (X_SRC + 0.04, "SOURCES"),
        (X_ALL,        "ALL JOBS"),
        (X_LOC,        "LOCATION"),
        (X_TITLE,      "TITLE"),
        (X_BKT,        "MARKET"),
        (X_SCORE,      "FIT SCORE"),
        (X_APP,        "APPLIED"),
        (X_OUT,        "OUTCOME"),
    ]

    annotations = []
    for x, text in col_headers:
        annotations.append(dict(
            x=x, y=1.06, text=f"<b>{text}</b>", showarrow=False,
            font=dict(size=11, color="#888", family="Inter, sans-serif"),
            xref="paper", yref="paper", xanchor="center",
        ))

    # Hero metrics bar
    metrics_text = (
        f"<b>{total:,}</b> visible  →  "
        f"<b>{passes_title:,}</b> qualified  →  "
        f"<b>{scored:,}</b> scored  →  "
        f"<b>{apps_total}</b> applied  →  "
        f"<b>{heard_back}</b> heard back"
        f"&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;"
        f"Overall: <b>{conversion:.1f}%</b> apply rate · <b>{response_rate:.0f}%</b> response rate"
    )
    annotations.append(dict(
        x=0.5, y=-0.06, text=metrics_text, showarrow=False,
        font=dict(size=12, color="#555", family="Inter, sans-serif"),
        xref="paper", yref="paper", xanchor="center",
    ))

    # ── Figure ──
    fig = go.Figure(data=[go.Sankey(
        arrangement="snap",
        node=dict(
            pad=18,
            thickness=20,
            line=dict(color="#444", width=0.3),
            label=nodes,
            color=node_colors,
            x=node_x,
            y=node_y,
        ),
        link=dict(
            source=lsrc,
            target=ltgt,
            value=lval,
            color=lcol,
        ),
    )])

    fig.update_layout(
        title=dict(
            text=(
                f"<b>Job Search Pipeline</b>"
                f"<br><span style='font-size:13px;color:#888'>"
                f"{today} · {f.get('total_all', 0):,} total jobs · "
                f"{hidden:,} hidden excluded"
                f"</span>"
            ),
            x=0.01,
            font=dict(size=20, family="Inter, -apple-system, sans-serif"),
        ),
        font=dict(size=12, family="Inter, -apple-system, sans-serif"),
        plot_bgcolor="white",
        paper_bgcolor="white",
        width=1500,
        height=850,
        margin=dict(l=10, r=10, t=90, b=60),
        annotations=annotations,
    )

    return fig


def main():
    print("Fetching pipeline data from Supabase...")
    data = fetch_all_data()
    f = data["funnel"]
    a = data["apps"]
    asc = data.get("app_scores", {})

    print(f"  Visible jobs:     {f.get('total_visible', '?'):,}")
    print(f"  Hidden:           {f.get('hidden', '?'):,}")
    print(f"  Applications:     {a.get('total', '?')}")
    print(f"  App score tiers:  {asc}")

    out_dir = os.path.join(os.path.dirname(__file__), "..", "reports")
    os.makedirs(out_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    data_path = os.path.join(out_dir, f"sankey_data_{ts}.json")
    with open(data_path, "w") as fout:
        json.dump(data, fout, indent=2)
    print(f"  Raw data: {data_path}")

    print("Building Sankey diagram...")
    fig = build_sankey(data)

    html_path = os.path.join(out_dir, f"sankey_pipeline_{ts}.html")
    fig.write_html(html_path, auto_open=False)
    print(f"  Saved:  {html_path}")

    latest_path = os.path.join(out_dir, "sankey_pipeline_latest.html")
    fig.write_html(latest_path, auto_open=False)
    print(f"  Latest: {latest_path}")

    import webbrowser
    webbrowser.open(f"file:///{os.path.abspath(latest_path)}")
    print("Done!")


if __name__ == "__main__":
    main()
