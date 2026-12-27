import json
from pathlib import Path
import pandas as pd
import streamlit as st

st.set_page_config(page_title="NBA Auto EV", layout="wide")
st.title("NBA Auto EV — Audyt rynków głównych")

data_path = Path("data/latest.json")
if not data_path.exists():
    st.warning("Brak pliku data/latest.json. Uruchom najpierw workflow w GitHub Actions.")
    st.stop()

payload = json.loads(data_path.read_text(encoding="utf-8"))
st.caption(
    f"Ostatnia aktualizacja (UTC): {payload.get('updated_at')} | "
    f"Mecze w ofercie: {payload.get('total_events')} | "
    f"Kandydaci (1.40–2.00): {payload.get('candidates_count')} | "
    f"Pozostałe kredyty API: {payload.get('credits_remaining')}"
)

rows = payload.get("candidates", [])
if not rows:
    st.info("Brak linii w paśmie kursowym 1.40–2.00.")
    st.stop()

df = pd.DataFrame(rows)

col1, col2, col3, col4 = st.columns(4)
with col1:
    verdicts = st.multiselect(
        "Werdykt",
        ["FILAR", "REZERWA", "PAS_EV"],
        default=["FILAR", "REZERWA"],
    )
with col2:
    markets = st.multiselect(
        "Rynek",
        sorted(df["market"].unique()),
        default=sorted(df["market"].unique()),
    )
with col3:
    books = st.multiselect(
        "Bukmacher",
        sorted(df["bookmaker"].unique()),
        default=sorted(df["bookmaker"].unique()),
    )
with col4:
    min_ev = st.slider("Minimalne EV", min_value=-0.20, max_value=0.30, value=0.0, step=0.01)

filtered = df[
    df["verdict"].isin(verdicts)
    & df["market"].isin(markets)
    & df["bookmaker"].isin(books)
    & (df["ev"] >= min_ev)
].copy()

st.subheader(f"Wyniki ({len(filtered)})")
if filtered.empty:
    st.info("Żadna linia nie spełnia aktualnych filtrów.")
else:
    display_cols = [
        "commence_time",
        "match",
        "bookmaker",
        "market",
        "selection",
        "point",
        "odds",
        "p_imp",
        "p_post",
        "ev",
        "verdict",
    ]
    st.dataframe(
        filtered[display_cols].sort_values(["ev", "p_post"], ascending=[False, False]),
        use_container_width=True,
        hide_index=True,
    )
