import concurrent.futures
import csv
import datetime
import io
import json
import os
import urllib.request

FD_LEAGUES = [
    ("E0", "لیگ برتر انگلیس"),
    ("E1", "چمپیونشیپ انگلیس"),
    ("E2", "لیگ ۱ انگلیس"),
    ("E3", "لیگ ۲ انگلیس"),
    ("EC", "نشنال لیگ انگلیس"),
    ("SC0", "لیگ برتر اسکاتلند"),
    ("SC1", "چمپیونشیپ اسکاتلند"),
    ("SC2", "لیگ ۱ اسکاتلند"),
    ("SC3", "لیگ ۲ اسکاتلند"),
]
FD_SEASONS = ["2627", "2526", "2425"]

ESPN_LEAGUES = [
    ("esp.1", "SP1", "لالیگا اسپانیا"),
    ("ita.1", "I1", "سری آ ایتالیا"),
    ("ger.1", "D1", "بوندس‌لیگا آلمان"),
    ("fra.1", "F1", "لیگ ۱ فرانسه"),
    ("ned.1", "N1", "اردیویژه هلند"),
    ("por.1", "P1", "لیگ برتر پرتغال"),
    ("tur.1", "T1", "سوپرلیگ ترکیه"),
    ("uefa.champions", "UCL", "لیگ قهرمانان اروپا"),
]
ESPN_DAYS_BACK = 140
WINDOW = 10
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def get_text(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8-sig", errors="replace")


def safe_int(v):
    try:
        if v is None or str(v).strip() == "":
            return None
        return int(float(str(v).strip()))
    except Exception:
        return None


def parse_fd_dt(d_str, t_str=""):
    d, t = (d_str or "").strip(), (t_str or "").strip()
    if not d:
        return None
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%y %H:%M", "%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.datetime.strptime(f"{d} {t}".strip() if "%H" in fmt else d, fmt)
        except ValueError:
            pass
    return None


def collect_fd(ref_map, today_dt):
    for code, lg_fa in FD_LEAGUES:
        got = 0
        for season in FD_SEASONS:
            if got >= 2:
                break
            url = f"https://www.football-data.co.uk/mmz4281/{season}/{code}.csv"
            try:
                raw = get_text(url)
            except Exception:
                continue
            reader = csv.DictReader(io.StringIO(raw))
            if not reader.fieldnames or "Referee" not in reader.fieldnames:
                continue
            added = 0
            for row in reader:
                ref = (row.get("Referee") or "").strip()
                hm = (row.get("HomeTeam") or "").strip()
                aw = (row.get("AwayTeam") or "").strip()
                dt = parse_fd_dt(row.get("Date", ""), row.get("Time", ""))
                hy, ay = safe_int(row.get("HY")), safe_int(row.get("AY"))
                hg, ag = safe_int(row.get("FTHG")), safe_int(row.get("FTAG"))
                if not ref or not hm or not aw or dt is None or hy is None or ay is None or hg is None or ag is None:
                    continue
                if dt > today_dt + datetime.timedelta(days=1):
                    continue
                hr, ar = safe_int(row.get("HR")) or 0, safe_int(row.get("AR")) or 0
                hf, af = safe_int(row.get("HF")), safe_int(row.get("AF"))
                fouls = (hf + af) if (hf is not None and af is not None) else None
                d_iso = dt.strftime("%Y-%m-%d")
                mk = f"{d_iso}|{hm}|{aw}"
                ref_map.setdefault(ref, {}).setdefault(mk, {
                    "ts": dt.timestamp(), "date": d_iso, "leagueCode": code, "leagueName": lg_fa,
                    "home": hm, "away": aw, "score": f"{hg}-{ag}",
                    "homeYc": hy, "awayYc": ay, "totalYc": hy + ay, "reds": hr + ar, "fouls": fouls
                })
                added += 1
            if added > 0:
                got += 1


def fetch_espn_day(args):
    espn_code, div_code, lg_fa, day_str = args
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={day_str}"
    out = []
    try:
        data = json.loads(get_text(url))
        for ev in data.get("events") or []:
            comp = (ev.get("competitions") or [{}])[0]
            if not ((comp.get("status") or {}).get("type") or {}).get("completed"):
                continue
            eid = str(ev.get("id") or "")
            if not eid:
                continue
            comps = comp.get("competitors") or []
            hm = next((c for c in comps if c.get("homeAway") == "home"), {})
            aw = next((c for c in comps if c.get("homeAway") == "away"), {})
            h_id = str((hm.get("team") or {}).get("id") or "")
            a_id = str((aw.get("team") or {}).get("id") or "")
            h_name = (hm.get("team") or {}).get("shortDisplayName") or (hm.get("team") or {}).get("displayName") or ""
            a_name = (aw.get("team") or {}).get("shortDisplayName") or (aw.get("team") or {}).get("displayName") or ""
            score = f"{hm.get('score', '-')}-{aw.get('score', '-')}"
            out.append((eid, espn_code, div_code, lg_fa, ev.get("date") or "", h_id, a_id, h_name, a_name, score))
    except Exception:
        pass
    return out


def parse_espn_summary(summary, meta):
    eid, espn_code, div_code, lg_fa, date_raw, h_id, a_id, h_name, a_name, score = meta
    officials = (summary.get("gameInfo") or {}).get("officials") or []
    if not officials:
        return None
    main_off = next((o for o in officials if "referee" in ((o.get("position") or {}).get("name") or "").lower()), officials[0])
    ref = (main_off.get("fullName") or main_off.get("displayName") or "").strip()
    if not ref:
        return None
    try:
        dt = datetime.datetime.fromisoformat(date_raw.replace("Z", "+00:00"))
    except Exception:
        return None

    hy = ay = hr = ar = hf = af = None
    for tm in (summary.get("boxscore") or {}).get("teams") or []:
        tid = str((tm.get("team") or {}).get("id") or "")
        ha = (tm.get("homeAway") or "").lower()
        is_home = (ha == "home") or (tid and tid == h_id)
        is_away = (ha == "away") or (tid and tid == a_id)
        st_map = {s.get("name"): safe_int(s.get("displayValue")) for s in (tm.get("statistics") or []) if s.get("name")}
        yc = st_map.get("yellowCards")
        rc = st_map.get("redCards")
        fl = st_map.get("foulsCommitted")
        if is_home:
            if yc is not None: hy = yc
            if rc is not None: hr = rc
            if fl is not None: hf = fl
        elif is_away:
            if yc is not None: ay = yc
            if rc is not None: ar = rc
            if fl is not None: af = fl

    if hy is None or ay is None:
        hy_c = ay_c = hr_c = ar_c = 0
        for ke in summary.get("keyEvents") or []:
            tt = ((ke.get("type") or {}).get("text") or "").lower()
            tid = str((ke.get("team") or {}).get("id") or "")
            if "yellow" in tt and "red" not in tt:
                if tid == h_id: hy_c += 1
                elif tid == a_id: ay_c += 1
            elif "red" in tt:
                if tid == h_id: hr_c += 1
                elif tid == a_id: ar_c += 1
        hy = hy if hy is not None else hy_c
        ay = ay if ay is not None else ay_c
        hr = hr if hr is not None else hr_c
        ar = ar if ar is not None else ar_c

    d_iso = dt.strftime("%Y-%m-%d")
    fouls = (hf + af) if (hf is not None and af is not None) else None
    return ref, f"{d_iso}|{h_name}|{a_name}", {
        "ts": dt.timestamp(), "date": d_iso, "leagueCode": div_code, "leagueName": lg_fa,
        "home": h_name, "away": a_name, "score": score,
        "homeYc": hy, "awayYc": ay, "totalYc": hy + ay, "reds": (hr or 0) + (ar or 0), "fouls": fouls
    }


def fetch_espn_summary(meta):
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{meta[1]}/summary?event={meta[0]}"
    try:
        return parse_espn_summary(json.loads(get_text(url)), meta)
    except Exception:
        return None


def build_dataset():
    today_dt = datetime.datetime.utcnow()
    ref_map = {}
    collect_fd(ref_map, today_dt)

    tasks = []
    for espn_code, div_code, lg_fa in ESPN_LEAGUES:
        for d in range(ESPN_DAYS_BACK):
            day_str = (today_dt.date() - datetime.timedelta(days=d)).strftime("%Y%m%d")
            tasks.append((espn_code, div_code, lg_fa, day_str))

    ev_map = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        for lst in ex.map(fetch_espn_day, tasks):
            for meta in lst:
                ev_map[meta[0]] = meta

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        for res in ex.map(fetch_espn_summary, list(ev_map.values())):
            if not res:
                continue
            ref, mk, rec = res
            ref_map.setdefault(ref, {}).setdefault(mk, rec)

    all_lg_names = {c: n for c, n in FD_LEAGUES}
    for _, c, n in ESPN_LEAGUES:
        all_lg_names[c] = n

    referees = []
    lg_counts = {}
    for ref, mmap in ref_map.items():
        arr = sorted(mmap.values(), key=lambda x: x["ts"], reverse=True)[:WINDOW]
        if not arr:
            continue
        n = len(arr)
        tot = sum(m["totalYc"] for m in arr)
        hy = sum(m["homeYc"] for m in arr)
        ay = sum(m["awayYc"] for m in arr)
        rds = sum(m["reds"] for m in arr)
        o35 = sum(1 for m in arr if m["totalYc"] >= 4)
        o45 = sum(1 for m in arr if m["totalYc"] >= 5)
        fvals = [m["fouls"] for m in arr if m["fouls"] is not None]
        avg_f = round(sum(fvals) / len(fvals), 1) if fvals else None
        fpc = round(sum(fvals) / tot, 2) if (fvals and tot > 0) else None
        lgs = []
        for m in arr:
            if m["leagueCode"] not in lgs:
                lgs.append(m["leagueCode"])
        p_code = arr[0]["leagueCode"]
        p_name = all_lg_names.get(p_code, arr[0]["leagueName"])
        lg_counts[p_code] = lg_counts.get(p_code, 0) + 1
        referees.append({
            "id": ref.lower().replace(" ", "-"),
            "referee": ref,
            "primaryLeagueCode": p_code,
            "primaryLeagueName": p_name,
            "leaguesList": lgs,
            "matchesCount": n,
            "totalYc10": tot,
            "avgYc": round(tot / n, 2),
            "homeYc10": hy,
            "awayYc10": ay,
            "redCards10": rds,
            "over35Count": o35,
            "over45Count": o45,
            "avgFouls": avg_f,
            "foulsPerCard": fpc,
            "latestDate": arr[0]["date"],
            "oldestDate": arr[-1]["date"],
            "last10": [{
                "date": m["date"], "leagueCode": m["leagueCode"], "home": m["home"], "away": m["away"],
                "score": m["score"], "homeYc": m["homeYc"], "awayYc": m["awayYc"],
                "totalYc": m["totalYc"], "reds": m["reds"]
            } for m in arr]
        })

    referees.sort(key=lambda x: (-x["avgYc"], -x["totalYc10"]))
    leagues_out = [
        {"code": c, "name": all_lg_names[c], "refCount": cnt}
        for c, cnt in sorted(lg_counts.items(), key=lambda kv: -kv[1])
    ]
    return {
        "updatedAt": today_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "football-data.co.uk + ESPN Public API",
        "windowSize": WINDOW,
        "refereeCount": len(referees),
        "leagueCount": len(leagues_out),
        "leagues": leagues_out,
        "referees": referees,
    }


def main():
    os.makedirs("data", exist_ok=True)
    data = build_dataset()
    with open("data/referees_last10.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Saved {data['refereeCount']} referees across {data['leagueCount']} leagues.")


if __name__ == "__main__":
    main()
