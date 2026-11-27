"""ASGI boundary: bounded body reads (including chunked requests) and response hardening."""
import json
import time
from collections import OrderedDict
from threading import Lock
from starlette.datastructures import Headers, MutableHeaders

class Limits:
    def __init__(self, maximum):
        self.maximum,self.buckets,self.lock=maximum,OrderedDict(),Lock()
    def accept(self,key):
        now=time.monotonic()
        with self.lock:
            count,start=self.buckets.pop(key,(0,now))
            if now-start>=60: count,start=0,now
            self.buckets[key]=(count+1,start)
            if len(self.buckets)>10000: self.buckets.popitem(last=False)
            return count<self.maximum

class Boundary:
    def __init__(self,app,origin,mock):
        self.app,self.origin,self.mock=app,origin,mock
        self.rate=Limits(480)
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http": return await self.app(scope,receive,send)
        h=Headers(scope=scope)
        async def secured(msg):
            if msg["type"]=="http.response.start":
                headers=MutableHeaders(scope=msg)
                for k,v in {"X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY",
                            "Cache-Control":"no-store","Referrer-Policy":"no-referrer",
                            "Permissions-Policy":"camera=(), microphone=(), geolocation=()",
                            "Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'"} .items():
                    headers[k]=v
                if not self.mock: headers["Strict-Transport-Security"]="max-age=31536000"
            await send(msg)
        async def fail(status,msg):
            await secured({"type":"http.response.start","status":status,"headers":[(b"content-type",b"application/json")]})
            await send({"type":"http.response.body","body":json.dumps({"detail":msg}).encode()})
        if scope["path"] in ("/ready","/health"): return await self.app(scope,receive,secured)
        if not self.rate.accept(scope.get("client",("unknown",))[0]): return await fail(429,"Request limit exceeded")
        if scope["method"]=="POST":
            if h.get("origin") not in (None,self.origin): return await fail(403,"Unapproved request origin")
            if h.get("content-type","").split(";")[0].strip()!="application/json":
                return await fail(415,"Expected application/json")
            if h.get("content-encoding","identity")!="identity": return await fail(415,"Unsupported content encoding")
            body=bytearray()
            while True:
                chunk=await receive()
                if chunk["type"]=="http.disconnect": return
                body.extend(chunk.get("body",b""))
                if len(body)>98304: return await fail(413,"Request exceeds 96 KiB")
                if not chunk.get("more_body"): break
            original=receive
            sent=False
            async def replay():
                nonlocal sent
                if sent: return await original()
                sent=True
                return {"type":"http.request","body":bytes(body),"more_body":False}
            receive=replay
        await self.app(scope,receive,secured)
