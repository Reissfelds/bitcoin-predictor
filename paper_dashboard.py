"""Read-only paper research dashboard; no order or execution endpoints."""
import os, time
import requests
import pandas as pd
import streamlit as st

NAMES = {
    "kalshi-entry-exit-shadow":"Kalshi Entry/Exit",
    "v8-indicator-only-shadow":"V8 Indicator Only",
    "v8-trend-fusion-shadow":"V8 Trend Fusion",
    "kalshi-trend-shadow":"Kalshi Trend",
    "v8-whale-shadow":"Whale Detection",
}

@st.fragment(run_every=10)
def render():
    st.header("Paper Trading Test")
    st.caption("Virtual capital only. Observations are not trades. No real-money order submission.")
    base = os.getenv("PAPER_REPORT_URL","").rstrip("/")
    token = os.getenv("PAPER_READ_TOKEN","")
    if not base or not token:
        st.warning("Paper simulator reporting is not configured.")
        return
    try:
        def get(path):
            response = requests.get(base+path,headers={"Authorization":"Bearer "+token},timeout=4)
            response.raise_for_status()
            return response.json()
        report=get("/report")
        connections=get("/connections")["workers"]
        history=get("/history")
        if history["session"] != report["session"]:
            raise ValueError("session changed during read")
        workers=report["workers"]
        if set(workers)!=set(NAMES):
            raise ValueError("unexpected worker set")
        now=time.time()
        active=sum(1 for name in NAMES if 0<=now-connections.get(name,{}).get("received",0)<=60)
        fills=sum(int(a["fills"]) for a in workers.values())
        a,b,c=st.columns(3)
        a.metric("Recent worker connections",f"{active}/5")
        b.metric("Recorded fills",fills)
        c.metric("Starting virtual capital",f"${sum(float(w['starting_cash']) for w in workers.values()):,.2f}")
        st.caption("Session: "+str(report["session"]))
        if report["session"]=="readiness-only":
            st.warning("Readiness-only mode: the competition is not active.")
        rows=[]
        for key,label in NAMES.items():
            w=workers[key]
            link=connections.get(key,{})
            age=now-link.get("received",0)
            rows.append({"Worker":label,"Connection":"Recent" if 0<=age<=60 else "Stale / missing",
                         "Observations":link.get("count",0),"Cash ($)":float(w["cash"]),
                         "Fills":w["fills"],"Open positions":w["open_positions"],
                         "Net P/L ($)":float(w["net_pnl"]) if w["net_pnl"] is not None else None,
                         "Return (%)":float(w["return_pct"]) if w["return_pct"] is not None else None})
        st.dataframe(pd.DataFrame(rows),hide_index=True,use_container_width=True)
        st.caption("Net P/L and returns are unavailable until the ledger has closed-position evidence. Cash is not marked-to-market equity.")
        journal=[{"Worker":NAMES[key],**entry} for key,w in history["workers"].items() for entry in w["journal"]]
        st.subheader("Simulated transaction history")
        if journal:
            df=pd.DataFrame(journal)
            if "timestamp" in df:
                df["timestamp"]=pd.to_datetime(df["timestamp"],unit="s",utc=True,errors="coerce")
                df=df.sort_values("timestamp",ascending=False)
            st.dataframe(df,hide_index=True,use_container_width=True)
            st.download_button("Export displayed paper transactions",df.to_csv(index=False),"paper_transactions.csv",key="paper_export")
        else:
            st.info("No simulated transactions recorded for this session.")
    except (requests.RequestException,ValueError,TypeError,KeyError,AttributeError):
        st.error("Paper simulator report unavailable. No balances or performance have been inferred.")
