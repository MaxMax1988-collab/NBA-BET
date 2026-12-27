import json
import math
from pathlib import Path
import pandas as pd
import streamlit as st

st.set_page_config(page_title="NBA Single-Book EV", layout="wide")
st.title("NBA — 1 bukmacher + statystyki")

CSV_FILES = sorted(Path(".").glob("*.csv"), reverse=True)
HISTORY_CSV = Path("data/history.csv")
FORM_JSON = Path("data/nba_team_form.json")

sources = [str(p) for p in CSV_FILES]
if HISTORY_CSV.exists() and str(HISTORY_CSV) not in sources:
    sources.append(str(HISTORY_CSV))

if not sources:
    st.warning("Brak pliku CSV z kursami w repozytorium.")
    st.stop()

src_path = Path(st.selectbox("Źródło kursów", sources, index=0))
df = pd.read_csv(src_path)

# Jeśli w CSV jest wiele snapshotów, weź najnowszy
if "snapshot_utc" in df.columns:
    latest_snap = df["snapshot_utc"].dropna().max()
    df = df[df["snapshot_utc"] == latest_snap].copy()

books = sorted(df["bookmaker"].dropna().unique().tolist()) if "bookmaker" in df.columns else []
default_book_idx = books.index("pinnacle") if "pinnacle" in books else 0
book = st.selectbox("Bukmacher referencyjny", books, index=default_book_idx) if books else None

if book:
    df = df[df["bookmaker"] == book].copy()

# Wczytanie statystyk z ostatnich meczów (jeśli istnieją)
form_teams = {}
if FORM_JSON.exists():
    try:
        form_raw = json.loads(FORM_JSON.read_text(encoding="utf-8"))
        form_teams = form_raw.get("teams", {}) if isinstance(form_raw, dict) else {}
    except Exception:
        form_teams = {}

def parse_match_teams(match_str: str):
    if not isinstance(match_str, str) or " @ " not in match_str:
        return None, None
    away, home = match_str.split(" @ ", 1)
    return away.strip(), home.strip()

def bayes_update(p_prior: float, delta: float, weight: float = 0.25) -> float:
    p_prior = min(max(p_prior, 1e-4), 1 - 1e-4)
    logit = math.log(p_prior / (1 - p_prior)) + weight * delta
    return 1.0 / (1.0 + math.exp(-logit))

rows = []
for _, r in df.iterrows():
    match_str = str(r.get("match", ""))
    away, home = parse_match_teams(match_str)
    market = str(r.get("market", ""))
    selection = str(r.get("selection", ""))
    point = pd.to_numeric(r.get("point"), errors="coerce")
    odds = pd.to_numeric(r.get("odds"), errors="coerce")

    if pd.isna(odds) or odds <= 1.0:
        continue

    p_imp = 1.0 / float(odds)
    p_prior = pd.to_numeric(r.get("p_prior"), errors="coerce")
    if pd.isna(p_prior):
        p_prior = p_imp

    stat_note = "brak statystyk"
    delta = 0.0

    if away in form_teams and home in form_teams:
        f_away = form_teams[away]
        f_home = form_teams[home]
        stat_note = f"L{f_away.get('games_n','?')}/{f_home.get('games_n','?')}"

        if market == "totals" and pd.notna(point):
            exp_total = 0.5 * (
                float(f_away.get("total_avg", point)) + float(f_home.get("total_avg", point))
            )
            diff = (exp_total - float(point)) / 10.0
            delta = diff if selection.lower().startswith("over") else -diff
        elif market == "spreads" and pd.notna(point):
            home_net = float(f_home.get("net_rating_proxy", 0.0))
            away_net = float(f_away.get("net_rating_proxy", 0.0))
            # Linia w CSV jest zwykle od strony gospodarza lub wybranej ekipy
            expected_margin = home_net - away_net
            line_val = float(point) if selection == home else -float(point)
            delta = (expected_margin + line_val) / 10.0

    p_post = bayes_update(float(p_prior), delta)
    ev = (p_post * float(odds)) - 1.0

    rows.append({
        "start": r.get("commence_time", ""),
        "mecz": match_str,
        "rynek": market,
        "wybor": selection,
        "linia": point,
        "kurs": round(float(odds), 2),
        "p_imp": round(p_imp, 3),
        "p_post": round(p_post, 3),
        "ev": round(ev, 4),
        "statystyki": stat_note,
    })

out_df = pd.DataFrame(rows)
if out_df.empty:
    st.info("Brak wierszy dla wybranego bukmachera.")
    st.stop()

c1, c2, c3 = st.columns(3)
with c1:
    strict = st.checkbox("Twardy filtr (1.40–2.00, P_post ≥ 0.70, EV > 0)", value=False)
with c2:
    one_per_match = st.checkbox("Tylko 1 najlepszy typ na mecz", value=True)
with c3:
    min_odds = st.number_input("Min. kurs", value=1.40, step=0.05)

view = out_df.copy()
if strict:
    view = view[
        (view["kurs"] >= 1.40)
        & (view["kurs"] <= 2.00)
        & (view["p_post"] >= 0.70)
        & (view["ev"] > 0)
    ]
else:
    view = view[view["kurs"] >= min_odds]

view = view.sort_values("ev", ascending=False)
if one_per_match and not view.empty:
    view = view.drop_duplicates(subset=["mecz"], keep="first")

if not form_teams:
    st.caption("Uwaga: brak pliku data/nba_team_form.json — p_post liczone tylko z kursu/prioru (bez danych z ostatnich meczów).")

st.subheader(f"Propozycje ({len(view)})")
st.dataframe(view.reset_index(drop=True), use_container_width=True)
