#!/usr/bin/env python3
"""
f5500_demo.py -- Form 5500 (DOL EBSA bulk) demo builder.

What it does
------------
Streams one plan-year of the DOL bulk files (no third-party packages, only the
standard library), builds a plan-level panel that joins the main Form 5500 with
Schedule H (auditor, opinion, fees), Schedule R (funding) and Schedule C
Part 1 Item 1 (service providers), and writes:

    outputs/panel_<year>_<group>.csv.gz   one row per filing (panel)
    outputs/table1_groups.csv             sample by plan type
    outputs/table2_audit.csv              auditor / opinion / fee stats by plan type
    outputs/table3_top_auditors.csv       top audit firms by plan type
    outputs/table4_top_providers.csv      top Schedule C providers (multiemployer)
    outputs/fig_auditors.svg              bar chart, top auditors (multiemployer)
    outputs/validation.json               row counts and field-coverage checks
    outputs/slice_300.csv                 small shareable slice (reservoir sample)

Usage
-----
    python f5500_demo.py --year 2022 --group Latest --root "D:/Form 5500" --out outputs
    python f5500_demo.py --year 2022 --group All    # All = every filing received,
                                                     # incl. superseded versions

Design notes (see README.md for the manual / judgment parts)
------------------------------------------------------------
- Files are latin-1, not utf-8.
- Schedules join the main filing on ACK_ID (the only key that is complete).
- Plan identity over time is (SPONSOR_DFE_EIN, SPONS_DFE_PN), not name.
- Entity code labels were verified against the Form 5500 instructions
  (1=multiemployer, 2=single-employer, 3=multiple-employer, 4=DFE) and, for
  code 1, cross-checked against Schedule MB/SB attachment; opinion codes
  1=unqualified, 2=qualified, 3=disclaimer, 4=adverse.
"""
from __future__ import annotations

import argparse
import collections
import csv
import gzip
import io
import json
import os
import random
import re
import statistics
import sys
import zipfile

# ---------------------------------------------------------------- helpers

def zpath(root: str, year: int, group: str, name: str) -> str:
    p = os.path.join(root, str(year), group, name + ".zip")
    if not os.path.exists(p):
        raise FileNotFoundError(p)
    return p


def rows_of(zpath_: str):
    """Yield dict rows from the first .csv inside a DOL zip."""
    with zipfile.ZipFile(zpath_) as z:
        csv_name = [n for n in z.namelist() if n.lower().endswith(".csv")][0]
        with z.open(csv_name) as fh:
            text = io.TextIOWrapper(fh, encoding="latin-1", newline="")
            for row in csv.DictReader(text):
                yield row


def num(s):
    if s is None:
        return None
    s = s.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def norm_firm(s: str) -> str:
    """Light normalization for grouping auditor names (MANUAL step: check variants)."""
    s = s.upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for suf in (" PLLC", " LLP", " LLC", " PC", " PA", " LTD", " INC"):
        if s.endswith(suf):
            s = s[: -len(suf)]
            break
    return s


def med(xs):
    return statistics.median(xs) if xs else None


def fmt(x, nd=0):
    if x is None:
        return ""
    if nd == 0:
        return f"{x:,.0f}"
    return f"{x:,.{nd}f}"


# ---------------------------------------------------------------- steps

MAIN_COLS = [
    "ACK_ID", "FORM_TAX_PRD", "FORM_PLAN_YEAR_BEGIN_DATE", "TYPE_PLAN_ENTITY_CD",
    "COLLECTIVE_BARGAIN_IND", "PLAN_NAME", "SPONSOR_DFE_NAME", "SPONSOR_DFE_EIN",
    "SPONS_DFE_PN", "SPONS_DFE_MAIL_US_STATE", "TOT_PARTCP_BOY_CNT",
    "TOT_ACTIVE_PARTCP_CNT", "TYPE_PENSION_BNFT_CODE", "TYPE_WELFARE_BNFT_CODE",
    "SCH_H_ATTACHED_IND", "SCH_C_ATTACHED_IND", "SCH_R_ATTACHED_IND",
    "SCH_MB_ATTACHED_IND", "SCH_SB_ATTACHED_IND", "SCH_I_ATTACHED_IND",
    "AMENDED_IND", "FILING_STATUS", "DATE_RECEIVED",
]

SCH_H_COLS = [
    "ACK_ID", "ACCTNT_OPINION_TYPE_CD",
    "ACCT_PERF_LTD_AUDIT_103_8_IND", "ACCT_PERF_LTD_AUDIT_103_12_IND",
    "ACCT_PERF_NOT_LTD_AUDIT_IND",
    "ACCOUNTANT_FIRM_NAME", "ACCOUNTANT_FIRM_EIN", "PROFESSIONAL_FEES_AMT",
    "CONTRACT_ADMIN_FEES_AMT", "INVST_MGMT_FEES_AMT", "OTHER_ADMIN_FEES_AMT",
    "TOT_ASSETS_EOY_AMT", "NET_ASSETS_EOY_AMT",
]

SCH_R_COLS = [
    "ACK_ID", "PEN_EMPLR_CONTRIB_RQR_AMT", "PEN_EMPLR_CONTRIB_PAID_AMT",
    "PEN_FUNDING_DEFICIENCY_AMT", "PEN_WITHDRW_LIAB_AMT",
    "PEN_EMPLRS_WITHDRW_PREV_CNT",
]

GROUP_LABEL = {
    "multiemployer": "Multiemployer (entity code 1)",
    "cb_single": "Single-employer, collectively bargained",
    "single_other": "Single-employer, not CB",
    "multiple": "Multiple-employer (3)",
    "dfe": "DFE (4)",
    "other": "Other / blank",
}


def assign_group(main: dict) -> str:
    e = (main.get("TYPE_PLAN_ENTITY_CD") or "").strip()
    cb = (main.get("COLLECTIVE_BARGAIN_IND") or "").strip()
    if e == "1":
        return "multiemployer"
    if e == "2":
        return "cb_single" if cb == "1" else "single_other"
    if e == "3":
        return "multiple"
    if e == "4":
        return "dfe"
    return "other"


def load_schedules(root, year, group, stats):
    h = {}
    for r in rows_of(zpath(root, year, group, "Schedule H")):
        h[r["ACK_ID"]] = r
    stats["sched_h_rows"] = len(h)

    rh = {}
    for r in rows_of(zpath(root, year, group, "Schedule R Parts 1-4 and 6")):
        rh[r["ACK_ID"]] = r
    stats["sched_r_rows"] = len(rh)

    cprov = collections.Counter()
    pba = stats.setdefault("_prov_by_ack", collections.defaultdict(collections.Counter))
    for r in rows_of(zpath(root, year, group, "Schedule C Part 1, Item 1")):
        ack = r["ACK_ID"]
        cprov[ack] += 1
        nm = (r.get("PROVIDER_ELIGIBLE_NAME") or "").strip().upper()
        if nm:
            stats["_prov_names"][nm] += 1
            pba[ack][nm] += 1
    stats["sched_c_item1_rows"] = sum(cprov.values())
    return h, rh, cprov


def build(root, year, group, outdir, slice_n=300):
    os.makedirs(outdir, exist_ok=True)
    stats = {"year": year, "group": group, "root": root, "_prov_names": collections.Counter()}

    H, R, CP = load_schedules(root, year, group, stats)

    # accumulators
    grp_count = collections.Counter()
    multi_acks = set()
    grp_participants = collections.defaultdict(list)
    grp_withH = collections.Counter()
    grp_withC = collections.Counter()
    grp_withMB = collections.Counter()
    grp_withSB = collections.Counter()

    aud_n = collections.Counter()             # audited (non-blank opinion) per group
    aud_op = collections.Counter()            # (group, opinion code)
    aud_ltd = collections.Counter()           # limited scope (103-8) == 1
    aud_notltd = collections.Counter()        # "not limited scope" == 1
    aud_fee_zero = collections.Counter()
    aud_fee_blank = collections.Counter()
    aud_fees = collections.defaultdict(list)  # professional fees (positive only)
    aud_fpp = collections.defaultdict(list)   # fees per participant
    aud_firms = collections.defaultdict(collections.Counter)  # group -> firm -> n
    aud_firm_missing = collections.Counter()
    scope_comb = collections.Counter()        # (ltd_103_8, not_ltd) when both in 0/1
    scope_comb_multi = collections.Counter()  # same, multiemployer only

    panel_rows = []
    rng = random.Random(20261221)
    reservoir = []
    n_main = 0
    ack_seen = set()
    dup = 0
    out_panel = os.path.join(outdir, f"panel_{year}_{group.lower()}.csv.gz")

    panel_fields = [
        "ack_id", "group", "entity_code", "cb_ind", "plan_year_end", "sponsor_name",
        "sponsor_ein", "pn", "state", "plan_name", "participants", "active_participants",
        "pension_code", "welfare_code", "has_h", "has_c", "has_r", "has_mb", "has_sb",
        "h_opinion", "h_ltd_103_8", "h_ltd_103_12", "h_not_ltd",
        "h_auditor", "h_auditor_norm", "h_auditor_ein", "h_prof_fees",
        "h_contract_admin_fees", "h_invst_fees", "h_other_admin_fees", "h_assets_eoy",
        "h_net_assets_eoy", "r_req_contrib", "r_paid_contrib", "r_funding_deficiency",
        "r_withdraw_liab", "c_n_providers", "amended", "date_received",
    ]

    with gzip.open(out_panel, "wt", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=panel_fields)
        w.writeheader()
        for main in rows_of(zpath(root, year, group, "Form 5500")):
            n_main += 1
            ack = main["ACK_ID"]
            if ack in ack_seen:
                dup += 1
            ack_seen.add(ack)
            g = assign_group(main)
            grp_count[g] += 1
            if g == "multiemployer":
                multi_acks.add(ack)

            parts = num(main.get("TOT_PARTCP_BOY_CNT"))
            if parts is not None:
                grp_participants[g].append(parts)

            h = H.get(ack)
            r = R.get(ack)
            has_h = (main.get("SCH_H_ATTACHED_IND") or "") == "1"
            if has_h:
                grp_withH[g] += 1
            if (main.get("SCH_C_ATTACHED_IND") or "") == "1":
                grp_withC[g] += 1
            if (main.get("SCH_MB_ATTACHED_IND") or "") == "1":
                grp_withMB[g] += 1
            if (main.get("SCH_SB_ATTACHED_IND") or "") == "1":
                grp_withSB[g] += 1

            rec = {
                "ack_id": ack, "group": g,
                "entity_code": (main.get("TYPE_PLAN_ENTITY_CD") or "").strip(),
                "cb_ind": (main.get("COLLECTIVE_BARGAIN_IND") or "").strip(),
                "plan_year_end": main.get("FORM_TAX_PRD", ""),
                "sponsor_name": (main.get("SPONSOR_DFE_NAME") or "")[:120],
                "sponsor_ein": main.get("SPONSOR_DFE_EIN", ""),
                "pn": main.get("SPONS_DFE_PN", ""),
                "state": (main.get("SPONS_DFE_MAIL_US_STATE") or "").strip(),
                "plan_name": (main.get("PLAN_NAME") or "")[:120],
                "participants": fmt(parts) if parts is not None else "",
                "active_participants": main.get("TOT_ACTIVE_PARTCP_CNT", "") or "",
                "pension_code": main.get("TYPE_PENSION_BNFT_CODE", ""),
                "welfare_code": main.get("TYPE_WELFARE_BNFT_CODE", ""),
                "has_h": int(has_h), "has_c": int((main.get("SCH_C_ATTACHED_IND") or "") == "1"),
                "has_r": int((main.get("SCH_R_ATTACHED_IND") or "") == "1"),
                "has_mb": int((main.get("SCH_MB_ATTACHED_IND") or "") == "1"),
                "has_sb": int((main.get("SCH_SB_ATTACHED_IND") or "") == "1"),
                "amended": main.get("AMENDED_IND", ""), "date_received": main.get("DATE_RECEIVED", ""),
            }

            if h is not None:
                op = (h.get("ACCTNT_OPINION_TYPE_CD") or "").strip()
                firm = (h.get("ACCOUNTANT_FIRM_NAME") or "").strip().upper()
                ltd = (h.get("ACCT_PERF_LTD_AUDIT_103_8_IND") or "").strip()
                ltd12 = (h.get("ACCT_PERF_LTD_AUDIT_103_12_IND") or "").strip()
                notltd = (h.get("ACCT_PERF_NOT_LTD_AUDIT_IND") or "").strip()
                rec.update({
                    "h_opinion": op, "h_ltd_103_8": ltd, "h_ltd_103_12": ltd12,
                    "h_not_ltd": notltd, "h_auditor": firm[:60],
                    "h_auditor_norm": norm_firm(firm) if firm else "",
                    "h_auditor_ein": (h.get("ACCOUNTANT_FIRM_EIN") or "").strip(),
                    "h_prof_fees": (h.get("PROFESSIONAL_FEES_AMT") or "").strip(),
                    "h_contract_admin_fees": (h.get("CONTRACT_ADMIN_FEES_AMT") or "").strip(),
                    "h_invst_fees": (h.get("INVST_MGMT_FEES_AMT") or "").strip(),
                    "h_other_admin_fees": (h.get("OTHER_ADMIN_FEES_AMT") or "").strip(),
                    "h_assets_eoy": (h.get("TOT_ASSETS_EOY_AMT") or "").strip(),
                    "h_net_assets_eoy": (h.get("NET_ASSETS_EOY_AMT") or "").strip(),
                })
                if op:  # non-blank opinion == accountant's (IQPA) report attached
                    aud_n[g] += 1
                    aud_op[(g, op)] += 1
                    if ltd == "1":
                        aud_ltd[g] += 1
                    if notltd == "1":
                        aud_notltd[g] += 1
                    if ltd in ("0", "1") and notltd in ("0", "1"):
                        scope_comb[(ltd, notltd)] += 1
                        if g == "multiemployer":
                            scope_comb_multi[(ltd, notltd)] += 1
                    fees_raw = (h.get("PROFESSIONAL_FEES_AMT") or "").strip()
                    fees = num(fees_raw)
                    if fees is None:
                        aud_fee_blank[g] += 1
                    elif fees == 0:
                        aud_fee_zero[g] += 1
                    else:
                        aud_fees[g].append(fees)
                        if parts and parts > 0:
                            aud_fpp[g].append(fees / parts)
                    if firm:
                        aud_firms[g][norm_firm(firm)] += 1
                    else:
                        aud_firm_missing[g] += 1

            if r is not None:
                rec.update({
                    "r_req_contrib": (r.get("PEN_EMPLR_CONTRIB_RQR_AMT") or "").strip(),
                    "r_paid_contrib": (r.get("PEN_EMPLR_CONTRIB_PAID_AMT") or "").strip(),
                    "r_funding_deficiency": (r.get("PEN_FUNDING_DEFICIENCY_AMT") or "").strip(),
                    "r_withdraw_liab": (r.get("PEN_WITHDRW_LIAB_AMT") or "").strip(),
                })
            rec["c_n_providers"] = CP.get(ack, 0)
            w.writerow({k: rec.get(k, "") for k in panel_fields})

            # reservoir sample for a shareable slice
            if len(reservoir) < slice_n:
                reservoir.append(rec)
            else:
                j = rng.randrange(n_main)
                if j < slice_n:
                    reservoir[j] = rec

    stats.update({
        "main_rows": n_main, "unique_ack": len(ack_seen), "duplicate_ack": dup,
        "panel_rows_written": n_main,
    })

    # top Schedule C providers, multiemployer plans only (table 4)
    prov_multi = collections.Counter()
    pba = stats.get("_prov_by_ack", {})
    for a in multi_acks:
        prov_multi.update(pba.get(a, {}))

    return {
        "stats": stats, "grp_count": grp_count, "grp_participants": grp_participants,
        "grp_withH": grp_withH, "grp_withC": grp_withC, "grp_withMB": grp_withMB,
        "grp_withSB": grp_withSB, "aud_n": aud_n, "aud_op": aud_op, "aud_ltd": aud_ltd,
        "aud_notltd": aud_notltd, "aud_fee_zero": aud_fee_zero, "aud_fee_blank": aud_fee_blank,
        "aud_fees": aud_fees, "aud_fpp": aud_fpp, "aud_firms": aud_firms,
        "aud_firm_missing": aud_firm_missing, "reservoir": reservoir,
        "scope_comb": scope_comb, "scope_comb_multi": scope_comb_multi,
        "prov_multi": prov_multi,
        "panel_fields": panel_fields, "out_panel": out_panel,
    }


# ---------------------------------------------------------------- outputs

def write_tables(acc, outdir):
    st = acc["stats"]
    groups = [g for g, _ in acc["grp_count"].most_common()]

    # table 1
    p1 = os.path.join(outdir, "table1_groups.csv")
    with open(p1, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "label", "n_plans", "share_of_plans", "sum_participants",
                    "median_participants", "n_with_schH", "n_with_schC",
                    "n_with_schMB", "n_with_schSB"])
        tot = sum(acc["grp_count"].values())
        for g in groups:
            n = acc["grp_count"][g]
            parts = acc["grp_participants"].get(g, [])
            w.writerow([g, GROUP_LABEL.get(g, g), n, f"{n/tot:.3f}" if tot else "",
                        fmt(sum(parts)), fmt(med(parts)),
                        acc["grp_withH"].get(g, 0), acc["grp_withC"].get(g, 0),
                        acc["grp_withMB"].get(g, 0), acc["grp_withSB"].get(g, 0)])

    # table 2
    p2 = os.path.join(outdir, "table2_audit.csv")
    with open(p2, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "label", "n_with_opinion", "share_unqualified", "share_qualified",
                    "share_disclaimer", "share_adverse", "share_ltd_103_8", "share_not_ltd",
                    "share_fees_blank", "share_fees_zero",
                    "median_prof_fees_if_positive", "median_prof_fees_per_participant",
                    "n_distinct_auditors", "top10_auditor_share", "share_blank_auditor_name"])
        for g in groups:
            n = acc["aud_n"].get(g, 0)
            if not n:
                continue
            op = {c: acc["aud_op"].get((g, c), 0) for c in "1234"}
            firms = acc["aud_firms"].get(g, collections.Counter())
            top10 = sum(v for _, v in firms.most_common(10))
            w.writerow([g, GROUP_LABEL.get(g, g), n,
                        f"{op['1']/n:.3f}", f"{op['2']/n:.3f}", f"{op['3']/n:.3f}", f"{op['4']/n:.3f}",
                        f"{acc['aud_ltd'].get(g, 0)/n:.3f}",
                        f"{acc['aud_notltd'].get(g, 0)/n:.3f}",
                        f"{acc['aud_fee_blank'].get(g, 0)/n:.3f}",
                        f"{acc['aud_fee_zero'].get(g, 0)/n:.3f}",
                        fmt(med(acc["aud_fees"].get(g, []))),
                        fmt(med(acc["aud_fpp"].get(g, [])), 1),
                        len(firms), f"{top10/n:.3f}",
                        f"{acc['aud_firm_missing'].get(g, 0)/n:.3f}"])

    # table 3: top auditors per group
    p3 = os.path.join(outdir, "table3_top_auditors.csv")
    with open(p3, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "rank", "auditor", "n_plans", "share_within_group"])
        for g in groups:
            n = acc["aud_n"].get(g, 0)
            if not n:
                continue
            for i, (firm, k) in enumerate(acc["aud_firms"][g].most_common(15), 1):
                w.writerow([g, i, firm, k, f"{k/n:.3f}"])

    # table 4: top Schedule C providers for multiemployer plans
    prov = acc["prov_multi"]
    p4 = os.path.join(outdir, "table4_top_providers.csv")
    with open(p4, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["rank", "provider_name", "n_filings_rows"])
        for i, (nm, k) in enumerate(prov.most_common(20), 1):
            w.writerow([i, nm, k])

    # validation json
    val = {k: v for k, v in st.items() if not k.startswith("_")}
    val["n_groups"] = len(groups)
    val["groups"] = {g: acc["grp_count"][g] for g in groups}
    val["share_with_opinion_multiemployer"] = (
        f"{acc['aud_n'].get('multiemployer', 0) / acc['grp_withH'].get('multiemployer', 1):.3f}")

    def _comp(c):
        t = sum(c.values())
        return f"{(c.get(('1', '0'), 0) + c.get(('0', '1'), 0)) / t:.3f}" if t else ""

    sc, scm = acc.get("scope_comb", collections.Counter()), acc.get("scope_comb_multi", collections.Counter())
    val["scope_flags_both_nonblank_rows"] = sum(sc.values())
    val["scope_flags_complement_share_all"] = _comp(sc)
    val["scope_flags_both_nonblank_rows_multiemployer"] = sum(scm.values())
    val["scope_flags_complement_share_multiemployer"] = _comp(scm)
    with open(os.path.join(outdir, "validation.json"), "w", encoding="utf-8") as fh:
        json.dump(val, fh, indent=2, ensure_ascii=False)

    return p1, p2, p3, p4


def write_figure(acc, outdir, group="multiemployer", topn=12):
    firms = acc["aud_firms"].get(group, collections.Counter()).most_common(topn)
    n = acc["aud_n"].get(group, 0) or 1
    if not firms:
        return None
    W, rowh, left, top = 760, 26, 250, 48
    H = top + rowh * len(firms) + 36
    maxv = max(k for _, k in firms)
    bars = []
    for i, (firm, k) in enumerate(firms):
        y = top + i * rowh
        w = int((W - left - 90) * k / maxv)
        bars.append(
            f'<text x="{left-8}" y="{y+15}" text-anchor="end" font-size="12" '
            f'font-family="Arial" fill="#222">{firm[:42]}</text>'
            f'<rect x="{left}" y="{y+2}" width="{w}" height="16" fill="#3b6ea5"/>'
            f'<text x="{left+w+6}" y="{y+15}" font-size="11" font-family="Arial" '
            f'fill="#333">{k} ({k/n*100:.1f}%)</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}"><rect width="100%" height="100%" fill="#ffffff"/>'
           f'<text x="16" y="26" font-size="15" font-weight="bold" font-family="Arial">'
           f'Top auditors of multiemployer plans, Form 5500 {acc["stats"]["year"]} '
           f'{acc["stats"]["group"]} (n with opinion = {n:,})</text>'
           + "".join(bars) +
           f'<text x="16" y="{H-12}" font-size="10" font-family="Arial" fill="#666">'
           f'Share of audited multiemployer filings (Schedule H, non-blank accountant opinion). '
           f'Source: DOL EBSA Form 5500 bulk files.</text></svg>')
    p = os.path.join(outdir, "fig_auditors.svg")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(svg)
    return p


def write_summary_figure(outdir):
    """3-panel comparison: full-scope audit share, fee per participant, top-10 auditor share."""
    with open(os.path.join(outdir, "table2_audit.csv"), encoding="utf-8") as fh:
        t2 = {r["group"]: r for r in csv.DictReader(fh)}
    try:
        with open(os.path.join(outdir, "validation.json"), encoding="utf-8") as fh:
            year = json.load(fh).get("year", "")
    except OSError:
        year = ""
    def _n(g):
        return int(float(t2[g]["n_with_opinion"]))
    def _p(g, k):
        return f"{float(t2[g][k]) * 100:.1f}%"
    _g3 = ("multiemployer", "cb_single", "single_other")
    blank3 = " / ".join(_p(g, "share_fees_blank") for g in _g3)
    zero3 = " / ".join(_p(g, "share_fees_zero") for g in _g3)
    groups = [("multiemployer", "Multiemployer", "#3b6ea5"),
              ("cb_single", "CB single", "#8bb0cf"),
              ("single_other", "Single, non-CB", "#cfdce7")]
    panels = [
        ("(a) Full-scope audits (% of plans)", "share_not_ltd", [0, 25, 50, 75, 100], 100.0),
        ("(b) Median fee per participant ($)", "median_prof_fees_per_participant",
         [0, 20, 40, 60, 80], 80.0),
        ("(c) Top-10 auditor share (%)", "top10_auditor_share", [0, 10, 20, 30, 40, 50], 50.0),
    ]
    W, H = 900, 420
    x0s = [24, 316, 608]
    pw, pt, pb = 240, 100, 318
    el = []
    el.append(f'<text x="24" y="25" font-size="15" font-weight="bold" font-family="Arial">'
              f'Union-affiliated plans: audit scope, fees and auditor concentration, Form 5500 {year}</text>')
    el.append(f'<text x="24" y="45" font-size="11" font-family="Arial" fill="#555">'
              f"Schedule H filings with a non-blank accountant's opinion: multiemployer {_n('multiemployer'):,}, "
              f"CB single {_n('cb_single'):,}, single non-CB {_n('single_other'):,}.</text>")
    for i, (title, col, ticks, ymax) in enumerate(panels):
        x0 = x0s[i]
        el.append(f'<text x="{x0}" y="70" font-size="12.5" font-weight="bold" '
                  f'font-family="Arial">{title}</text>')
        for t in ticks:
            y = pb - (t / ymax) * (pb - pt)
            el.append(f'<line x1="{x0+22}" y1="{y:.1f}" x2="{x0+22+pw}" y2="{y:.1f}" '
                      f'stroke="#e3e7ec" stroke-width="1"/>')
            el.append(f'<text x="{x0+16}" y="{y+3:.1f}" text-anchor="end" font-size="10" '
                      f'font-family="Arial" fill="#777">{t}</text>')
        for j, (g, glabel, gcol) in enumerate(groups):
            v = float(t2[g][col]) * (100.0 if col != "median_prof_fees_per_participant" else 1.0)
            cx = x0 + 22 + pw * (0.2 + 0.3 * j)
            bw = 44
            bh = (v / ymax) * (pb - pt)
            el.append(f'<rect x="{cx-bw/2:.1f}" y="{pb-bh:.1f}" width="{bw}" height="{bh:.1f}" '
                      f'fill="{gcol}"/>')
            lab = f"{v:.1f}%" if col != "median_prof_fees_per_participant" else f"${v:.1f}"
            el.append(f'<text x="{cx:.1f}" y="{pb-bh-6:.1f}" text-anchor="middle" font-size="12" '
                      f'font-weight="bold" font-family="Arial" fill="#222">{lab}</text>')
            el.append(f'<text x="{cx:.1f}" y="{pb+16}" text-anchor="middle" font-size="10.5" '
                      f'font-family="Arial" fill="#333">{glabel}</text>')
    el.append(f'<text x="24" y="{H-38}" font-size="9.5" font-family="Arial" fill="#666">'
              f'Full-scope = no limited-scope election (29 CFR 2520.103-8 / 103-12). '
              f'Top-10 auditor share = share of audited plans whose auditor is among the 10 '
              f'firms auditing the most plans.</text>')
    el.append(f'<text x="24" y="{H-22}" font-size="9.5" font-family="Arial" fill="#666">'
              f'Median fee = Schedule H professional fees / participants (plans with positive '
              f'fees; blank {blank3} and zero {zero3} of filings). '
              f'Source: DOL EBSA Form 5500 bulk files.</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}"><rect width="100%" height="100%" fill="#ffffff"/>'
           + "".join(el) + '</svg>')
    p = os.path.join(outdir, "fig_summary.svg")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(svg)
    return p


def write_slice(acc, outdir):
    p = os.path.join(outdir, "slice_300.csv")
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=acc["panel_fields"])
        w.writeheader()
        for r in acc["reservoir"]:
            w.writerow({k: r.get(k, "") for k in acc["panel_fields"]})
    return p


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2022)
    ap.add_argument("--group", default="Latest", choices=["Latest", "All"])
    ap.add_argument("--root", default="D:/Form 5500")
    ap.add_argument("--out", default="outputs")
    a = ap.parse_args()

    acc = build(a.root, a.year, a.group, a.out)
    write_tables(acc, a.out)
    write_figure(acc, a.out)
    write_summary_figure(a.out)
    write_slice(acc, a.out)

    st = acc["stats"]
    print(f"main rows: {st['main_rows']:,}  unique ACK_ID: {st['unique_ack']:,}  "
          f"dupes: {st['duplicate_ack']}")
    print("groups:", dict(acc["grp_count"]))
    print("with Sch H:", dict(acc["grp_withH"]))
    print("written:", os.path.join(a.out, "panel_%d_%s.csv.gz" % (a.year, a.group.lower())))
    print("tables: table1_groups.csv table2_audit.csv table3_top_auditors.csv "
          "table4_top_providers.csv validation.json fig_auditors.svg fig_summary.svg slice_300.csv")


if __name__ == "__main__":
    sys.exit(main())
