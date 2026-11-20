# Clinician Experience Analytics

**A prototype analytics product that shows health-system leaders why clinicians wait to sign in to the EHR, what it costs, and what would fix it.**

Hospitals deliver their EHR to clinicians through Citrix and virtual desktops. Monitoring tools measure every sign-in, but the output is usually a technical report that leaders do not read and clinicians never see. This prototype turns that data into decisions: what changed, why, who owns the fix, and whether it worked, explained differently for a CNO, a CFO, a CIO, the IT team and the clinicians themselves.

> **All data is synthetic.** The health system ("Example Health"), its sites, 3,000 users and six months of sign-ins are invented. IP addresses come only from ranges reserved for private networks and documentation.

![Overview](docs/screenshots/overview.png)

## What it does

| Page | For | What it shows |
| --- | --- | --- |
| **Overview** | CIO, CFO, CNO | What changed this week, an experience score and grade, median / P90 / % within target, cost of lost time in dollars and FTEs, top fixes, and whether completed fixes worked |
| **In plain English** | Each audience | The same week explained without jargon, in five versions. Every number is underlined, links to its source and is checked against the data |
| **Trends** | Everyone | 26 weeks with a normal-range band, change-log events, and slow drift broken down by logon phase |
| **Fix list** | IT leadership | Each root cause with evidence, estimated time recoverable, fix, owner, due date and status |
| **Clinicians** | Clinical informaticists | Report cards for struggling clinicians, many of whom have stopped reporting, plus a short, non-technical note to share with each |
| **IT detail** | Citrix and network teams | Logon phases by environment, hour-of-day load, sites (on- and off-network kept separate), client versions, servers |
| **Live (replay)** | Operations | A morning replayed as a real-time feed, including an EHR back-end incident that only the vendor feed can explain |
| **Data quality / Methods** | Everyone | Every excluded record and why; every formula and threshold |

A **Compare** menu at the top switches between this week vs a 4-week baseline (default), the last two weeks, before vs after a change, or any two weeks.

## Findings the prototype surfaces

The synthetic data has known effects planted in it (`output/data/ground_truth.md`), and the analysis recovers them without being told where they are:

- **Slow drift is the biggest cost, and invisible week to week.** User profiles grow 0.15 s a week. No single week moves enough to flag, but over six months it adds about 3.4 s to every sign-in and becomes the largest item on the fix list. Only the trend view shows it.
- **Fixes are checked, not assumed.** A site's network upgrade is measured 8 weeks before and after: median sign-in 35.0 s → 31.1 s, and sign-ins within target 27% → 45%.
- **Some problems are outside the monitoring's view.** An EHR back-end slowdown cuts the experience score from 92 to 78 for 249 clinicians while Citrix timings stay normal. A simulated vendor API feed is what explains it.
- **A rollout's side effect is isolated.** Users moved to Windows 11 sign in about 6 s slower, while a comparison group left on Windows 10 does not change.
- **Bad data is caught before it reaches a chart.** Service accounts, a duplicated feed, stuck timers and latency readings that contradict the Citrix round trip (raw mean 70 ms against a 17 ms ICA RTT) are excluded and counted.

<table><tr>
<td><img src="docs/screenshots/trends.png" alt="Trends"></td>
<td><img src="docs/screenshots/plain-hover.png" alt="Plain-English summary with checked numbers"></td>
</tr><tr>
<td><img src="docs/screenshots/fixes.png" alt="Fix list"></td>
<td><img src="docs/screenshots/live.png" alt="Live replay with vendor-feed alert"></td>
</tr></table>

## Reporting standards behind every view

1. **Standard measures:** median (typical clinician), P90 (worst-off 10%), % within target, and a count of excluded records with reasons. Means only for cost totals.
2. **Validate before display:** implausible values, duplicated feeds, empty environments and contradictory measures are flagged first.
3. **Compare like with like:** on-network and off-network results are never mixed.
4. **Show what changed** at the top, and stay quiet about noise: small segments are not judged, and the 4-week baseline is steadier than week vs week.
5. **Actions have owners and dates,** and later periods show whether they worked.
6. **Cost fitted to the reader:** excess seconds above target × a labeled hourly cost, FTEs, minutes per clinician-shift.
7. **State what the data cannot see,** such as delays inside the EHR after sign-in.

## Plain English, with checked numbers

Leaders asked for "the AI version" of technical reports. The summaries in `narratives/summaries.json` are written as a proof of concept, with every number tagged to the computed fact it cites (`[[about 34 seconds|median_now]]`). Each build checks all 58 tagged numbers against the data and **refuses to finish if any is wrong**, listing the sentences to fix. Generating the text live with an AI model would reuse the same check: Python computes every number, and the AI only puts them into words.

## How it is built

- **Python (pandas, numpy)** does all the analysis. `generate_data.py` invents 26 weeks of data; `build_site.py` validates it, computes weekly measures, detects changes, attributes root causes, checks the narratives, and prints hand-calculated spot checks.
- **A static site** (HTML, CSS, JavaScript, hand-built SVG charts) displays the results. It opens with a double-click, with no server, framework or install. Light and dark mode; works at phone width.
- `output/data/weekly_summary.csv` holds every weekly number behind the trend charts, so results can be checked in Excel.

```
pip install pandas numpy
python generate_data.py   # about 1 minute; writes output/data/
python build_site.py      # writes output/site/data.js
```

Then open `output/site/index.html`. The full session-level file (~250 MB) is not in the repository; `output/data/sessions_sample_2days.csv` is a small sample.

## My role, and how it was built

I designed the product, the reporting standards, the audiences and the checks, and verified the output. The code was written with **Claude Code** (Anthropic's AI coding assistant) under my direction: an AI-first way of working that took this from idea to working prototype in days.

Former executive director of a federal health-data organization, where I led national reporting programs for 17 years.
