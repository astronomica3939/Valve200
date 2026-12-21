import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import requests

HERE = Path(__file__).resolve().parent
APP_FILE = HERE / "app_ids.json"
OUT_FILE = HERE / "steam_players_200.csv"

TARGET_COUNT = 200
COUNTS_URL = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
CHARTS_URL = "https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/"
SEARCH_URL = "https://store.steampowered.com/search/results/"
DETAILS_URL = "https://store.steampowered.com/api/appdetails"


def build_game_list(session: requests.Session) -> list[dict]:
    games = []
    seen = set()

    r = session.get(CHARTS_URL, timeout=15)
    r.raise_for_status()
    for item in r.json().get("response", {}).get("ranks", []):
        aid = item.get("appid")
        if aid and aid not in seen:
            seen.add(aid)
            games.append({"appid": aid, "name": f"App {aid}", "name_checked": False})

    page = 0
    while len(games) < TARGET_COUNT and page < 8:
        sr = session.get(
            SEARCH_URL,
            params={"query": "", "start": page * 50, "count": 50, "filter": "topsellers", "json": 1},
            timeout=15,
        )
        sr.raise_for_status()
        items = sr.json().get("items", [])
        if not items:
            break
        for it in items:
            logo = it.get("logo", "")
            if "/apps/" in logo:
                aid = int(logo.split("/apps/")[1].split("/")[0])
                if aid not in seen:
                    seen.add(aid)
                    games.append({
                        "appid": aid,
                        "name": it.get("name") or f"App {aid}",
                        "name_checked": bool(it.get("name")),
                    })
            if len(games) >= TARGET_COUNT:
                break
        page += 1

    return games


def resolve_missing_names(session: requests.Session, games: list[dict], max_per_run: int = 40) -> bool:
    changed = False
    checked = 0
    for g in games:
        if checked >= max_per_run:
            break
        if g.get("name_checked"):
            continue
        aid = g["appid"]
        try:
            r = session.get(DETAILS_URL, params={"appids": aid, "filters": "basic"}, timeout=10)
            data = r.json().get(str(aid), {})
            if data.get("success") and data.get("data", {}).get("name"):
                g["name"] = data["data"]["name"]
                changed = True
        except requests.RequestException:
            pass
        g["name_checked"] = True
        checked += 1
        changed = True
        time.sleep(1.1)
    return changed


def fetch_player_count(session: requests.Session, appid: int):
    for attempt in range(3):
        try:
            r = session.get(COUNTS_URL, params={"appid": appid}, timeout=10)
            if r.status_code == 429:
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r.json().get("response", {}).get("player_count")
        except requests.RequestException:
            time.sleep(1 + attempt)
    return None


def main():
    session = requests.Session()

    if APP_FILE.exists():
        games = json.loads(APP_FILE.read_text(encoding="utf-8"))
    else:
        games = build_game_list(session)
        APP_FILE.write_text(json.dumps(games, indent=2, ensure_ascii=False), encoding="utf-8")

    # Resolve names in small batches so GitHub Actions never times out on the first run
    if resolve_missing_names(session, games, max_per_run=40):
        APP_FILE.write_text(json.dumps(games, indent=2, ensure_ascii=False), encoding="utf-8")

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    write_header = not OUT_FILE.exists() or OUT_FILE.stat().st_size == 0

    with OUT_FILE.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if write_header:
            writer.writerow(["timestamp_utc", "appid", "game", "players"])
        for g in games:
            players = fetch_player_count(session, g["appid"])
            writer.writerow([ts, g["appid"], g["name"], players])
            time.sleep(0.15)

    print(f"[{ts}] Logged {len(games)} games.")


if __name__ == "__main__":
    main()
