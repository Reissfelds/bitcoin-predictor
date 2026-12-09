import asyncio, base64, json, os, time
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from websockets.asyncio.client import connect

URL="wss://external-api-ws.kalshi.com/trade-api/ws/v2"
PATH="/trade-api/ws/v2"

async def run():
    try:
        key_id=os.environ["KALSHI_API_KEY_ID"].strip()
        key=load_pem_private_key(os.environ["KALSHI_PRIVATE_KEY"].replace("\\n","\n").encode(),password=None)
        if not key_id or not isinstance(key,Ed25519PrivateKey):
            raise ValueError("invalid key configuration")
    except Exception:
        print("CONFIG_ERROR: missing or invalid Ed25519 credentials",flush=True)
        return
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
                        count+=1
                        if count==1 or time.monotonic()-start>=10:
                            print(json.dumps({"event":"INDEX_FRAME_RECEIVED","channel":typ,"frames":count,"elapsed_seconds":round(time.monotonic()-start,3),"payload_fields":list(msg.get("msg",{}).keys()) if isinstance(msg.get("msg"),dict) else []}),flush=True)
                            count=0
                            start=time.monotonic()
        except Exception as e:
            status=getattr(getattr(e,"response",None),"status_code",None)
            print("CONNECTION_ERROR",type(e).__name__,status,flush=True)
        await asyncio.sleep(15)

if __name__=="__main__":
    asyncio.run(run())
