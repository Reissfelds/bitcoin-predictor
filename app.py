
import streamlit as st
import pandas as pd
import requests

st.set_page_config(
    page_title="Bitcoin Predictor",
    page_icon="₿",
    layout="wide"
)

st.title("₿ Bitcoin Predictor")
st.caption("Live Coinbase market analysis")

@st.cache_data(ttl=15)
def get_data():
    url = "https://api.exchange.coinbase.com/products/BTC-USD/candles"
    response = requests.get(
        url, params={"granularity": 60}, timeout=15
    )
    response.raise_for_status()
    df = pd.DataFrame(
        response.json(),
        columns=["time", "low", "high", "open", "close", "volume"]
    )
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df.sort_values("time").reset_index(drop=True)

@st.fragment(run_every=15)
def dashboard():
    try:
        df = get_data().copy()
    except Exception:
        st.error("Market data unavailable. Retrying shortly.")
        return

    if len(df) < 50:
        st.warning("Insufficient market data.")
        return

    df["EMA9"] = df["close"].ewm(span=9).mean()
    df["EMA21"] = df["close"].ewm(span=21).mean()

    delta = df["close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14).mean()
    df["RSI"] = 100 - 100 / (1 + gain / loss)

    ema12 = df["close"].ewm(span=12).mean()
    ema26 = df["close"].ewm(span=26).mean()
    df["MACD"] = ema12 - ema26
    df["Signal"] = df["MACD"].ewm(span=9).mean()

    latest = df.iloc[-1]
    price = latest["close"]

    momentum = (
        price / df.iloc[-16]["close"] - 1
    ) * 100

    score = 0
    score += 1 if latest["EMA9"] > latest["EMA21"] else -1
    score += 1 if latest["MACD"] > latest["Signal"] else -1
    score += 1 if latest["RSI"] > 50 else -1
    score += 1 if momentum > 0 else -1

    st.metric("Bitcoin Price", f"${price:,.2f}")
    st.metric("15-Minute Price Change", f"{momentum:.2f}%")

    st.subheader("Next 15-Minute Outlook")

    if score >= 2:
        st.success("BULLISH — Upward signal")
    elif score <= -2:
        st.error("BEARISH — Downward signal")
    else:
        st.warning("NEUTRAL — Unclear direction")

    st.metric("Signal Strength", f"{abs(score)}/4")
    st.line_chart(
        df.set_index("time")[["close", "EMA9", "EMA21"]]
    )

    c1, c2 = st.columns(2)
    c1.metric("RSI", f'{latest["RSI"]:.2f}')
    c2.metric("MACD", f'{latest["MACD"]:.2f}')
    c1.metric("EMA 9", f'${latest["EMA9"]:,.2f}')
    c2.metric("EMA 21", f'${latest["EMA21"]:,.2f}')

    st.caption("Automatically refreshes every 15 seconds.")
    st.caption("Experimental signal, not a verified prediction.")

dashboard()
