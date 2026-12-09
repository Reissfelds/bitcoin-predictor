import asyncio, base64, json, os, time
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_ssh_private_key, load_der_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from websockets.asyncio.client import connect

URL="wss://external-api-ws.kalshi.com/trade-api/ws/v2"
PATH="/trade-api/ws/v2"

async def run():
    key_id=os.getenv("KALSHI_API_KEY_ID","").strip()
    raw=os.getenv("KALSHI_PRIVATE_KEY","").strip()
    if not key_id or not raw:
        print("CONFIG_ERROR",json.dumps({"key_id_present":bool(key_id),"private_key_present":bool(raw)}),flush=True)
        return
    raw=raw.replace("\\n","\n").replace("\r\n","\n")
    # Recover PKCS#8 PEM pasted as a single line, without exposing its contents.
    import re
    import textwrap
    match=re.fullmatch(r"-----BEGIN PRIVATE KEY-----\s*(.*?)\s*-----END PRIVATE KEY-----",raw,re.DOTALL)
    if match:
        body="".join(match.group(1).split())
        raw="-----BEGIN PRIVATE KEY-----\n"+"\n".join(textwrap.wrap(body,64))+"\n-----END PRIVATE KEY-----\n"
    key=None
    for loader in (load_pem_private_key,load_ssh_private_key,load_der_private_key):
        try:
            material=base64.b64decode("".join(raw.split()),validate=True) if loader is load_der_private_key else raw.encode()
            key=loader(material,password=None)
            break
        except Exception:
            pass
    if key is None:
        print("CONFIG_ERROR: private key encoding not recognized; PEM, OpenSSH and base64 DER tested",flush=True)
        return
    if not isinstance(key,Ed25519PrivateKey):
        print("CONFIG_ERROR: parsed key is not Ed25519",flush=True)
        return
    print("CONFIG_OK: credentials present and Ed25519 key parsed",flush=True)
    while True:
        try:
            ts=str(time.time_ns()//1000000)
            sig=base64.b64encode(key.sign((ts+"GET"+PATH).encode())).decode()
            headers={"KALSHI-ACCESS-KEY":key_id,"KALSHI-ACCESS-TIMESTAMP":ts,"KALSHI-ACCESS-SIGNATURE":sig}
            async with connect(URL,additional_headers=headers,open_timeout=15) as ws:
                print("AUTHENTICATED_WEBSOCKET",flush=True)
                await ws.send(json.dumps({"id":1,"cmd":"subscribe","params":{"channels":["cfbenchmarks_value_5hz"],"index_ids":["BRTI"]}}))
                count=0
                start=time.monotonic()
                while True:
                    msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=30))
                    typ=msg.get("type")
                    if typ=="error":
                        detail=msg.get("msg",{})
                        print("SUBSCRIPTION_ERROR",detail.get("code") if isinstance(detail,dict) else None,flush=True)
                        break
                    if typ=="subscribed":
                        print("SUBSCRIPTION_ACK",flush=True)
                    if typ=="cfbenchmarks_value_5hz":
                        from decimal import Decimal, InvalidOperation
                        payload=msg.get("msg",{})
                        try:
                            if payload.get("index_id")!="BRTI":
                                continue
                            price=Decimal(str(payload["value_usd"]))
                            source_ms=int(payload["source_ts_ms"])
                            received_ms=time.time_ns()//1000000
                            if not price.is_finite() or price<=0 or not -1000<=received_ms-source_ms<=5000:
                                continue
                        except (KeyError,TypeError,ValueError,InvalidOperation,AttributeError):
                            continue
                        print(json.dumps({"event":"BRTI_PRICE","index":"BRTI","price_usd":str(price),"source_ts_ms":source_ms,"received_ts_ms":received_ms,"lag_ms":received_ms-source_ms}),flush=True)
        except Exception as e:
            status=getattr(getattr(e,"response",None),"status_code",None)
            print("CONNECTION_ERROR",type(e).__name__,status,flush=True)
        await asyncio.sleep(15)

if __name__=="__main__":
    asyncio.run(run())
