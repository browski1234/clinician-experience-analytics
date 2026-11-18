"""
generate_data.py - build a SYNTHETIC two-week dataset for the dashboard prototype.

Everything here is invented: the health system, sites, user IDs, devices and
IP addresses. IP addresses come only from ranges reserved for private networks
(10.x, RFC 1918), carrier NAT (100.64.x, RFC 6598) and documentation
(192.0.2.x, 198.51.100.x, 203.0.113.x, RFC 5737), so none belong to anyone.

Run:   python generate_data.py
Makes: output/data/users.csv, sessions.csv, environments.csv, ground_truth.md

The same SEED always produces exactly the same data.
"""

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

# =============================================================================
# SETTINGS - change these, re-run, and the whole dataset is rebuilt.
# =============================================================================
SEED = 42
N_USERS = 3000
START_DATE = datetime(2026, 5, 11)        # a Monday; 26 full weeks follow
N_DAYS = 182                              # 26 weeks, ending Sun 8 Nov 2026
WIN11_CUTOVER = datetime(2026, 11, 2)     # first day of the most recent week
RECENT_DAYS_FOR_GITHUB = 2                # sessions_sample_2days.csv: a small sample for browsing

# --- Six-month history (what only a trend view can show) ---------------------
PROFILE_DRIFT_S_PER_WEEK = 0.15           # profiles slowly grow: +0.15 s per week, every user
FIXED_SITE = "WO"                         # Westfield Outpatient had a slow WAN link...
FIXED_SITE_UPGRADE = datetime(2026, 8, 17)  # ...until it was upgraded on this date
FLU_SEASON_START = datetime(2026, 10, 1)  # more shifts worked from October
FLU_SEASON_EXTRA_SHIFT_PROB = 0.06
WIN11_SHARE_OF_VDI_USERS = 0.5            # half of VDI users move to Windows 11

LOGON_TARGET_S = 30                        # used only for the sanity summary
RECONNECT_TARGET_S = 10

OUT_DIR = Path("output/data")

# --- The fictional health system --------------------------------------------
SYSTEM_NAME = "Example Health"
SITES = {
    # code: (name, share of users, first two octets of its 10.x subnets)
    "MC": ("Main Campus", 0.45, "10.10"),
    "NH": ("North Hospital", 0.30, "10.20"),
    "RC": ("Riverside Clinic", 0.12, "10.30"),   # WAN-constrained site
    "WO": ("Westfield Outpatient", 0.13, "10.40"),
}
WAN_CONSTRAINED_SITE = "RC"

ENVIRONMENTS = {
    # code: (description, hosting model, servers, share of users as primary)
    "EHR_APPS": ("EHR published-apps farm", "on-prem",
                 [f"ehr-xa-{i:02d}" for i in range(1, 13)], 0.65),
    "VDI": ("Pooled VDI desktops", "on-prem",
            [f"vdi-w10-{i:02d}" for i in range(1, 11)], 0.25),
    "PUB_APPS": ("General published-apps farm", "on-prem",
                 [f"pub-xa-{i:02d}" for i in range(1, 7)], 0.10),
    # Exists in configuration but nobody uses it -> validation should flag it.
    "VENDOR_EHR": ("Vendor-hosted EHR (pilot, not live)", "vendor-hosted",
                   [], 0.0),
}
WIN11_HOSTS = [f"vdi-w11-{i:02d}" for i in range(1, 6)]

ROLES = {
    # role: (share of users, is_clinician, average sign-in events per shift)
    "RN": (0.45, True, 5.0),
    "Physician/APP": (0.15, True, 4.0),
    "Other clinical": (0.15, True, 3.0),
    "Non-clinical": (0.25, False, 1.5),
}

ACCOUNT_FORMATS = {
    # format: (share, example of the pattern, extra profile-load seconds)
    "first.last": (0.50, "kavo.rinmar", 0.0),
    "initials+digits": (0.25, "kvr4821", 0.0),
    "employee-id": (0.20, "e104233", 4.5),      # the planted slow format
    "contractor": (0.05, "ctr-kvrinmar", 2.0),
}

# --- Logon phases: typical (median) seconds and spread ------------------------
# Each phase is drawn from a lognormal distribution: right-skewed like real
# timing data. "sigma" controls the length of the slow tail.
PHASES = {
    "brokering_s": (1.5, 0.40),
    "vm_start_s": (4.0, 0.60),       # VDI only; 0 elsewhere
    "profile_load_s": (9.0, 0.55),
    "gpo_s": (5.0, 0.40),
    "logon_scripts_s": (4.0, 0.50),
    "interactive_s": (6.0, 0.45),
}

# --- Planted effects (these are what the dashboard should discover) ----------
PUB_APPS_EXTRA_S = 4.0           # published-apps farm slower than EHR farm
WAN_SITE_EXTRA_S = 5.0           # Riverside Clinic interactive phase
OFF_NETWORK_EXTRA_S = 3.0
LOAD_S_PER_CONCURRENT = 0.6      # per logon above LOAD_FREE_CONCURRENT
LOAD_FREE_CONCURRENT = 4         # ...on the same server in the same LOAD_WINDOW
LOAD_WINDOW = "15min"
WIN11_GPO_EXTRA_S = 6.0          # Win11 adds GPO + profile time...
WIN11_EUE_BONUS = 3.0            # ...but in-session experience is better
BIG_PROFILE_USERS = 40           # genuine slow users (true outliers, keep them)
OUTDATED_CLIENT = "2203"         # old Citrix Workspace app version
OUTDATED_RECONNECT_EXTRA_S = 6.0 # slower reconnects on the old client...
OUTDATED_ICA_LATENCY_EXTRA_MS = 25
OUTDATED_EUE_PENALTY = 6.0       # ...and worse in-session experience

# --- Simulated EHR vendor API feed (HYPOTHETICAL schema) ---------------------
# Real EHR vendor performance feeds and their formats vary by vendor and
# customer. This invents a plausible 5-minute server-response feed
# so the mockup can show what such a feed would add.
EHR_VENDOR = "EHR vendor"
EHR_BASE_RESPONSE_MS = 350
EHR_INCIDENT_START = datetime(2026, 11, 6, 9, 30)   # Friday of week 2
EHR_INCIDENT_END = datetime(2026, 11, 6, 11, 0)
EHR_INCIDENT_MULTIPLIER = 3.0    # EHR back end 3x slower during the incident
EHR_INCIDENT_EUE_PENALTY = 15.0  # EHR-farm users feel it; Citrix timings don't
EHR_INCIDENTS = [                # (start, end, multiplier): an earlier one plus the recent one
    (datetime(2026, 7, 9, 14, 0), datetime(2026, 7, 9, 15, 30), 2.5),
    (EHR_INCIDENT_START, EHR_INCIDENT_END, EHR_INCIDENT_MULTIPLIER),
]

# --- Planted data problems (validation should catch these) -------------------
N_IMPLAUSIBLE_ACCOUNTS = 6       # service/test accounts
N_STUCK_TIMER_ROWS = 20 * N_DAYS // 7   # logons over 10 minutes (measurement error)
N_ZERO_ROWS = 15 * N_DAYS // 7          # logon recorded as 0 s (measurement error)
DUPLICATE_FEED_SERVER = "ehr-xa-07"
DUPLICATE_FEED_DAYS = [N_DAYS - 12, N_DAYS - 11, N_DAYS - 10]  # Wed-Fri of the second-last week
N_BAD_LATENCY_USERS = 15         # remote users whose latency probe is broken
SERVICE_LOGONS_PER_DAY = (30, 80)

rng = np.random.default_rng(SEED)


def lognormal(median, sigma, size=None):
    """Right-skewed random values with the given median."""
    return rng.lognormal(np.log(median), sigma, size)


# =============================================================================
# 1. USERS
# =============================================================================
SYLLABLES = ["ka", "vo", "rin", "mar", "te", "lo", "su", "dra", "nel", "pi",
             "zor", "an", "bex", "ful", "ri", "do", "mae", "tov", "qui", "sel"]


def invented_name():
    return "".join(rng.choice(SYLLABLES, size=rng.integers(2, 4)))


def make_user_id(fmt, n):
    first, last = invented_name(), invented_name()
    if fmt == "first.last":
        return f"{first}.{last}{n}"
    if fmt == "initials+digits":
        return f"{first[0]}{last[:2]}{rng.integers(1000, 9999)}"
    if fmt == "employee-id":
        return f"e{100000 + n}"
    return f"ctr-{first[0]}{last}"


def pick(options, size):
    """Choose keys of a {key: (share, ...)} dict according to their shares."""
    keys = list(options)
    shares = np.array([options[k][0] if not isinstance(options[k][0], str)
                       else options[k][1] for k in keys], dtype=float)
    return rng.choice(keys, size=size, p=shares / shares.sum())


site_shares = {k: (v[1],) for k, v in SITES.items()}
env_shares = {k: (v[3],) for k, v in ENVIRONMENTS.items() if v[3] > 0}

users = pd.DataFrame({
    "role_assumed": pick(ROLES, N_USERS),
    "account_format": pick(ACCOUNT_FORMATS, N_USERS),
    "home_site": pick(site_shares, N_USERS),
    "primary_environment": pick(env_shares, N_USERS),
})
users["user_id"] = [make_user_id(f, i) for i, f in enumerate(users["account_format"])]
users["user_id"] = users["user_id"].where(~users["user_id"].duplicated(),
                                          users["user_id"] + "x")
users["is_clinician_assumed"] = users["role_assumed"].map(lambda r: ROLES[r][1])

# Device pattern: nurses on inpatient units often mix desktops with
# tap-and-go thin clients, which breaks session roaming.
device = []
for role in users["role_assumed"]:
    if role == "RN":
        device.append(rng.choice(["desktop", "thin_client", "mixed"], p=[0.35, 0.30, 0.35]))
    elif role == "Non-clinical":
        device.append("desktop")
    else:
        device.append(rng.choice(["desktop", "thin_client", "mixed"], p=[0.60, 0.20, 0.20]))
users["device_pattern"] = device

# How often the user works off the hospital network.
users["remote_pattern"] = rng.choice(["onsite", "sometimes_remote", "hotspot"],
                                     size=N_USERS, p=[0.92, 0.065, 0.015])

# Shift pattern.
shift = []
for role in users["role_assumed"]:
    if role == "Non-clinical":
        shift.append("weekday_8am")
    elif role == "Physician/APP":
        shift.append(rng.choice(["day_7am", "night_7pm"], p=[0.85, 0.15]))
    else:
        shift.append(rng.choice(["day_7am", "night_7pm"], p=[0.70, 0.30]))
users["shift_pattern"] = shift

users["workspace_app_version"] = rng.choice(
    ["2402 LTSR", "2405", "2409", "2311", OUTDATED_CLIENT], size=N_USERS,
    p=[0.40, 0.22, 0.18, 0.08, 0.12])

# Which VDI users move to Windows 11 in week 2.
vdi_users = users.index[users["primary_environment"] == "VDI"]
moved = rng.choice(vdi_users, size=int(len(vdi_users) * WIN11_SHARE_OF_VDI_USERS),
                   replace=False)
users["win11_group"] = False
users.loc[moved, "win11_group"] = True

# Genuine slow users: very large roaming profiles (true outliers).
big = rng.choice(users.index, size=BIG_PROFILE_USERS, replace=False)
users["big_profile"] = False
users.loc[big, "big_profile"] = True

# Broken latency probe: only remote users.
remote_idx = users.index[users["remote_pattern"] != "onsite"]
bad_lat = rng.choice(remote_idx, size=N_BAD_LATENCY_USERS, replace=False)
users["bad_latency_probe"] = False
users.loc[bad_lat, "bad_latency_probe"] = True

# Implausible service / test accounts appended at the end.
fake_ids = ["svc_kiosk01", "svc_kiosk02", "test_citrix", "scanuser", "svc_printmon",
            "citrixadmin_t", "zz_loadtest", "svc_badge", "temp_install"][:N_IMPLAUSIBLE_ACCOUNTS]
fake = pd.DataFrame({
    "user_id": fake_ids, "role_assumed": "Unknown", "is_clinician_assumed": False,
    "account_format": "service/test", "home_site": "MC",
    "primary_environment": "EHR_APPS", "device_pattern": "desktop",
    "remote_pattern": "onsite", "shift_pattern": "service",
    "workspace_app_version": "2311", "win11_group": False, "big_profile": False,
    "bad_latency_probe": False,
})
users = pd.concat([users, fake], ignore_index=True)
users["implausible_account"] = users["shift_pattern"] == "service"

# =============================================================================
# 2. SESSION SKELETON: who signs in, when, where
# =============================================================================
# Reconnect chance for a later sign-in in the same shift. Mixed-device users
# almost never reconnect (roaming breaks), so they start new sessions.
P_RECONNECT = {"desktop": 0.12, "thin_client": 0.15, "mixed": 0.01}

rows = []
for u in users.itertuples():
    if u.implausible_account:
        continue  # handled separately below
    for day in range(N_DAYS):
        date = START_DATE + timedelta(days=day)
        weekday = date.weekday() < 5
        if u.shift_pattern == "weekday_8am":
            works = weekday and rng.random() < 0.95
            start_hour = 8
        else:
            p_work = 0.5 + (FLU_SEASON_EXTRA_SHIFT_PROB if date >= FLU_SEASON_START else 0)
            works = rng.random() < p_work   # about 3.5 twelve-hour shifts a week
            start_hour = 7 if u.shift_pattern == "day_7am" else 19
        if not works:
            continue

        shift_len_h = 9 if u.shift_pattern == "weekday_8am" else 12
        n_events = max(1, rng.poisson(ROLES[u.role_assumed][2]))
        # First sign-in near shift start (a few minutes before to ~40 after).
        offsets = [rng.gamma(2.0, 8.0) - 5]
        offsets += list(np.sort(rng.uniform(30, shift_len_h * 60 - 30, n_events - 1)))

        for k, minutes in enumerate(offsets):
            ts = date + timedelta(hours=start_hour, minutes=float(minutes))
            if k > 0 and rng.random() < P_RECONNECT[u.device_pattern]:
                stype = "reconnect"
            else:
                stype = "logon"

            env = u.primary_environment
            if rng.random() < 0.10:  # occasional use of another environment
                env = rng.choice([e for e in env_shares if e != env])

            # Where are they connecting from?
            loc = SITES[u.home_site][0]
            site = u.home_site
            if u.remote_pattern == "sometimes_remote" and rng.random() < 0.40:
                loc, site = rng.choice(["VPN", "Home"]), None
            elif u.remote_pattern == "hotspot" and rng.random() < 0.50:
                loc, site = "Hotspot", None
            elif rng.random() < 0.04:  # visiting another site
                site = rng.choice([s for s in SITES if s != u.home_site])
                loc = SITES[site][0]

            rows.append((u.user_id, u.account_format, ts, stype, env, loc, site,
                         u.device_pattern, u.workspace_app_version, u.win11_group,
                         u.big_profile, u.bad_latency_probe))

s = pd.DataFrame(rows, columns=[
    "user_id", "account_format", "timestamp", "session_type", "environment",
    "network_location", "site", "device_pattern", "workspace_app_version",
    "win11_group", "big_profile", "bad_latency_probe"])
n = len(s)

# --- Server and OS ------------------------------------------------------------
in_week2 = s["timestamp"] >= WIN11_CUTOVER
s["os_version"] = np.where(s["environment"] == "VDI", "Windows 10", "Windows Server 2022")
win11 = (s["environment"] == "VDI") & s["win11_group"] & in_week2
s.loc[win11, "os_version"] = "Windows 11"

s["server"] = [rng.choice(ENVIRONMENTS[e][2]) for e in s["environment"]]
s.loc[win11, "server"] = rng.choice(WIN11_HOSTS, size=win11.sum())
s["hosting_model"] = s["environment"].map(lambda e: ENVIRONMENTS[e][1])

# --- Endpoint names and IP addresses -----------------------------------------
on_net = s["site"].notna()
endpoint, ip = [], []
for site, loc, dev in zip(s["site"], s["network_location"], s["device_pattern"]):
    if isinstance(site, str):
        if dev == "mixed":
            dev = rng.choice(["desktop", "thin_client"])
        kind = "TC" if dev == "thin_client" else "WS"
        endpoint.append(f"{site}-{kind}-{rng.integers(1, 2000):04d}")
        ip.append(f"{SITES[site][2]}.{rng.integers(0, 40)}.{rng.integers(10, 250)}")
    else:
        endpoint.append(f"LAPTOP-{rng.integers(0, 16**6):06X}")
        if loc == "VPN":
            ip.append(f"10.250.{rng.integers(0, 8)}.{rng.integers(10, 250)}")
        elif loc == "Hotspot":
            ip.append(f"100.64.{rng.integers(0, 255)}.{rng.integers(10, 250)}")
        else:
            block = rng.choice(["192.0.2", "198.51.100", "203.0.113"])
            ip.append(f"{block}.{rng.integers(10, 250)}")
s["endpoint_name"] = endpoint
s["client_ip"] = ip
s["subnet"] = s["client_ip"].str.rsplit(".", n=1).str[0] + ".0/24"

# =============================================================================
# 3. NETWORK MEASURES
# =============================================================================
# Slow-WAN sites: Riverside throughout; Westfield until its upgrade.
slow_wan = (s["site"] == WAN_CONSTRAINED_SITE) | (
    (s["site"] == FIXED_SITE) & (s["timestamp"] < FIXED_SITE_UPGRADE))
lat_median = np.select(
    [slow_wan, s["network_location"] == "VPN",
     s["network_location"] == "Home", s["network_location"] == "Hotspot"],
    [35, 45, 40, 90], default=8)
true_latency = lognormal(1, 0.45, n) * lat_median
s["ica_rtt_ms"] = (true_latency + lognormal(7, 0.4, n)).round(0)
s["ica_latency_ms"] = (s["ica_rtt_ms"] + lognormal(12, 0.5, n)).round(0)
s["network_latency_ms"] = true_latency.round(0)

speed_median = np.select(
    [slow_wan, s["network_location"] == "VPN",
     s["network_location"] == "Home", s["network_location"] == "Hotspot"],
    [20, 50, 60, 8], default=300)
s["connection_speed_mbps"] = (lognormal(1, 0.5, n) * speed_median).round(1)

# =============================================================================
# 4. LOGON PHASES AND TOTALS
# =============================================================================
is_logon = s["session_type"] == "logon"
for phase, (median, sigma) in PHASES.items():
    s[phase] = lognormal(median, sigma, n)
s.loc[s["environment"] != "VDI", "vm_start_s"] = 0.0

# Planted effects
fmt_extra = s["account_format"].map(lambda f: ACCOUNT_FORMATS[f][2])
s["profile_load_s"] += fmt_extra * lognormal(1, 0.2, n)
s.loc[s["environment"] == "PUB_APPS", "logon_scripts_s"] += PUB_APPS_EXTRA_S
s.loc[slow_wan, "interactive_s"] += WAN_SITE_EXTRA_S
weeks_in = (s["timestamp"] - START_DATE).dt.days // 7
# slow drift, anchored so the most recent week has no offset (earlier weeks are faster)
s["profile_load_s"] += PROFILE_DRIFT_S_PER_WEEK * (weeks_in - weeks_in.max())
s["profile_load_s"] = s["profile_load_s"].clip(lower=0.5)
s.loc[~on_net, "interactive_s"] += OFF_NETWORK_EXTRA_S
s.loc[win11, "gpo_s"] += WIN11_GPO_EXTRA_S * lognormal(1, 0.25, win11.sum())
s.loc[s["big_profile"], "profile_load_s"] += lognormal(90, 0.4, s["big_profile"].sum())

# Server load: many logons on one server in the same 15 minutes slow each other.
bucket = s["timestamp"].dt.floor(LOAD_WINDOW)
logons = s[is_logon].assign(bucket=bucket)
concurrent = logons.groupby(["server", "bucket"])["user_id"].transform("size")
load_extra = (concurrent - LOAD_FREE_CONCURRENT).clip(lower=0) * LOAD_S_PER_CONCURRENT
s.loc[is_logon, "profile_load_s"] += load_extra / 2
s.loc[is_logon, "interactive_s"] += load_extra / 2

phase_cols = list(PHASES)
s[phase_cols] = s[phase_cols].round(2)
s["logon_seconds"] = s[phase_cols].sum(axis=1).round(1)
s["reconnect_seconds"] = lognormal(6, 0.5, n)
s.loc[~on_net, "reconnect_seconds"] += 2
old_client = s["workspace_app_version"] == OUTDATED_CLIENT
s.loc[old_client, "reconnect_seconds"] += OUTDATED_RECONNECT_EXTRA_S
s.loc[old_client, "ica_latency_ms"] += OUTDATED_ICA_LATENCY_EXTRA_MS
s["reconnect_seconds"] = s["reconnect_seconds"].round(1)
s.loc[is_logon, "reconnect_seconds"] = np.nan
s.loc[~is_logon, phase_cols + ["logon_seconds"]] = np.nan

# =============================================================================
# 5. END-USER EXPERIENCE SCORE (0-100)
# =============================================================================
in_incident = pd.Series(False, index=s.index)
for inc_start, inc_end, _ in EHR_INCIDENTS:
    in_incident |= (s["environment"] == "EHR_APPS") & s["timestamp"].between(inc_start, inc_end)
wait = s["logon_seconds"].fillna(s["reconnect_seconds"])
target = np.where(is_logon, LOGON_TARGET_S, RECONNECT_TARGET_S)
eue = (95
       - 0.12 * (s["ica_rtt_ms"] - 20).clip(lower=0)
       - 0.25 * (wait - target).clip(lower=0)
       + np.where(win11, WIN11_EUE_BONUS, 0)
       - np.where(old_client, OUTDATED_EUE_PENALTY, 0)
       - np.where(in_incident, EHR_INCIDENT_EUE_PENALTY, 0)
       + rng.normal(0, 4, n))
s["eue_score"] = eue.clip(0, 100).round(0)

# =============================================================================
# 6. PLANTED DATA PROBLEMS
# =============================================================================
# (a) Broken latency probe on a few remote users' laptops: network latency is absurd,
#     but ICA RTT (measured separately) is normal -> contradiction.
bad = s["bad_latency_probe"]
s.loc[bad, "network_latency_ms"] = lognormal(12000, 0.6, bad.sum()).round(0)

# (b) Stuck timers: logons over 10 minutes.
logon_idx = s.index[is_logon]
stuck = rng.choice(logon_idx, size=N_STUCK_TIMER_ROWS, replace=False)
s.loc[stuck, "interactive_s"] = lognormal(3000, 1.0, N_STUCK_TIMER_ROWS).round(2) + 600
s.loc[stuck, "logon_seconds"] = s.loc[stuck, phase_cols].sum(axis=1).round(1)

# (c) Zero-second logons.
zero = rng.choice(np.setdiff1d(logon_idx, stuck), size=N_ZERO_ROWS, replace=False)
s.loc[zero, phase_cols + ["logon_seconds"]] = 0.0

# (d) Implausible service/test accounts: hundreds of logons a day, near-zero
#     phases, around the clock.
fake_rows = []
for uid in fake_ids:
    for day in range(N_DAYS):
        for _ in range(rng.integers(*SERVICE_LOGONS_PER_DAY)):
            ts = START_DATE + timedelta(days=day, minutes=float(rng.uniform(0, 1440)))
            fake_rows.append({
                "user_id": uid, "account_format": "service/test", "timestamp": ts,
                "session_type": "logon", "environment": "EHR_APPS",
                "hosting_model": "on-prem", "network_location": "Main Campus",
                "site": "MC", "server": rng.choice(ENVIRONMENTS["EHR_APPS"][2]),
                "os_version": "Windows Server 2022",
                "endpoint_name": f"MC-WS-{rng.integers(1, 2000):04d}",
                "client_ip": f"10.10.99.{rng.integers(10, 250)}",
                "subnet": "10.10.99.0/24",
                "workspace_app_version": "2311",
                "connection_speed_mbps": 900.0, "network_latency_ms": 1.0,
                "ica_rtt_ms": 3.0, "ica_latency_ms": 5.0,
                **{p: round(float(rng.uniform(0, 0.3)), 2) for p in phase_cols},
                "eue_score": 99.0,
            })
fake_df = pd.DataFrame(fake_rows)
fake_df["logon_seconds"] = fake_df[phase_cols].sum(axis=1).round(1)
s = pd.concat([s, fake_df], ignore_index=True)

# Session IDs, assigned before duplication so duplicates share an ID.
s = s.sort_values("timestamp").reset_index(drop=True)
s["session_id"] = [f"S{i:07d}" for i in range(1, len(s) + 1)]

# (e) Duplicated feed: one server's rows sent twice on three days.
day_idx = (s["timestamp"] - START_DATE).dt.days
dup = s[(s["server"] == DUPLICATE_FEED_SERVER) & day_idx.isin(DUPLICATE_FEED_DAYS)]
s = pd.concat([s, dup]).sort_values(["timestamp", "session_id"]).reset_index(drop=True)

# =============================================================================
# 7. WRITE FILES
# =============================================================================
OUT_DIR.mkdir(parents=True, exist_ok=True)

session_cols = [
    "session_id", "timestamp", "user_id", "account_format", "session_type",
    "environment", "hosting_model", "server", "os_version", "endpoint_name",
    "client_ip", "subnet", "network_location", "workspace_app_version",
    "connection_speed_mbps", "network_latency_ms", "ica_rtt_ms", "ica_latency_ms",
    "eue_score", "logon_seconds", "reconnect_seconds", *phase_cols,
]
s["timestamp"] = s["timestamp"].dt.round("s")
s[session_cols].to_csv(OUT_DIR / "sessions.csv", index=False)   # full 26 weeks (not on GitHub: too big)
recent_cut = START_DATE + timedelta(days=N_DAYS - RECENT_DAYS_FOR_GITHUB)
s.loc[s["timestamp"] >= recent_cut, session_cols].to_csv(OUT_DIR / "sessions_sample_2days.csv", index=False)

user_cols = ["user_id", "account_format", "role_assumed", "is_clinician_assumed",
             "home_site", "primary_environment", "device_pattern", "shift_pattern"]
users[user_cols].assign(home_site=users["home_site"].map(lambda c: SITES[c][0])) \
    .to_csv(OUT_DIR / "users.csv", index=False)

# Simulated EHR vendor feed: one row per 5 minutes.
intervals = pd.date_range(START_DATE, START_DATE + timedelta(days=N_DAYS),
                          freq="5min", inclusive="left")
ehr_activity = (s.drop_duplicates("session_id").query("environment == 'EHR_APPS'")["timestamp"].dt.floor("5min")
                .value_counts().reindex(intervals, fill_value=0))
load = ehr_activity / max(ehr_activity.max(), 1)
avg_ms = EHR_BASE_RESPONSE_MS * (1 + 0.25 * load) * lognormal(1, 0.08, len(intervals))
for inc_start, inc_end, mult in EHR_INCIDENTS:
    incident = (intervals >= inc_start) & (intervals < inc_end)
    avg_ms = np.where(incident, avg_ms * mult, avg_ms)
ehr_feed = pd.DataFrame({
    "interval_start": intervals,
    "ehr_vendor": EHR_VENDOR,
    "environment": "EHR_APPS",
    "transactions": (ehr_activity.values * 40 + rng.poisson(30, len(intervals))),
    "avg_server_response_ms": avg_ms.round(0),
    "p90_server_response_ms": (avg_ms * lognormal(2.2, 0.1, len(intervals))).round(0),
    "source": "SIMULATED - hypothetical vendor API schema",
})
ehr_feed.to_csv(OUT_DIR / "ehr_feed.csv", index=False)

pd.DataFrame([
    {"environment": k, "description": v[0], "hosting_model": v[1],
     "servers": len(v[2]) + (len(WIN11_HOSTS) if k == "VDI" else 0)}
    for k, v in ENVIRONMENTS.items()
]).to_csv(OUT_DIR / "environments.csv", index=False)

# =============================================================================
# 8. GROUND TRUTH + SANITY SUMMARY
# =============================================================================
real = s[~s["user_id"].isin(fake_ids)].drop_duplicates("session_id")
good = real[(real["session_type"] == "logon")
            & real["logon_seconds"].between(0.1, 600)]
lg = good["logon_seconds"]
rc = real["reconnect_seconds"].dropna()
n_logon_real = (real["session_type"] == "logon").sum()

def pct_within(x, t):
    return 100 * (x <= t).mean()

w1 = good[good["timestamp"].between(WIN11_CUTOVER - timedelta(days=7), WIN11_CUTOVER, inclusive="left")]
w2 = good[good["timestamp"] >= WIN11_CUTOVER]
vdi_w11_grp = good["user_id"].isin(users.loc[users["win11_group"], "user_id"]) & (good["environment"] == "VDI")
vdi_w10_grp = ~good["user_id"].isin(users.loc[users["win11_group"], "user_id"]) & (good["environment"] == "VDI")

def med(x):
    return f"{x.median():.1f}"

summary = f"""# Ground truth for the synthetic dataset

Generated by `generate_data.py` (seed {SEED}). **Everything here is invented.**
The health system is "{SYSTEM_NAME}": {len(SITES)} sites, {N_USERS:,} real users plus
{N_IMPLAUSIBLE_ACCOUNTS} service/test accounts, {START_DATE:%a %d %b %Y} to
{(START_DATE + timedelta(days=N_DAYS - 1)):%a %d %b %Y}.

Use this file to check the dashboard: it should find each item below, at about the
stated size, and should **not** report effects that are not listed.

## Files

| File | Rows | What it is |
| --- | ---: | --- |
| sessions.csv | {len(s):,} | One row per logon or reconnect, 26 weeks, as a Citrix monitoring tool might export it (includes the planted problems). **Too big for GitHub; rebuilt by running this script** |
| sessions_sample_2days.csv | {(s.timestamp >= recent_cut).sum():,} | The same, last 2 days only: a small sample to browse (kept on GitHub) |
| users.csv | {len(users):,} | One row per account. `role_assumed` and `is_clinician_assumed` are **not in the monitoring data**; they stand in for an HR or EHR roster |
| environments.csv | {len(ENVIRONMENTS)} | Configured environments, including one with zero users |

## Headline numbers after cleaning (for spot checks)

Cleaning used here: drop service/test accounts, drop duplicate session_ids, keep logons
between 0.1 s and 600 s.

- Clean logons: {len(lg):,}; reconnects: {len(rc):,}
  (1 reconnect per {n_logon_real / max(len(rc), 1):.0f} logons)
- Logon median {lg.median():.1f} s, P90 {lg.quantile(0.9):.1f} s,
  {pct_within(lg, LOGON_TARGET_S):.0f}% within {LOGON_TARGET_S} s, mean {lg.mean():.1f} s
- Reconnect median {rc.median():.1f} s, {pct_within(rc, RECONNECT_TARGET_S):.0f}% within {RECONNECT_TARGET_S} s

## Planted effects (real patterns to discover)

| Effect | Planted size | Observed median logon (s) |
| --- | --- | --- |
| `employee-id` account format slower (profile load) | +{ACCOUNT_FORMATS['employee-id'][2]} s | employee-id {med(good[good.account_format=='employee-id'].logon_seconds)} vs first.last {med(good[good.account_format=='first.last'].logon_seconds)} |
| Published-apps farm slower than EHR farm (logon scripts) | +{PUB_APPS_EXTRA_S} s | PUB_APPS {med(good[good.environment=='PUB_APPS'].logon_seconds)} vs EHR_APPS {med(good[good.environment=='EHR_APPS'].logon_seconds)} |
| Riverside Clinic WAN-constrained (interactive phase, latency ~35 ms, ~20 Mbps) | +{WAN_SITE_EXTRA_S} s | Riverside {med(good[good.network_location=='Riverside Clinic'].logon_seconds)} vs Main Campus {med(good[good.network_location=='Main Campus'].logon_seconds)} |
| Off-network (VPN/Home/Hotspot) slower | +{OFF_NETWORK_EXTRA_S} s plus higher latency | off-network {med(good[good.network_location.isin(['VPN','Home','Hotspot'])].logon_seconds)} |
| Shift-start load: >{LOAD_FREE_CONCURRENT} logons on one server in {LOAD_WINDOW} | +{LOAD_S_PER_CONCURRENT} s each | 7-11 AM {med(good[good.timestamp.dt.hour.between(7,10)].logon_seconds)} vs other hours {med(good[~good.timestamp.dt.hour.between(7,10)].logon_seconds)} |
| {BIG_PROFILE_USERS} users with huge profiles (true outliers: keep, show in tail) | about +90 s | stay in the P90 tail |
| Mixed-device clinicians (desktop + thin client) rarely reconnect | roaming broken | see reconnect rate by device pattern in users.csv |
| Outdated Citrix Workspace app {OUTDATED_CLIENT} | reconnect +{OUTDATED_RECONNECT_EXTRA_S} s, EUE -{OUTDATED_EUE_PENALTY} | reconnect median {real[real.workspace_app_version==OUTDATED_CLIENT].reconnect_seconds.median():.1f} s vs {real[real.workspace_app_version!=OUTDATED_CLIENT].reconnect_seconds.median():.1f} s on other versions |

## Simulated EHR vendor feed (ehr_feed.csv)

**Hypothetical schema** standing in for an {EHR_VENDOR} performance API.
Planted incident: {EHR_INCIDENT_START:%a %d %b %H:%M}-{EHR_INCIDENT_END:%H:%M}, EHR server response
{EHR_INCIDENT_MULTIPLIER:.0f}x normal. EHR-farm users lose about {EHR_INCIDENT_EUE_PENALTY:.0f} EUE points,
but **Citrix logon and latency numbers do not change**: only the vendor feed explains it.

## Six-month history (visible only in the Trends view)

| Planted | When | Expected effect |
| --- | --- | --- |
| Slow profile growth for every user | all 26 weeks | profile load +{PROFILE_DRIFT_S_PER_WEEK} s per week, about +{PROFILE_DRIFT_S_PER_WEEK * 25:.1f} s from first to last week. Never moves 2 s in one week |
| Westfield Outpatient WAN upgraded | {FIXED_SITE_UPGRADE:%a %d %b} | Westfield logon median drops about {WAN_SITE_EXTRA_S:.0f} s and stays down; speed ~20 to ~300 Mbps |
| Flu season | from {FLU_SEASON_START:%d %b} | about 12% more clinician shifts, so slightly heavier shift-change load |
| Earlier EHR back-end incident | {EHR_INCIDENTS[0][0]:%a %d %b %H:%M}-{EHR_INCIDENTS[0][1]:%H:%M} | {EHR_INCIDENTS[0][2]}x server response; EUE drop for EHR-farm users |

Measured: Westfield median logon {med(good[(good.network_location == 'Westfield Outpatient') & good.timestamp.between(FIXED_SITE_UPGRADE - timedelta(days=56), FIXED_SITE_UPGRADE, inclusive='left')].logon_seconds)} s in the 8 weeks before the upgrade,
{med(good[(good.network_location == 'Westfield Outpatient') & good.timestamp.between(FIXED_SITE_UPGRADE, FIXED_SITE_UPGRADE + timedelta(days=56), inclusive='left')].logon_seconds)} s in the 8 weeks after.
System median logon: first 4 weeks {med(good[good.timestamp < START_DATE + timedelta(days=28)].logon_seconds)} s, last 4 weeks {med(good[good.timestamp >= recent_cut].logon_seconds)} s.

## Windows 11 VDI before/after (most recent week)

On {WIN11_CUTOVER:%a %d %b}, {int(users['win11_group'].sum())} of {len(vdi_users)} VDI users moved to
Windows 11 hosts (`vdi-w11-*`). The rest stayed on Windows 10, so they are a comparison group.

- Planted: Windows 11 adds about **+{WIN11_GPO_EXTRA_S} s in the GPO phase** but **+{WIN11_EUE_BONUS} EUE points** in session.
- Moved group, VDI median logon: week before {med(w1[vdi_w11_grp.loc[w1.index]].logon_seconds)} s, week after {med(w2[vdi_w11_grp.loc[w2.index]].logon_seconds)} s
- Stayed on Win10, VDI median logon: week before {med(w1[vdi_w10_grp.loc[w1.index]].logon_seconds)} s, week after {med(w2[vdi_w10_grp.loc[w2.index]].logon_seconds)} s
- Between the last two weeks nothing else changes except the Friday EHR incident (and slow drift). Any other "change" is random noise.

## Planted data problems (validation should catch and count these)

| Problem | Count | How to detect |
| --- | ---: | --- |
| Service/test accounts | {N_IMPLAUSIBLE_ACCOUNTS} accounts, {len(fake_df):,} sessions | {SERVICE_LOGONS_PER_DAY[0]}-{SERVICE_LOGONS_PER_DAY[1]} logons a day, sub-second logons, around the clock |
| Stuck timers (logon > 10 min) | {N_STUCK_TIMER_ROWS} rows | logon_seconds > 600 |
| Zero-second logons | {N_ZERO_ROWS} rows | logon_seconds = 0 |
| Duplicated feed from `{DUPLICATE_FEED_SERVER}` | {len(dup):,} extra rows | repeated session_id ({', '.join((START_DATE + timedelta(days=d)).strftime('%a %d %b') for d in DUPLICATE_FEED_DAYS)}) |
| Broken latency probe on {N_BAD_LATENCY_USERS} remote users | {int(bad.sum())} rows | network_latency_ms in the thousands while ica_rtt_ms is normal |
| Environment with zero users | 1 (VENDOR_EHR) | in environments.csv, absent from sessions.csv |
| ehr_feed.csv | {len(ehr_feed):,} rows | 5-minute intervals, simulated |

Effect of the bad latency rows: mean network latency
{real.network_latency_ms.mean():.0f} ms with them, {real[~real.index.isin(real[real.network_latency_ms > 1000].index)].network_latency_ms.mean():.0f} ms without;
median ICA RTT {real.ica_rtt_ms.median():.0f} ms.

## No effect planted (the dashboard should not "find" these)

- Citrix Workspace app versions other than {OUTDATED_CLIENT}
- Day of week (other than fewer non-clinical staff at weekends)
- Week 1 vs week 2, except the Windows 11 group and the EHR incident
"""
(OUT_DIR / "ground_truth.md").write_text(summary)
print(summary)
