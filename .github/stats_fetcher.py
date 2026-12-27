import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Any
import requests

CACHE_PATH = Path("data/nba_team_form.json")
API_URL = "https://api.balldontlie.io/v1/games"


def _headers() -> Dict[str, str]:
    key = os.getenv("BALLDONTLIE_API_KEY", "").strip()
    return {"Authorization": key} if key else {}


def fetch_recent_nba_games(days_back: int = 21) -> List[Dict[str, Any]]:
    headers = _headers()
    if not headers:
        return []

    end_date = datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=days_back)

    games: List[Dict[str, Any]] = []
    cursor = None

    for _ in range(10):  # twardy limit stron, żeby nie zapętlić CI
        params = {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "per_page": 100,
        }
        if cursor is not None:
            params["cursor"] = cursor

        resp = requests.get(API_URL, headers=headers, params=params, timeout=20)
        if resp.status_code != 200:
            break

        payload = resp.json()
        batch = payload.get("data") or []
        games.extend(batch)

        cursor = (payload.get("meta") or {}).get("next_cursor")
        if not cursor:
            break

    return games


def build_team_form(last_n: int = 5) -> Dict[str, Any]:
    games = fetch_recent_nba_games()
    per_team: Dict[str, List[Dict[str, Any]]] = {}

    for g in games:
        home = (g.get("home_team") or {}).get("full_name")
        away = (g.get("visitor_team") or {}).get("full_name")
        h_pts = g.get("home_team_score")
        a_pts = g.get("visitor_team_score")
        date_str = g.get("date") or ""

        if not home or not away or h_pts is None or a_pts is None:
            continue
        if h_pts == 0 and a_pts == 0:
            continue

        per_team.setdefault(home, []).append({
            "date": date_str,
            "is_home": True,
            "pf": float(h_pts),
            "pa": float(a_pts),
            "win": 1 if h_pts > a_pts else 0,
        })
        per_team.setdefault(away, []).append({
            "date": date_str,
            "is_home": False,
            "pf": float(a_pts),
            "pa": float(h_pts),
            "win": 1 if a_pts > h_pts else 0,
        })

    summary: Dict[str, Any] = {}
    for team, logs in per_team.items():
        logs_sorted = sorted(logs, key=lambda x: x["date"], reverse=True)[:last_n]
        if not logs_sorted:
            continue

        n = len(logs_sorted)
        pf_avg = sum(x["pf"] for x in logs_sorted) / n
        pa_avg = sum(x["pa"] for x in logs_sorted) / n
        wins = sum(x["win"] for x in logs_sorted)

        home_logs = [x for x in logs_sorted if x["is_home"]]
        away_logs = [x for x in logs_sorted if not x["is_home"]]

        summary[team] = {
            "games_n": n,
            "wins_last_n": wins,
            "win_rate_last_n": round(wins / n, 4),
            "pts_for_avg": round(pf_avg, 2),
            "pts_against_avg": round(pa_avg, 2),
            "net_rating_proxy": round(pf_avg - pa_avg, 2),
            "total_avg": round(pf_avg + pa_avg, 2),
            "home_pf_avg": round(sum(x["pf"] for x in home_logs) / len(home_logs), 2) if home_logs else None,
            "away_pf_avg": round(sum(x["pf"] for x in away_logs) / len(away_logs), 2) if away_logs else None,
        }

    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    out = {
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "source": "balldontlie_v1",
        "last_n": last_n,
        "teams_count": len(summary),
        "teams": summary,
    }
    CACHE_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = build_team_form(last_n=5)
    print(f"Saved {res['teams_count']} teams to {CACHE_PATH}")
