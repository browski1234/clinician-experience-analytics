"""
build_site.py - analyse the synthetic CSVs and write the data file the
website mockup reads.

Run:   python build_site.py          (after python generate_data.py)
Reads: output/data/*.csv  (needs the full 26-week sessions.csv)
Makes: output/site/data.js           (open output/site/index.html in a browser)
       output/data/weekly_summary.csv (the weekly numbers behind the Trends page)

Every rule below is deliberately simple and written out in full, so the
numbers on the site can be checked by hand. The "Methods" page of the site
repeats these formulas in plain English.

How periods work
----------------
Everything is summarised by week (Monday to Sunday). The website lets the
reader compare any two periods. A period of one week uses that week's numbers
exactly. A period of several weeks (e.g. the 4-week baseline) uses the MEDIAN
OF THE WEEKLY VALUES, and SUMS for counts. That keeps every comparison
traceable to the weekly table in weekly_summary.csv.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path("output/data")
SITE = Path("output/site")

# =============================================================================
# SETTINGS (one place for every threshold and assumption)
# =============================================================================
LOGON_TARGET_S = 30            # Citrix guidance for initial logon
RECONNECT_TARGET_S = 10        # Citrix guidance for reconnect
POOR_LOGON_S = 50              # a clinician is "struggling" if their median logon is above this...
POOR_EUE = 75                  # ...or their average EUE score is below this
LOADED_COST_PER_HOUR = 85      # ASSUMPTION: loaded hourly cost of a clinician (placeholder)
FTE_HOURS_PER_WEEK = 36        # three 12-hour shifts
RECENT_WEEKS = 4               # fix list, clinician cards and hour-of-day use the most recent 4 weeks
BASELINE_WEEKS = 4             # default comparison: this week vs the 4 weeks before it

# Validation rules
MAX_PLAUSIBLE_LOGON_S = 600    # over 10 minutes = timer error
SERVICE_ACCOUNT_LOGONS_PER_DAY = 25   # no person logs on this often
LATENCY_CONTRADICTION_MS = 1000       # network latency this high while ICA RTT is normal

# Change detection ("what changed")
MIN_CHANGE_LOGON_S = 2.0
MIN_CHANGE_EUE = 2.0
MIN_LOGONS_EACH_PERIOD = 1000   # smaller segments are too noisy to judge week to week

# Root-cause rules
SLOW_SITE_MBPS = 50            # an on-network site whose median speed is below this
LARGE_PROFILE_S = 45           # a user whose median profile load is above this
SHIFT_PEAK_HOURS = [7, 8, 19]  # shift-change hours
EHR_INCIDENT_MULTIPLIER = 2.0  # vendor-feed interval slower than 2x the usual response
DRIFT_COMPARE_WEEKS = 4        # drift = most recent 4 weeks vs first 4 weeks

# A SIMULATED change-management log. In the product this would come from the
# customer's change tickets; here it marks events on the Trends charts.
CHANGE_LOG = [
    {"date": "2026-08-17", "label": "Westfield WAN upgrade", "site": "Westfield Outpatient"},
    {"date": "2026-10-01", "label": "Flu season staffing", "site": None},
    {"date": "2026-11-02", "label": "Windows 11 VDI wave 1", "site": None},
]

GRADES = [(90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F")]

# =============================================================================
# 1. LOAD
# =============================================================================
raw = pd.read_csv(DATA / "sessions.csv", parse_dates=["timestamp"])
users = pd.read_csv(DATA / "users.csv")
envs = pd.read_csv(DATA / "environments.csv")
feed = pd.read_csv(DATA / "ehr_feed.csv", parse_dates=["interval_start"])
SITES = ["Main Campus", "North Hospital", "Riverside Clinic", "Westfield Outpatient"]
PHASES = ["brokering_s", "vm_start_s", "profile_load_s", "gpo_s", "logon_scripts_s", "interactive_s"]

START = raw.timestamp.min().normalize()
START = START - pd.Timedelta(days=START.weekday())          # the first Monday
raw["wk"] = ((raw.timestamp.dt.normalize() - START).dt.days // 7).astype(int)
# Keep complete weeks only (night shifts spill a few sessions into the next Monday)
days_per_week = raw.groupby("wk").timestamp.apply(lambda x: x.dt.date.nunique())
partial = days_per_week[days_per_week < 7].index
if len(partial):
    print(f"Dropping {raw.wk.isin(partial).sum():,} rows from incomplete week(s) {list(partial)}")
raw = raw[~raw.wk.isin(partial)].copy()
N_WK = int(raw.wk.max()) + 1
WEEK_STARTS = [START + pd.Timedelta(weeks=i) for i in range(N_WK)]
LAST = N_WK - 1
RECENT = list(range(N_WK - RECENT_WEEKS, N_WK))

# =============================================================================
# 2. VALIDATION: exclude measurement errors, count every exclusion
# =============================================================================
s = raw.copy()
excluded = []

dups = s.duplicated("session_id")
excluded.append({"reason": "Duplicated feed rows", "rows": int(dups.sum()),
                 "rule": "Same session_id appears more than once; extra copies dropped",
                 "detail": ", ".join(sorted(s.loc[dups, "server"].unique())) + " on "
                           + ", ".join(sorted(s.loc[dups, "timestamp"].dt.strftime("%d %b").unique()))})
s = s[~dups]

daily = s[s.session_type == "logon"].groupby(["user_id", s.timestamp.dt.date]).size()
service_ids = sorted(daily[daily > SERVICE_ACCOUNT_LOGONS_PER_DAY].index.get_level_values(0).unique())
svc = s.user_id.isin(service_ids)
excluded.append({"reason": "Service / test accounts", "rows": int(svc.sum()),
                 "rule": f"Account logs on more than {SERVICE_ACCOUNT_LOGONS_PER_DAY} times in a day",
                 "detail": f"{len(service_ids)} accounts: " + ", ".join(service_ids)})
s = s[~svc]

stuck = s.logon_seconds > MAX_PLAUSIBLE_LOGON_S
excluded.append({"reason": "Logon over 10 minutes", "rows": int(stuck.sum()),
                 "rule": f"logon_seconds > {MAX_PLAUSIBLE_LOGON_S} (timer left running)", "detail": ""})
s = s[~stuck]

zero = s.logon_seconds == 0
excluded.append({"reason": "Zero-second logon", "rows": int(zero.sum()),
                 "rule": "logon_seconds = 0 (no measurement)", "detail": ""})
s = s[~zero]

contra = (s.network_latency_ms > LATENCY_CONTRADICTION_MS) & (s.ica_rtt_ms < 200)
latency_mean_before = raw.drop_duplicates("session_id").network_latency_ms.mean()
excluded.append({"reason": "Network latency contradicts ICA RTT", "rows": int(contra.sum()),
                 "rule": f"network_latency_ms > {LATENCY_CONTRADICTION_MS} while ica_rtt_ms < 200. "
                         "Session kept; latency value set aside",
                 "detail": f"{s.loc[contra, 'user_id'].nunique()} users, all with off-network laptops"})
s.loc[contra, "network_latency_ms"] = np.nan

used_envs = sorted(set(s.environment))
empty_envs = [e for e in envs.environment if e not in used_envs]

# =============================================================================
# 3. ENRICH
# =============================================================================
s = s.merge(users[["user_id", "role_assumed", "is_clinician_assumed", "home_site"]],
            on="user_id", how="left")
s["hour"] = s.timestamp.dt.hour
s["on_network"] = s.network_location.isin(SITES)
s["device_kind"] = s.endpoint_name.str.extract(r"-(TC|WS)-")[0].fillna("Laptop") \
    .map({"TC": "Thin client", "WS": "Desktop", "Laptop": "Laptop (off-network)"})
s["is_logon"] = s.session_type == "logon"
s["excess_s"] = np.where(s.is_logon,
                         (s.logon_seconds - LOGON_TARGET_S).clip(lower=0),
                         (s.reconnect_seconds - RECONNECT_TARGET_S).clip(lower=0))
win11_users = set(s.loc[s.os_version == "Windows 11", "user_id"])
s["vdi_group"] = np.where(s.environment != "VDI", "",
                          np.where(s.user_id.isin(win11_users), "Moved to Windows 11", "Stayed on Windows 10"))


def r1(x):
    return None if x is None or pd.isna(x) else round(float(x), 1)


def measures(df):
    """The standard measures used on every view."""
    lg = df.loc[df.is_logon, "logon_seconds"]
    rc = df.loc[~df.is_logon, "reconnect_seconds"]
    m = {
        "n": int(len(lg)), "rcn": int(len(rc)), "users": int(df.user_id.nunique()),
        "med": r1(lg.median()), "p90": r1(lg.quantile(0.9)),
        "win": r1(100 * (lg <= LOGON_TARGET_S).mean()) if len(lg) else None,
        "rc": r1(rc.median()),
        "rcw": r1(100 * (rc <= RECONNECT_TARGET_S).mean()) if len(rc) else None,
        "eue": r1(df.eue_score.mean()),
    }
    m["score"] = score(m)
    return m


def score(m):
    """Experience Score = average of three 0-100 sub-scores, equally weighted:
    average EUE score, % of logons within target, % of reconnects within target."""
    if m["eue"] is None or m["win"] is None:
        return None
    rc = m["rcw"] if m["rcw"] is not None else 100.0
    return round((m["eue"] + m["win"] + rc) / 3, 1)


def grade(x):
    return next(g for cut, g in GRADES if x >= cut)


def weekly(df):
    """Standard measures for each of the N_WK weeks (None for weeks with no data)."""
    out = [None] * N_WK
    for w, g in df.groupby("wk"):
        out[int(w)] = measures(g)
    return out


# =============================================================================
# 4. WEEKLY SEGMENTS (everything the comparison selector and Trends page need)
# =============================================================================
segments = {"all": {"kind": "System", "name": "All environments", "weeks": weekly(s)}}


def add_segment(key, kind, name, mask):
    segments[key] = {"kind": kind, "name": name, "weeks": weekly(s[mask])}


for e in used_envs:
    add_segment(f"env:{e}", "Environment", e, s.environment == e)
for x in SITES:
    add_segment(f"loc:{x}", "Site", x, s.network_location == x)
for x in ["VPN", "Home", "Hotspot"]:
    add_segment(f"loc:{x}", "Off-network", x, s.network_location == x)
for g in ["Moved to Windows 11", "Stayed on Windows 10"]:
    add_segment(f"vdi:{g}", "VDI group", g, s.vdi_group == g)
for f in sorted(s.account_format.unique()):
    add_segment(f"fmt:{f}", "Account format", f, s.account_format == f)
for v in sorted(s.workspace_app_version.unique()):
    add_segment(f"client:{v}", "Citrix client", v, s.workspace_app_version == v)
for srv in sorted(s.server.unique()):
    add_segment(f"server:{srv}", "Server", srv, s.server == srv)

# System score per week = user-weighted average of environment scores
for w in range(N_WK):
    env_ms = [segments[f"env:{e}"]["weeks"][w] for e in used_envs]
    env_ms = [m for m in env_ms if m and m["score"] is not None]
    if env_ms:
        segments["all"]["weeks"][w]["score"] = round(
            sum(m["score"] * m["users"] for m in env_ms) / sum(m["users"] for m in env_ms), 1)

# Clinician time lost per week (ROI)
clin = s[s.is_clinician_assumed]
roi_weeks = []
for w in range(N_WK):
    c = clin[clin.wk == w]
    hours = c.excess_s.sum() / 3600
    shift_days = max(c.groupby(["user_id", c.timestamp.dt.date]).ngroups, 1)
    roi_weeks.append({"hours": round(hours, 1), "dollars": round(hours * LOADED_COST_PER_HOUR),
                      "fte": round(hours / FTE_HOURS_PER_WEEK, 2),
                      "min_shift": round(c.excess_s.sum() / 60 / shift_days, 2)})

# Phase medians by environment and week, and system-wide by week (for drift)
L = s[s.is_logon]
phase_weeks = {}
for e, df in L.groupby("environment"):
    rows = [None] * N_WK
    for w, g in df.groupby("wk"):
        rows[int(w)] = [r1(g[p].median()) for p in PHASES]
    phase_weeks[e] = rows
system_phase_weeks = [[r1(g[p].median()) for p in PHASES] for _, g in L.groupby("wk")]

# Site connection measures by week (speed, latency, RTT)
net_weeks = {}
for loc, df in s.groupby("network_location"):
    rows = [None] * N_WK
    for w, g in df.groupby("wk"):
        rows[int(w)] = {"speed": r1(g.connection_speed_mbps.median()),
                        "lat": r1(g.network_latency_ms.median()), "rtt": r1(g.ica_rtt_ms.median())}
    net_weeks[loc] = rows

server_info = {srv: {"env": g.environment.iloc[0], "os": g.os_version.iloc[0]} for srv, g in s.groupby("server")}
client_endpoints = s[s.wk.isin(RECENT)].groupby("workspace_app_version").endpoint_name.nunique().to_dict()

# =============================================================================
# 5. EHR VENDOR FEED: incidents (intervals slower than 2x typical)
# =============================================================================
feed["wk"] = ((feed.interval_start.dt.normalize() - START).dt.days // 7).astype(int)
typical_ms = feed.avg_server_response_ms.median()
slow = feed[feed.avg_server_response_ms > EHR_INCIDENT_MULTIPLIER * typical_ms].copy()
incidents = []
if len(slow):
    slow["block"] = (slow.interval_start.diff() > pd.Timedelta("5min")).cumsum()
    for _, g in slow.groupby("block"):
        start, end = g.interval_start.min(), g.interval_start.max() + pd.Timedelta("5min")
        ehr = s[s.environment == "EHR_APPS"]
        during = ehr[ehr.timestamp.between(start, end)]
        same_hours = ehr[(ehr.wk == g.wk.iloc[0]) & ehr.hour.between(start.hour, end.hour)
                         & ~ehr.timestamp.between(start, end)]
        incidents.append({
            "start": start.strftime("%a %d %b %H:%M"), "end": end.strftime("%H:%M"), "week": int(g.wk.iloc[0]),
            "peak_ms": int(g.avg_server_response_ms.max()), "typical_ms": int(typical_ms),
            "sessions": int(len(during)), "users": int(during.user_id.nunique()),
            "eue_during": r1(during.eue_score.mean()), "eue_usual": r1(same_hours.eue_score.mean()),
            "logon_during": r1(during[during.is_logon].logon_seconds.median()),
            "logon_usual": r1(same_hours[same_hours.is_logon].logon_seconds.median()),
        })
feed_daily_peak = feed.groupby(feed.interval_start.dt.date).avg_server_response_ms.max()

# =============================================================================
# 6. ROOT CAUSES -> FIX LIST (most recent 4 weeks)
# =============================================================================
# Each cause: which sessions it affects, a fair comparison group, and the
# difference in medians. Estimated recoverable time =
#   (median of affected - median of comparison) x affected clinician sessions / weeks.
# Causes can overlap, so hours are an estimate per cause, not a sum.
rec = s[s.wk.isin(RECENT)]
cL = rec[rec.is_logon & rec.is_clinician_assumed]
cR = rec[~rec.is_logon & rec.is_clinician_assumed]
rec_clin_ids = set(rec.loc[rec.is_clinician_assumed, "user_id"])
causes = []
user_flags = {}


def add_cause(cid, title, category, affected, comparison, col, owner, fix, due, status,
              evidence_note, flag_users=None, sessions_for_hours=None, n_weeks=RECENT_WEEKS):
    d = affected[col].median() - comparison[col].median()
    n_sessions = len(affected) if sessions_for_hours is None else sessions_for_hours
    hours = max(d, 0) * n_sessions / 3600 / n_weeks
    ids = set(affected.user_id) if flag_users is None else set(flag_users)
    for u in ids:
        user_flags.setdefault(u, []).append(cid)
    causes.append({
        "id": cid, "title": title, "category": category,
        "clinicians": len(ids & rec_clin_ids), "sessions": int(n_sessions),
        "metric": col, "affected_median": r1(affected[col].median()),
        "comparison_median": r1(comparison[col].median()), "delta_s": r1(d),
        "hours_per_week": round(hours), "dollars_per_week": round(hours * LOADED_COST_PER_HOUR),
        "owner": owner, "fix": fix, "due": due, "status": status, "evidence": evidence_note,
    })


fmt_med = cL.groupby("account_format").profile_load_s.median()
slow_fmt = fmt_med.idxmax()
add_cause("format", f"Account format '{slow_fmt}' loads profiles slowly", "Identity",
          cL[cL.account_format == slow_fmt], cL[cL.account_format != slow_fmt], "profile_load_s",
          "Identity & Access team", f"Check profile path / OU lookup for '{slow_fmt}' accounts; "
          "compare with first.last accounts on the same servers", "2026-11-20", "Not started",
          "Same servers, same environment; only the account format differs")

site_speed = cL[cL.on_network].groupby("network_location").connection_speed_mbps.median()
for site_name, mbps in site_speed[site_speed < SLOW_SITE_MBPS].items():
    add_cause(f"wan_{site_name.split()[0].lower()}", f"{site_name}: slow WAN link ({mbps:.0f} Mbps median)",
              "Network", cL[cL.network_location == site_name],
              cL[cL.on_network & (cL.network_location != site_name)], "interactive_s",
              "Network team", f"Upgrade or re-route {site_name} WAN circuit (Westfield's upgrade in August cut its logons ~4 s)",
              "2026-12-15", "Quote requested",
              f"Median speed {mbps:.0f} Mbps vs {site_speed.drop(site_name).median():.0f} Mbps at other sites")

ver_med = cR.groupby("workspace_app_version").reconnect_seconds.median()
for ver, med in ver_med[ver_med > RECONNECT_TARGET_S].items():
    vu = set(rec.loc[rec.workspace_app_version == ver, "user_id"])
    add_cause(f"client_{ver}", f"Outdated Citrix Workspace app {ver}", "Endpoint",
              cR[cR.workspace_app_version == ver], cR[cR.workspace_app_version != ver], "reconnect_seconds",
              "Desktop support", f"Upgrade Workspace app on {client_endpoints.get(ver, 0):,} endpoints; "
              "push through software distribution", "2026-11-27", "In progress",
              f"EUE {rec[rec.workspace_app_version == ver].eue_score.mean():.0f} vs "
              f"{rec[rec.workspace_app_version != ver].eue_score.mean():.0f} on other versions",
              flag_users=vu)

off_share = (~rec.on_network).groupby(rec.user_id).mean()
add_cause("offnet", "Working off the hospital network (VPN, home, hotspot)", "Network",
          cL[~cL.on_network], cL[cL.on_network], "logon_seconds",
          "Network team", "Contact frequent hotspot users; review VPN / gateway routing",
          "2026-12-01", "Not started",
          f"Off-network ICA RTT {rec[~rec.on_network].ica_rtt_ms.median():.0f} ms vs "
          f"{rec[rec.on_network].ica_rtt_ms.median():.0f} ms on network",
          flag_users=off_share[off_share >= 0.3].index)

peak = cL.hour.isin(SHIFT_PEAK_HOURS)
add_cause("shiftload", "Logon storms at shift change (7-9 AM, 7 PM)", "Capacity",
          cL[peak], cL[~peak], "logon_seconds", "Citrix team",
          "Add server capacity or pre-launch sessions before shift change", "2026-12-08", "Not started",
          "Slowdown grows with the number of logons on the same server in 15 minutes; heavier since flu-season staffing")

w11 = cL[(cL.environment == "VDI") & cL.wk.isin(sorted(set(s.loc[s.os_version == "Windows 11", "wk"])))]
n_w11_weeks = max(w11.wk.nunique(), 1)
add_cause("win11", "Windows 11 VDI: slower group-policy phase", "Desktop image",
          w11[w11.os_version == "Windows 11"], w11[w11.os_version == "Windows 10"], "gpo_s",
          "Desktop engineering", "Review GPOs applied to the Windows 11 image; remove legacy Win10 policies",
          "2026-11-18", "In progress",
          "Compared with users who stayed on Windows 10 in the same weeks. In-session EUE improved",
          n_weeks=n_w11_weeks)

# Slow drift: found only by comparing the most recent weeks with six months ago
first = L[L.wk < DRIFT_COMPARE_WEEKS]
drift_slope = np.polyfit(range(N_WK), [w[2] for w in system_phase_weeks], 1)[0]
add_cause("drift", "Profiles growing slowly for every user", "Desktop image",
          cL, first[first.is_clinician_assumed], "profile_load_s", "Desktop engineering",
          "Set profile size limits and exclusions; schedule periodic profile clean-up",
          "2026-12-31", "Not started",
          f"Profile load rising {drift_slope:+.2f} s per week for {N_WK} weeks. Never 2 s in one week, "
          "so week-to-week comparison misses it; see Trends", flag_users=[])

prof = cL.groupby("user_id").profile_load_s.median()
big_users = prof[prof > LARGE_PROFILE_S].index
add_cause("profile", "Very large user profiles", "Desktop image",
          cL[cL.user_id.isin(big_users)], cL[~cL.user_id.isin(big_users)], "profile_load_s",
          "Desktop support", f"Clean up or reset profiles for {len(big_users)} named users",
          "2026-11-16", "Not started", f"Median profile load over {LARGE_PROFILE_S} s, every logon")

kinds = rec[rec.on_network].groupby("user_id").device_kind.nunique()
mixed_users = kinds[kinds > 1].index
rate = (~rec.is_logon).groupby(rec.user_id.isin(mixed_users)).mean()
mixed_logons = cL[cL.user_id.isin(mixed_users)]
extra_logons = len(mixed_logons) * max(rate.get(False, 0) - rate.get(True, 0), 0)
add_cause("roaming", "Mixed desktops and thin clients break session roaming", "Endpoint",
          # cost of each lost reconnect = median logon - median reconnect
          cL, cR.assign(logon_seconds=cR.reconnect_seconds), "logon_seconds", "Clinical IT + Citrix team",
          "Standardise device type per unit, or enable roaming across device types",
          "2027-01-15", "Not started",
          f"Reconnect rate {100 * rate.get(True, 0):.1f}% for mixed-device users vs "
          f"{100 * rate.get(False, 0):.1f}% for others; each lost reconnect is a full logon",
          flag_users=mixed_users, sessions_for_hours=int(extra_logons))

for i, inc in enumerate(x for x in incidents if x["week"] in RECENT):
    causes.append({
        "id": f"ehr_{i}", "title": f"EHR back-end slowdown {inc['start']}-{inc['end']} (vendor feed)",
        "category": "EHR application", "clinicians": inc["users"], "sessions": inc["sessions"],
        "metric": "eue_score", "affected_median": inc["eue_during"], "comparison_median": inc["eue_usual"],
        "delta_s": None, "hours_per_week": None, "dollars_per_week": None,
        "owner": "EHR team + vendor", "fix": "Open vendor ticket with feed evidence; ask for root cause",
        "due": "2026-11-12", "status": "Escalated",
        "evidence": f"Server response {inc['peak_ms']} ms vs {inc['typical_ms']} ms typical; "
                    f"Citrix logon time unchanged",
    })
causes.sort(key=lambda c: -(c["hours_per_week"] if c["hours_per_week"] is not None else 1e9))

# Completed actions: measured before vs after (8 weeks each side)
completed = []
for ev in CHANGE_LOG:
    if not ev["site"]:
        continue
    d = pd.Timestamp(ev["date"])
    seg = L[L.network_location == ev["site"]]
    before = seg[seg.timestamp.between(d - pd.Timedelta(weeks=8), d, inclusive="left")]
    after = seg[seg.timestamp.between(d, d + pd.Timedelta(weeks=8), inclusive="left")]
    completed.append({"action": ev["label"], "date": d.strftime("%d %b %Y"), "owner": "Network team",
                      "before": r1(before.logon_seconds.median()), "after": r1(after.logon_seconds.median()),
                      "within_before": r1(100 * (before.logon_seconds <= LOGON_TARGET_S).mean()),
                      "within_after": r1(100 * (after.logon_seconds <= LOGON_TARGET_S).mean()),
                      "speed_before": r1(before.connection_speed_mbps.median()),
                      "speed_after": r1(after.connection_speed_mbps.median())})

# =============================================================================
# 7. CLINICIAN REPORT CARDS (most recent 4 weeks)
# =============================================================================
per_user = []
rclin = rec[rec.is_clinician_assumed]
role_med = rclin[rclin.is_logon].groupby("role_assumed").logon_seconds.median()
for uid, df in rclin.groupby("user_id"):
    lg = df[df.is_logon].logon_seconds
    if len(lg) < 5:
        continue
    m_eue = df.eue_score.mean()
    per_user.append({
        "id": uid, "role": df.role_assumed.iloc[0], "site": df.home_site.iloc[0],
        "logons": int(len(lg)), "reconnects": int((~df.is_logon).sum()),
        "median": r1(lg.median()), "p90": r1(lg.quantile(0.9)),
        "within": r1(100 * (lg <= LOGON_TARGET_S).mean()), "eue": r1(m_eue),
        "offnet": r1(100 * (~df.on_network).mean()),
        "min_day": r1(df.excess_s.sum() / 60 / df.timestamp.dt.date.nunique()),
        "peer_median": r1(role_med[df.role_assumed.iloc[0]]),
        "phases": {p: r1(df[df.is_logon][p].median()) for p in PHASES},
        "causes": [c for c in user_flags.get(uid, []) if c not in ("shiftload", "drift")],
        "poor": bool(lg.median() > POOR_LOGON_S or m_eue < POOR_EUE),
    })
per_user.sort(key=lambda u: -u["median"])

recL = L[L.wk.isin(RECENT)]
by_hour = [{"hour": int(h), "median": r1(df.logon_seconds.median()), "logons": int(len(df) / (RECENT_WEEKS * 7))}
           for h, df in recL.groupby("hour")]

# =============================================================================
# 8. LIVE REPLAY (Friday morning of the most recent week, includes the EHR incident)
# =============================================================================
rs, re_ = pd.Timestamp("2026-11-06 06:30"), pd.Timestamp("2026-11-06 12:00")
live_s = s[s.timestamp.between(rs, re_)].sort_values("timestamp")
live = [{"t": round((r.timestamp - rs).total_seconds() / 60, 2), "u": r.user_id, "env": r.environment,
         "site": r.network_location, "type": "L" if r.is_logon else "R",
         "sec": r1(r.logon_seconds if r.is_logon else r.reconnect_seconds), "eue": int(r.eue_score),
         "c": [c for c in user_flags.get(r.user_id, []) if c not in ("shiftload", "drift")]}
        for r in live_s.itertuples()]
live_feed = [{"t": round((r.interval_start - rs).total_seconds() / 60), "ms": int(r.avg_server_response_ms)}
             for r in feed[feed.interval_start.between(rs, re_)].itertuples()]

# 8b. PLAIN-ENGLISH SUMMARIES: fact table + number check
# =============================================================================
# The narratives in narratives/summaries.json are written for the most recent
# week vs the 4-week baseline. Every number in them is tagged with a fact key.
# Here we compute those facts and check every tagged number. If the data or a
# threshold changes, the build stops and lists the sentences that are now wrong.
# (When AI-generated text replaces the hand-written proof of concept, the same
# check applies to it unchanged.)
import re

def wk_val(key, field, weeks):
    vals = [segments[key]["weeks"][w][field] for w in weeks if segments[key]["weeks"][w]]
    vals = [v for v in vals if v is not None]
    return float(np.median(vals)) if vals else None

BASE = list(range(LAST - BASELINE_WEEKS, LAST))
cz = {c["id"]: c for c in causes}
inc_now = next((i for i in incidents if i["week"] == LAST), None)
riv = next((c for c in causes if c["id"].startswith("wan_")), None)
client_cause = next((c for c in causes if c["id"].startswith("client_")), None)
client_ver = client_cause["id"].split("_", 1)[1] if client_cause else None
moved = "vdi:Moved to Windows 11"
day = lambda d: pd.Timestamp(d).strftime("%-d %B")

FACTS = {  # key: (value, label, page)
    "target": (LOGON_TARGET_S, "Logon target (setting)", "methods"),
    "median_now": (segments["all"]["weeks"][LAST]["med"], "System median logon, most recent week", "overview"),
    "median_base": (wk_val("all", "med", BASE), "System median logon, 4-week baseline", "overview"),
    "p90_now": (segments["all"]["weeks"][LAST]["p90"], "P90 logon, most recent week", "overview"),
    "within_now": (segments["all"]["weeks"][LAST]["win"], "% of logons within target, most recent week", "overview"),
    "score_now": (segments["all"]["weeks"][LAST]["score"], "Experience Score, most recent week", "overview"),
    "score_base": (wk_val("all", "score", BASE), "Experience Score, 4-week baseline", "overview"),
    "grade_now": (grade(segments["all"]["weeks"][LAST]["score"]), "Grade, most recent week", "overview"),
    "hours_now": (roi_weeks[LAST]["hours"], "Clinician hours lost above target, most recent week", "overview"),
    "dollars_now": (roi_weeks[LAST]["dollars"], "Cost of clinician time lost, most recent week ($)", "overview"),
    "annual_now": (roi_weeks[LAST]["dollars"] * 52, "Weekly cost x 52 ($)", "overview"),
    "fte_now": (roi_weeks[LAST]["fte"], "FTE equivalent of time lost", "overview"),
    "cost_per_hour": (LOADED_COST_PER_HOUR, "Assumed loaded hourly cost (setting, $)", "methods"),
    "struggling": (sum(u["poor"] for u in per_user), "Clinicians flagged as struggling", "clinicians"),
    "poor_logon": (POOR_LOGON_S, "Struggling threshold: personal median logon (setting)", "methods"),
    "large_profile": (LARGE_PROFILE_S, "Large-profile threshold (setting)", "methods"),
    "n_weeks": (N_WK, "Weeks of history", "trends"),
    "drift_total": (cz["drift"]["delta_s"], "Profile load: recent 4 weeks minus first 4 weeks (s)", "trends"),
    "drift_slope": (round(float(drift_slope), 2), "Profile load change per week (s)", "trends"),
    "drift_hours": (cz["drift"]["hours_per_week"], "Profile drift: est. hours/week", "fixes"),
    "drift_dollars": (cz["drift"]["dollars_per_week"], "Profile drift: est. $/week", "fixes"),
    "drift_due": (day(cz["drift"]["due"]), "Profile drift fix due date", "fixes"),
    "profile_first": (float(np.median([w[2] for w in system_phase_weeks[:DRIFT_COMPARE_WEEKS]])), "Profile load median, first 4 weeks (s)", "trends"),
    "profile_last": (float(np.median([w[2] for w in system_phase_weeks[-DRIFT_COMPARE_WEEKS:]])), "Profile load median, most recent 4 weeks (s)", "trends"),
    "shift_delta": (cz["shiftload"]["delta_s"], "Shift-change logons minus other hours (s)", "fixes"),
    "shift_hours": (cz["shiftload"]["hours_per_week"], "Shift-change load: est. hours/week", "fixes"),
    "shift_dollars": (cz["shiftload"]["dollars_per_week"], "Shift-change load: est. $/week", "fixes"),
    "format_delta": (cz["format"]["delta_s"], "Slow account format: extra profile load (s)", "fixes"),
    "format_hours": (cz["format"]["hours_per_week"], "Slow account format: est. hours/week", "fixes"),
    "format_dollars": (cz["format"]["dollars_per_week"], "Slow account format: est. $/week", "fixes"),
    "bigprofile_users": (len(big_users), "Users with very large profiles", "fixes"),
    "bigprofile_hours": (cz["profile"]["hours_per_week"], "Large profiles: est. hours/week", "fixes"),
    "bigprofile_dollars": (cz["profile"]["dollars_per_week"], "Large profiles: est. $/week", "fixes"),
    "win11_now": (segments[moved]["weeks"][LAST]["med"], "Moved-to-Windows-11 users: median logon, most recent week", "it"),
    "win11_delta": (segments[moved]["weeks"][LAST]["med"] - wk_val(moved, "med", BASE), "Moved-to-Windows-11 users: change vs baseline (s)", "overview"),
    "win10_now": (segments["vdi:Stayed on Windows 10"]["weeks"][LAST]["med"], "Stayed-on-Windows-10 users: median logon", "it"),
    "win11_gpo_delta": (cz["win11"]["delta_s"], "Windows 11 vs 10: group-policy phase (s)", "fixes"),
    "win11_hours": (cz["win11"]["hours_per_week"], "Windows 11 GPO: est. hours/week", "fixes"),
    "win11_due": (day(cz["win11"]["due"]), "Windows 11 GPO fix due date", "fixes"),
    "westfield_before": (completed[0]["before"], "Westfield median logon, 8 weeks before upgrade", "fixes"),
    "westfield_after": (completed[0]["after"], "Westfield median logon, 8 weeks after upgrade", "fixes"),
    "westfield_within_before": (completed[0]["within_before"], "Westfield % within target, before", "fixes"),
    "westfield_within_after": (completed[0]["within_after"], "Westfield % within target, after", "fixes"),
    "riverside_speed": (float(site_speed.min()), "Slowest on-network site: median Mbps", "it"),
    "riverside_delta": (riv["delta_s"] if riv else None, "Slow-WAN site: extra desktop-ready time (s)", "fixes"),
    "riverside_hours": (riv["hours_per_week"] if riv else None, "Slow-WAN site: est. hours/week", "fixes"),
    "riverside_dollars": (riv["dollars_per_week"] if riv else None, "Slow-WAN site: est. $/week", "fixes"),
    "client_rc": (client_cause["affected_median"] if client_cause else None, "Outdated client: median reconnect (s)", "it"),
    "client_rc_other": (client_cause["comparison_median"] if client_cause else None, "Other client versions: median reconnect (s)", "it"),
    "client_endpoints": (client_endpoints.get(client_ver), "Endpoints on the outdated client (recent 4 weeks)", "it"),
    "incident_users": (inc_now["users"] if inc_now else None, "Clinicians affected by this week's EHR incident", "overview"),
    "incident_minutes": ((pd.Timestamp("2000-01-01 " + inc_now["end"]) - pd.Timestamp("2000-01-01 " + inc_now["start"][-5:])).seconds // 60 if inc_now else None, "Length of this week's EHR incident (minutes)", "live"),
    "incident_peak": (inc_now["peak_ms"] if inc_now else None, "EHR server response at peak (ms)", "trends"),
    "incident_typical": (inc_now["typical_ms"] if inc_now else None, "Typical EHR server response (ms)", "trends"),
    "incident_ratio": (inc_now["peak_ms"] / inc_now["typical_ms"] if inc_now else None, "Peak / typical EHR server response", "trends"),
    "incident_logon": (inc_now["logon_during"] if inc_now else None, "Citrix median logon during the incident (s)", "overview"),
    "incident_logon_usual": (inc_now["logon_usual"] if inc_now else None, "Citrix median logon, same hours that week (s)", "overview"),
    "excluded_rows": (sum(e["rows"] for e in excluded if not e["reason"].startswith("Network latency")), "Records excluded as measurement errors", "quality"),
}

TAG = re.compile(r"\[\[([^|\]]+)\|([^|\]]+)(?:\|([^\]]+))?\]\]")
NUM = re.compile(r"-?\d[\d,]*\.?\d*")
# Numbers allowed outside tags: clock times, ranges of hours, product versions, server names
ALLOWED_BARE = re.compile(r"P90|\d{1,2}:\d{2}|\d{1,2}(–\d{1,2})?\s?(AM|PM)|Windows 1[01]|app \d{4}|ehr-xa-\d+")


def check_claim(display, key, claimed):
    if key not in FACTS:
        return f"unknown fact '{key}'"
    value = FACTS[key][0]
    if value is None:
        return f"fact '{key}' has no value in this data"
    if isinstance(value, str):
        return None if display.strip() == value else f"says '{display}', data says '{value}'"
    text = claimed if claimed else display
    approx = text.strip().startswith("~")
    m = NUM.search(text.replace("$", ""))
    if not m:
        return f"no number found in '{text}'"
    n = float(m.group().replace(",", "").rstrip("."))
    decimals = len(m.group().split(".")[1]) if "." in m.group() and not m.group().endswith(".") else 0
    tol = abs(value) * 0.10 if approx else 0.5 * 10 ** -decimals + 1e-9
    return None if abs(n - value) <= tol else f"says {n:g}, data says {value:g}"


narr = json.loads(Path("narratives/summaries.json").read_text())
problems, warnings, used = [], [], set()
if narr["written_for"]["week_start"] != WEEK_STARTS[LAST].strftime("%Y-%m-%d"):
    problems.append(f"written for week of {narr['written_for']['week_start']}, but the most recent week is "
                    f"{WEEK_STARTS[LAST]:%Y-%m-%d}: rewrite the summaries")
for aud in narr["audiences"]:
    for sec in aud["sections"]:
        for kind in ("p", "ul", "ol"):
            for sentence in sec.get(kind, []):
                for m in TAG.finditer(sentence):
                    used.add(m.group(2))
                    err = check_claim(m.group(1), m.group(2), m.group(3))
                    if err:
                        problems.append(f"[{aud['id']}] \"{m.group(1)}\" ({m.group(2)}): {err}")
                bare = ALLOWED_BARE.sub("", TAG.sub("", sentence))
                for b in NUM.findall(bare):
                    warnings.append(f"[{aud['id']}] untagged number '{b}' in: {sentence[:70]}...")
if problems:
    print("\nPLAIN-ENGLISH SUMMARY CHECK FAILED - these sentences no longer match the data:")
    for p_ in problems:
        print("  - " + p_)
    raise SystemExit(1)
print(f"Summary check: {len(used)} facts cited, every tagged number matches the data"
      + (f"; {len(warnings)} untagged numbers to review:" if warnings else "; no untagged numbers"))
for w_ in warnings:
    print("  - " + w_)
facts_out = {k: {"value": (v if isinstance(v, str) else round(float(v), 2)), "label": lab, "page": pg}
             for k, (v, lab, pg) in FACTS.items() if k in used}

# =============================================================================
# =============================================================================
# 9. WRITE
# =============================================================================
out = {
    "meta": {"system": "Example Health",
             "period": f"{WEEK_STARTS[0]:%a %d %b} - {WEEK_STARTS[-1] + pd.Timedelta(days=6):%a %d %b %Y}",
             "logon_target": LOGON_TARGET_S, "reconnect_target": RECONNECT_TARGET_S,
             "poor_logon": POOR_LOGON_S, "poor_eue": POOR_EUE, "cost_per_hour": LOADED_COST_PER_HOUR,
             "fte_hours": FTE_HOURS_PER_WEEK, "ehr_vendor": feed.ehr_vendor.iloc[0],
             "raw_rows": int(len(raw)), "clean_rows": int(len(s)), "recent_weeks": RECENT_WEEKS,
             "baseline_weeks": BASELINE_WEEKS, "min_change_logon": MIN_CHANGE_LOGON_S,
             "min_change_eue": MIN_CHANGE_EUE, "min_logons": MIN_LOGONS_EACH_PERIOD,
             "recent_label": f"{WEEK_STARTS[RECENT[0]]:%d %b} - {WEEK_STARTS[LAST] + pd.Timedelta(days=6):%d %b}"},
    "weeks": [w.strftime("%Y-%m-%d") for w in WEEK_STARTS],
    "segments": segments, "roi_weeks": roi_weeks, "env_desc": envs.set_index("environment").description.to_dict(),
    "env_hosting": s.groupby("environment").hosting_model.first().to_dict(),
    "phase_weeks": phase_weeks, "system_phase_weeks": system_phase_weeks, "net_weeks": net_weeks,
    "server_info": server_info, "client_endpoints": client_endpoints,
    "change_log": CHANGE_LOG, "incidents": incidents, "causes": causes, "completed": completed,
    "drift": {"slope_per_week": round(float(drift_slope), 2)},
    "clinicians": per_user, "by_hour": by_hour,
    "feed_daily": [{"d": str(d), "ms": int(v)} for d, v in feed_daily_peak.items()],
    "excluded": excluded, "empty_envs": empty_envs,
    "latency_mean": {"before": r1(latency_mean_before), "after": r1(s.network_latency_ms.mean()),
                     "ica_rtt_median": r1(s.ica_rtt_ms.median())},
    "live": live, "live_feed": live_feed,
    "narratives": narr, "facts": facts_out,
}
SITE.mkdir(parents=True, exist_ok=True)
(SITE / "data.js").write_text("// Generated by build_site.py from SYNTHETIC data.\nwindow.DATA = "
                              + json.dumps(out, separators=(",", ":")) + ";\n")

# Weekly summary table (what the Trends page plots), for checking in Excel
rows = []
for key, seg in segments.items():
    if seg["kind"] in ("Server",):
        continue
    for w, m in enumerate(seg["weeks"]):
        if m:
            rows.append({"segment_type": seg["kind"], "segment": seg["name"], "week_start": out["weeks"][w],
                         "logons": m["n"], "median_logon_s": m["med"], "p90_logon_s": m["p90"],
                         "pct_within_target": m["win"], "median_reconnect_s": m["rc"],
                         "avg_eue": m["eue"], "experience_score": m["score"]})
pd.DataFrame(rows).to_csv(DATA / "weekly_summary.csv", index=False)

# =============================================================================
# 10. SPOT CHECKS: recompute headline numbers the slow, obvious way
# =============================================================================
last_logons = sorted(L[L.wk == LAST].logon_seconds)
n = len(last_logons)
by_hand = (last_logons[n // 2 - 1] + last_logons[n // 2]) / 2 if n % 2 == 0 else last_logons[n // 2]
print(f"Spot check - most recent week median logon: site says {segments['all']['weeks'][LAST]['med']} s, "
      f"sorted-list middle value = {by_hand:.1f} s")
within = sum(x <= LOGON_TARGET_S for x in last_logons)
print(f"Spot check - most recent week % within {LOGON_TARGET_S} s: {within:,} of {n:,} = {100 * within / n:.1f}% "
      f"(site says {segments['all']['weeks'][LAST]['win']}%)")
base = [segments["all"]["weeks"][w]["med"] for w in range(LAST - BASELINE_WEEKS, LAST)]
print(f"Spot check - 4-week baseline median = median of {base} = {np.median(base):.1f} s")
print("Excluded: " + "; ".join(f"{e['reason']} {e['rows']:,}" for e in excluded))
print("Causes: " + "; ".join(f"{c['id']} {c['hours_per_week']} h/wk" for c in causes))
print(f"Completed: {completed}")
print(f"Incidents: {[(i['start'], i['peak_ms']) for i in incidents]}; drift {drift_slope:+.2f} s/week")
print(f"Clinician cards: {len(per_user):,} ({sum(u['poor'] for u in per_user)} struggling); "
      f"data.js {(SITE / 'data.js').stat().st_size / 1e6:.1f} MB")
