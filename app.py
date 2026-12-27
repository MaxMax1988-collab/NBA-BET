import json
from pathlib import Path
import pandas as pd
import streamlit as st

st.set_page_config(page_title="NBA Auto EV", layout="wide")
st.title("NBA Auto EV — Audyt rynków głównych")

DATA_PATH = Path("data/latest.json")
if not DATA_PATH.exists():
    st.warning("Brak pliku data/latest.json. Uruchom najpierw workflow w GitHub Actions.")
    st.stop()

raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
rows = raw.get("rows") or raw.get("items") or raw.get("candidates") or (raw if isinstance(raw, list) else [])
meta = raw.get("meta", {}) if isinstance(raw, dict) else {}

updated = meta.get("updated_at") or raw.get("updated_at") or "?"
games_cnt = meta.get("games_count") or raw.get("games_count") or "?"
remaining = meta.get("remaining_requests") or raw.get("remaining_requests") or "?"

st.caption(
    f"Aktualizacja (UTC): {updated} | Mecze: {games_cnt} | "
    f"Kandydaci: {len(rows)} | Pozostałe kredyty API: {remaining}"
)

if not rows:
    st.info("Plik data/latest.json istnieje, ale lista kandydatów jest pusta.")
    st.stop()

df = pd.DataFrame(rows)

# Normalizacja typów liczbowych jeśli istnieją
for col in ["odds", "p_imp", "p_post", "ev", "line", "point"]:
    if col in df.columns:
        df[col] = pd.to_numeric(df[col], errors="coerce")

col1, col2, col3, col4 = st.columns(4)

with col1:
    markets = sorted(df["market"].dropna().unique().tolist()) if "market" in df.columns else []
    sel_markets = st.multiselect("Rynek", markets, default=markets)

with col2:
    books = sorted(df["bookmaker"].dropna().unique().tolist()) if "bookmaker" in df.columns else []
    sel_books = st.multiselect("Bukmacher (puste = wszyscy)", books, default=[])

with col3:
    verdicts = sorted(df["verdict"].dropna().unique().tolist()) if "verdict" in df.columns else []
    sel_verdicts = st.multiselect("Werdykt (puste = wszystkie)", verdicts, default=[])

with col4:
    if "ev" in df.columns and df["ev"].notna().any():
        min_ev_val = float(df["ev"].min())
        max_ev_val = float(df["ev"].max())
        default_ev = max(-1.0, min(min_ev_val, 0.0)) if min_ev_val > max_ev_val else -0.5
        min_ev = st.slider(
            "Minimalne EV",
            min_value=round(min_ev_val - 0.05, 3),
            max_value=round(max_ev_val + 0.05, 3),
            value=round(min(max(default_ev, min_ev_val - 0.05), max_ev_val + 0.05), 3),
        )
    else:
        min_ev = None

filtered = df.copy()
if "market" in filtered.columns and sel_markets:
    filtered = filtered[filtered["market"].isin(sel_markets)]
if "bookmaker" in filtered.columns and sel_books:
    filtered = filtered[filtered["bookmaker"].isin(sel_books)]
if "verdict" in filtered.columns and sel_verdicts:
    filtered = filtered[filtered["verdict"].isin(sel_verdicts)]
if min_ev is not None and "ev" in filtered.columns:
    filtered = filtered[filtered["ev"].isna() | (filtered["ev"] >= min_ev)]

if "ev" in filtered.columns:
    filtered = filtered.sort_values("ev", ascending=False)

st.subheader(f"Wyniki ({len(filtered)} / {len(df)})")
if filtered.empty:
    st.info("Filtry odcięły wszystkie wiersze — wyczyść wybrane pola powyżej.")
else:
    st.dataframe(filtered, use_container_width=True, hide_index=True)
