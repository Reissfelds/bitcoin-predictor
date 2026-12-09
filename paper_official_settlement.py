"""Read-only official outcome reconciliation for paper research accounts."""
import json, re, time, sqlite3
from urllib.request import urlopen
from paper_replay_coordinator import Replay

BASE="https://external-api.kalshi.com/trade-api/v2/markets/"

def official_result(ticker):
    if not re.fullmatch(r"KXBTC15M-[A-Z0-9-]+",ticker):
        raise ValueError("unsupported market")
    with urlopen(BASE+ticker,timeout=5) as response:
        market=json.loads(response.read(262144))["market"]
    if market["ticker"]!=ticker:
        raise ValueError("market mismatch")
    if market.get("status") not in ("finalized","settled"):
        return None
    result=market.get("result")
    if result not in ("yes","no"):
        return None
    return result

def reconcile(replay, lookup=official_result, clock=time.time):
    pending={}
    for worker,account in replay.snapshot().items():
        for pos in account["positions"]:
            ticker=pos["ticker"]
            closes=[j["closes"] for j in account["journal"] if j.get("ticker")==ticker and "closes" in j]
            if closes and clock()>=max(closes):
                pending.setdefault(ticker,set()).add(worker)
    count=0
    for ticker,workers in sorted(pending.items()):
        try:
            outcome=lookup(ticker)
            if outcome not in ("yes","no"):
                continue
            for worker in sorted(workers):
                if replay.append("official-settlement:"+worker+":"+ticker,dict(worker=worker,type="settlement",ticker=ticker,result=outcome,timestamp=clock())):
                    count+=1
                    print(json.dumps(dict(event="PAPER_OFFICIAL_SETTLEMENT",worker=worker,ticker=ticker,result=outcome)),flush=True)
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
            print(json.dumps(dict(event="PAPER_SETTLEMENT_RETRY",ticker=ticker,kind=type(exc).__name__)),flush=True)
    return count

def monitor(path,session,start):
    while True:
        replay=None
        try:
            replay=Replay(path,session,start)
            count=reconcile(replay)
            print(json.dumps(dict(event="PAPER_SETTLEMENT_POLL",settled=count,mode="paper_only")),flush=True)
        except (OSError,ValueError,sqlite3.Error) as exc:
            print(json.dumps(dict(event="PAPER_SETTLEMENT_RETRY",kind=type(exc).__name__)),flush=True)
        finally:
            if replay is not None:
                replay.close()
        time.sleep(30)
