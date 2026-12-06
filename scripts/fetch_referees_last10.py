import csv
import datetime
import io
import json
import os
import sys
import urllib.request

LEAGUES = [
    ("E0", "لیگ برتر انگلیس", "England"),
    ("E1", "چمپیونشیپ انگلیس", "England"),
    ("E2", "لیگ ۱ انگلیس", "England"),
    ("E3", "لیگ ۲ انگلیس", "England"),
    ("EC", "نشنال لیگ انگلیس", "England"),
    ("SC0", "لیگ برتر اسکاتلند", "Scotland"),
    ("SC1", "چمپیونشیپ اسکاتلند", "Scotland"),
    ("SC2", "لیگ ۱ اسکاتلند", "Scotland"),
    ("SC3", "لیگ ۲ اسکاتلند", "Scotland"),
    ("D1", "بوندس‌لیگا آلمان", "Germany"),
    ("D2", "بوندس‌لیگا ۲ آلمان", "Germany"),
    ("I1", "سری آ ایتالیا", "Italy"),
    ("I2", "سری بی ایتالیا", "Italy"),
    ("SP1", "لالیگا اسپانیا", "Spain"),
    ("SP2", "سگوندا اسپانیا", "Spain"),
    ("F1", "لیگ ۱ فرانسه", "France"),
    ("F2", "لیگ ۲ فرانسه", "France"),
    ("N1", "اردیویژه هلند", "Netherlands"),
    ("B1", "ژوپیلر لیگ بلژیک", "Belgium"),
    ("P1", "لیگ برتر پرتغال", "Portugal"),
    ("T1", "سوپرلیگ ترکیه", "Turkey"),
    ("G1", "سوپرلیگ یونان", "Greece"),
]

SEASONS_TO_FETCH = ["2627", "2526", "2425"]
WINDOW_SIZE = 10


def fetch_csv_text(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "text/csv,text/plain,*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8-sig", errors="replace")


def parse_exact_datetime(date_str: str, time_str: str = ""):
    d = (date_str or "").strip()
    t = (time_str or "").strip()
    if not d:
        return None
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%y %H:%M", "%Y-%m-%d %H:%M"):
        if t:
            try:
                return datetime.datetime.strptime(f"{d} {t}", fmt)
            except ValueError:
                pass
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(d, fmt)
        except ValueError:
            pass
    return None


def safe_int(val):
    try:
        if val is None or str(val).strip() == "":
            return None
        return int(float(str(val).strip()))
    except ValueError:
        return None


def collect_referee_rows(raw_csv: str, div_code: str, league_fa: str, season: str, today_dt: datetime.datetime, ref_map: dict) -> int:
    reader = csv.DictReader(io.StringIO(raw_csv))
    if not reader.fieldnames or "Referee" not in reader.fieldnames:
        return 0

    added = 0
    for row in reader:
        ref = (row.get("Referee") or "").strip()
        home = (row.get("HomeTeam") or "").strip()
        away = (row.get("AwayTeam") or "").strip()
        if not ref or not home or not away:
            continue

        dt = parse_exact_datetime(row.get("Date", ""), row.get("Time", ""))
        if dt is None or dt > today_dt + datetime.timedelta(days=1):
            continue

        fthg = safe_int(row.get("FTHG"))
        ftag = safe_int(row.get("FTAG"))
        hy = safe_int(row.get("HY"))
        ay = safe_int(row.get("AY"))
        if fthg is None or ftag is None or hy is None or ay is None:
            continue

        hr = safe_int(row.get("HR")) or 0
        ar = safe_int(row.get("AR")) or 0
        hf = safe_int(row.get("HF"))
        af = safe_int(row.get("AF"))
        fouls = (hf + af) if (hf is not None and af is not None) else None

        date_iso = dt.strftime("%Y-%m-%d")
        match_key = f"{date_iso}|{home}|{away}"

        ref_entry = ref_map.setdefault(ref, {})
        if match_key in ref_entry:
            continue

        ref_entry[match_key] = {
            "ts": dt.timestamp(),
            "date": date_iso,
            "leagueCode": div_code,
            "leagueName": league_fa,
            "season": season,
            "home": home,
            "away": away,
            "score": f"{fthg}-{ftag}",
            "homeYc": hy,
            "awayYc": ay,
            "totalYc": hy + ay,
            "reds": hr + ar,
            "fouls": fouls,
        }
        added += 1

    return added


def build_referee_records(ref_map: dict):
    records = []
    league_counts = {}

    for ref_name, match_dict in ref_map.items():
        mlist = list(match_dict.values())
        mlist.sort(key=lambda x: x["ts"], reverse=True)
        last10 = mlist[:WINDOW_SIZE]
        n = len(last10)
        if n == 0:
            continue

        total_yc = sum(m["totalYc"] for m in last10)
        home_yc = sum(m["homeYc"] for m in last10)
        away_yc = sum(m["awayYc"] for m in last10)
        reds = sum(m["reds"] for m in last10)
        over35 = sum(1 for m in last10 if m["totalYc"] >= 4)
        over45 = sum(1 for m in last10 if m["totalYc"] >= 5)

        fouls_vals = [m["fouls"] for m in last10 if m["fouls"] is not None]
        avg_fouls = round(sum(fouls_vals) / len(fouls_vals), 2) if fouls_vals else None
        fouls_per_card = round(sum(fouls_vals) / total_yc, 2) if (fouls_vals and total_yc > 0) else None

        l_freq = {}
        l_names = {}
        for m in last10:
            lc = m["leagueCode"]
            l_freq[lc] = l_freq.get(lc, 0) + 1
            l_names[lc] = m["leagueName"]
        primary_code = max(l_freq, key=l_freq.get)
        primary_name = l_names[primary_code]
        league_counts[primary_code] = {
            "code": primary_code,
            "name": primary_name,
            "refCount": league_counts.get(primary_code, {}).get("refCount", 0) + 1,
        }

        clean_last10 = [
            {
                "date": m["date"],
                "leagueCode": m["leagueCode"],
                "leagueName": m["leagueName"],
                "home": m["home"],
                "away": m["away"],
                "score": m["score"],
                "homeYc": m["homeYc"],
                "awayYc": m["awayYc"],
                "totalYc": m["totalYc"],
                "reds": m["reds"],
            }
            for m in last10
        ]

        records.append({
            "id": ref_name.lower().replace(" ", "-").replace(".", ""),
            "referee": ref_name,
            "primaryLeagueCode": primary_code,
            "primaryLeagueName": primary_name,
            "leaguesList": sorted(list(l_freq.keys())),
            "matchesCount": n,
            "totalYc10": total_yc,
            "avgYc": round(total_yc / n, 2),
            "homeYc10": home_yc,
            "awayYc10": away_yc,
            "redCards10": reds,
            "over35Count": over35,
            "over45Count": over45,
            "avgFouls": avg_fouls,
            "foulsPerCard": fouls_per_card,
            "latestDate": clean_last10[0]["date"],
            "oldestDate": clean_last10[-1]["date"],
            "last10": clean_last10,
        })

    records.sort(key=lambda r: (r["avgYc"], r["totalYc10"], r["latestDate"]), reverse=True)
    leagues_meta = sorted(league_counts.values(), key=lambda x: x["refCount"], reverse=True)
    return records, leagues_meta


def main() -> None:
    now_utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    ref_map = {}

    for div_code, league_fa, _ in LEAGUES:
        seasons_loaded = 0
        for season in SEASONS_TO_FETCH:
            url = f"https://www.football-data.co.uk/mmz4281/{season}/{div_code}.csv"
            try:
                raw_csv = fetch_csv_text(url)
                cnt = collect_referee_rows(raw_csv, div_code, league_fa, season, now_utc, ref_map)
                if cnt > 0:
                    print(f"[OK] {div_code} ({season}): {cnt} referee matches")
                    seasons_loaded += 1
                    if seasons_loaded >= 2:
                        break
            except Exception as exc:
                print(f"[INFO] {div_code} ({season}) skipped: {exc}")

    records, leagues_meta = build_referee_records(ref_map)
    if not records:
        print("[ERROR] No referee data fetched!")
        sys.exit(1)

    output = {
        "updatedAt": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "football-data.co.uk",
        "windowSize": WINDOW_SIZE,
        "refereeCount": len(records),
        "leagueCount": len(leagues_meta),
        "leagues": leagues_meta,
        "referees": records,
    }

    os.makedirs("data", exist_ok=True)
    with open("data/referees_last10.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"[SUCCESS] Saved {len(records)} referees across {len(leagues_meta)} leagues to data/referees_last10.json")


if __name__ == "__main__":
    main()
