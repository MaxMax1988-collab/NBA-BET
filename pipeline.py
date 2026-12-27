import csv
import json
import math
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import requests

API_KEY = os.environ["THE_ODDS_API_KEY"]
SPORT = "basketball_nba"
REGIONS = "eu"
MARKETS = "spreads,totals"
ODDS_MIN = 1.40
ODDS_MAX = 2.00

URL = f"https://api.the-odds-api.com/v4/sports/{SPORT}/odds"


def fetch_nba_odds() -> tuple[list[dict], str | None]:
    params = {
        "apiKey": API_KEY,
        "regions": REGIONS,
        "markets": MARKETS,
        "oddsFormat": "decimal",
        "dateFormat": "iso",
    }
    resp = requests.get(URL, params=params, timeout=25)
    resp.raise_for_status()
    remaining = resp.headers.get("x-requests-remaining")
    return resp.json(), remaining


def devig_two_way(odds_a: float, odds_b: float) -> tuple[float, float]:
    """Usuwa marżę z rynku dwudrogowego (proporcjonalnie do P_imp)."""
    p_a = 1.0 / odds_a
    p_b = 1.0 / odds_b
    total = p_a + p_b
    if total <= 0:
        return 0.5, 0.5
    return p_a / total, p_b / total


def build_consensus_priors(events: list[dict]) -> dict[tuple, float]:
    """
    Buduje prior P_prior z de-vigowanych linii (najpierw Pinnacle, inaczej średnia z buków).
    Klucz: (event_id, market_key, selection_name, point)
    """
    grouped: dict[tuple, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    for event in events:
        event_id = event["id"]
        for book in event.get("bookmakers", []):
            book_key = book["key"]
            for market in book.get("markets", []):
                market_key = market["key"]
                outcomes = market.get("outcomes", [])
                if len(outcomes) != 2:
                    continue

                o1, o2 = outcomes[0], outcomes[1]
                p1, p2 = float(o1["price"]), float(o2["price"])
                if p1 <= 1.0 or p2 <= 1.0:
                    continue

                fp1, fp2 = devig_two_way(p1, p2)
                for outcome, fp in ((o1, fp1), (o2, fp2)):
                    key = (event_id, market_key, outcome["name"], outcome.get("point"))
                    grouped[key][book_key].append(fp)

    priors: dict[tuple, float] = {}
    for key, by_book in grouped.items():
        if "pinnacle" in by_book and by_book["pinnacle"]:
            priors[key] = sum(by_book["pinnacle"]) / len(by_book["pinnacle"])
        else:
            all_vals = [v for vals in by_book.values() for v in vals]
            if all_vals:
                priors[key] = sum(all_vals) / len(all_vals)
    return priors


def bayes_update_logit(p_prior: float, shrink_weight: float = 0.0) -> float:
    """
    Lekka aktualizacja bayesowska w przestrzeni logitowej.
    Przy shrink_weight=0.0 zachowuje czysty prior rynkowy (zero zmyślania danych).
    Dodatnie shrink_weight ściąga skrajne prawdopodobieństwa w stronę 0.50 (ostrożność).
    """
    eps = 1e-6
    p = min(max(p_prior, eps), 1.0 - eps)
    logit_p = math.log(p / (1.0 - p))
    logit_post = logit_p * (1.0 - shrink_weight)
    return 1.0 / (1.0 + math.exp(-logit_post))


def classify_verdict(odds: float, p_post: float, ev: float) -> str:
    if not (ODDS_MIN <= odds <= ODDS_MAX):
        return "POZA_PASMEM"
    if ev <= 0:
        return "PAS_EV"
    if p_post >= 0.70:
        return "FILAR"
    return "REZERWA"


def normalize_and_audit(events: list[dict], updated_at: str) -> list[dict]:
    priors = build_consensus_priors(events)
    rows: list[dict] = []

    for event in events:
        event_id = event["id"]
        home = event["home_team"]
        away = event["away_team"]
        commence = event["commence_time"]

        for book in event.get("bookmakers", []):
            book_name = book["key"]
            for market in book.get("markets", []):
                market_key = market["key"]
                for outcome in market.get("outcomes", []):
                    odds = float(outcome["price"])
                    point = outcome.get("point")
                    selection = outcome["name"]

                    p_imp = 1.0 / odds
                    key = (event_id, market_key, selection, point)
                    p_prior = priors.get(key, p_imp)
                    # Lekka korekta ostrożnościowa (możesz później podpiąć sygnał z własnych logów)
                    p_post = bayes_update_logit(p_prior, shrink_weight=0.05)
                    ev = (p_post * odds) - 1.0
                    verdict = classify_verdict(odds, p_post, ev)

                    if not (ODDS_MIN <= odds <= ODDS_MAX):
                        continue

                    rows.append(
                        {
                            "snapshot_utc": updated_at,
                            "event_id": event_id,
                            "commence_time": commence,
                            "match": f"{away} @ {home}",
                            "bookmaker": book_name,
                            "market": market_key,
                            "selection": selection,
                            "point": point,
                            "odds": round(odds, 3),
                            "p_imp": round(p_imp, 4),
                            "p_prior": round(p_prior, 4),
                            "p_post": round(p_post, 4),
                            "ev": round(ev, 4),
                            "verdict": verdict,
                        }
                    )
    return rows


def append_history(rows: list[dict], hist_path: Path) -> None:
    hist_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "snapshot_utc",
        "event_id",
        "commence_time",
        "match",
        "bookmaker",
        "market",
        "selection",
        "point",
        "odds",
        "p_imp",
        "p_prior",
        "p_post",
        "ev",
        "verdict",
    ]
    file_exists = hist_path.exists()
    with hist_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    updated_at = datetime.now(timezone.utc).isoformat()
    events, remaining = fetch_nba_odds()
    rows = normalize_and_audit(events, updated_at)

    payload = {
        "updated_at": updated_at,
        "credits_remaining": remaining,
        "total_events": len(events),
        "candidates_count": len(rows),
        "candidates": rows,
    }

    out_path = Path("data/latest.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    append_history(rows, Path("data/history.csv"))

    print(
        f"Zapisano {len(rows)} kandydatów z {len(events)} meczów. "
        f"Pozostało kredytów API: {remaining}"
    )


if __name__ == "__main__":
    main()
