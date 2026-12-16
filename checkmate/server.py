#!/usr/bin/env python3
"""Checkmate friends-ready server. Stdlib only.
Same trained Checkmate: brains/public = skills/knowledge for everyone,
brains/owner-private = Jerry only, memory/users/<screen> = per-user.
Key: CHECKMATE_AI_KEY env OR owner settings page (data/settings.json 0600,
never returned by any endpoint). No key = honest brain-only answer + queue.
"""
import hashlib, hmac, http.server, json, os, secrets, socketserver, threading, time, urllib.request, urllib.error
ROOT=os.path.dirname(os.path.abspath(__file__)); PORT=int(os.environ.get("PORT","8090"))
DATA=os.path.join(ROOT,"data"); os.makedirs(DATA,exist_ok=True)
STORE=os.path.join(DATA,"store.json"); SETTINGS=os.path.join(DATA,"settings.json")
LOCK=threading.Lock()
def load(p,d):
    try:
        with open(p) as f: return json.load(f)
    except Exception: return d
def save(p,v):
    tmp=p+".tmp"
    with open(tmp,"w") as f: json.dump(v,f,indent=1)
    os.replace(tmp,p)
    try: os.chmod(p,0o600)
    except Exception: pass
def store(): return load(STORE,{"codes":{},"users":{},"sessions":{},"queue":[]})
def h(s): return hashlib.sha256(("checkmate:"+s).encode()).hexdigest()
def ai_key():
    k=os.environ.get("CHECKMATE_AI_KEY","")
    if k: return k
    return load(SETTINGS,{}).get("ai_key","")
def brains(owner):
    # Brains may arrive via env (public repo holds code only, never brains/secrets)
    import base64, gzip
    b64=os.environ.get("CHECKMATE_BRAINS_B64","")
    if b64:
        try:
            txt=gzip.decompress(base64.b64decode(b64)).decode("utf-8","ignore")
            if not owner: txt=txt.split("## OWNER-PRIVATE")[0]
            return txt
        except Exception: pass
    out=[]
    dirs=[os.path.join(ROOT,"brains","public")]
    if owner: dirs.append(os.path.join(ROOT,"brains","owner-private"))
    for d in dirs:
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                if fn.endswith(".md"):
                    with open(os.path.join(d,fn),encoding="utf-8",errors="ignore") as f:
                        out.append("## "+fn+"\n"+f.read()[:10000])
    return "\n\n".join(out)
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=ROOT,**kw)
    def log_message(self,*a): pass
    def send_json(self,obj,code=200):
        b=json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n=int(self.headers.get("Content-Length","0") or 0)
        try: return json.loads(self.rfile.read(n) or b"{}")
        except Exception: return {}
    def session(self):
        tok=self.headers.get("X-Session","")
        s=store(); sess=s["sessions"].get(h(tok)) if tok else None
        if not sess: return None,None,s
        user=s["users"].get(sess["screen"])
        if not user or user.get("blocked") or user.get("cancelled"): return None,None,s
        return sess,user,s
    def do_GET(self):
        if self.path=="/health": return self.send_json({"ok":True,"service":"checkmate","engine_connected":bool(ai_key()),"wake_greeting":user.get("wake_greeting","")})
        if self.path in ("/","/settings","/admin"): self.path="/index.html"
        # never serve private/data/memory over HTTP
        if self.path.startswith(("/data","/memory","/brains/owner-private")):
            return self.send_json({"ok":False,"error":"private"},403)
        return super().do_GET()
    def do_POST(self):
        p=self.path; req=self.body()
        with LOCK:
            s=store()
            if p=="/api/redeem":
                code=str(req.get("code","")).strip().upper(); screen=str(req.get("screen","")).strip()
                name=str(req.get("name","")).strip()
                c=s["codes"].get(h(code))
                if not c or c.get("used") or c.get("revoked"): return self.send_json({"ok":False,"error":"bad_code","message":"That code does not work. Ask Jerry for a fresh one."},403)
                if c.get("screen") and screen.lower()!=c["screen"].lower(): return self.send_json({"ok":False,"error":"wrong_screen","message":"That code is tied to screen name "+c["screen"]+". Use that exact screen name."},403)
                if not screen: return self.send_json({"ok":False,"error":"need_screen"},400)
                c["used"]=True; c["used_by"]=screen; c["used_at"]=int(time.time())
                s["users"][screen]={"name":name or c.get("name",""),"screen":screen,"role":c.get("role","friend"),
                    "entitlement":c.get("entitlement","friend tester"),"description":c.get("description",""),
                    "blocked":False,"cancelled":False,"teacher":bool(c.get("teacher")),"greeting":c.get("greeting",""),"created":int(time.time())}
                tok=secrets.token_urlsafe(32)
                # one live session: kill old sessions for this user
                s["sessions"]={k:v for k,v in s["sessions"].items() if v["screen"]!=screen}
                s["sessions"][h(tok)]={"screen":screen,"at":int(time.time())}
                save(STORE,s)
                os.makedirs(os.path.join(ROOT,"memory","users",screen),exist_ok=True)
                return self.send_json({"ok":True,"token":tok,"screen":screen,"role":s["users"][screen]["role"],"entitlement":s["users"][screen]["entitlement"],"greeting":s["users"][screen].get("greeting","")})
            if p=="/api/login":
                screen=str(req.get("screen","")).strip(); code=str(req.get("code","")).strip().upper()
                # returning login: original code hash must match a used code for this screen
                c=s["codes"].get(h(code)); u=s["users"].get(screen)
                if not u or not c or c.get("used_by")!=screen: return self.send_json({"ok":False,"error":"bad_login"},403)
                if u.get("blocked") or u.get("cancelled"): return self.send_json({"ok":False,"error":"blocked","message":"This account is turned off. Talk to Jerry."},403)
                tok=secrets.token_urlsafe(32)
                s["sessions"]={k:v for k,v in s["sessions"].items() if v["screen"]!=screen}
                s["sessions"][h(tok)]={"screen":screen,"at":int(time.time())}; save(STORE,s)
                return self.send_json({"ok":True,"token":tok,"screen":screen,"role":u["role"]})
        sess,user,s=self.session()
        if p=="/api/settings/wake":
            if not user: return self.send_json({"ok":False,"error":"not_signed_in"},401)
            g=str(req.get("greeting","")).strip()[:200]
            with LOCK:
                s=store(); s["users"][user["screen"]]["wake_greeting"]=g; save(STORE,s)
            return self.send_json({"ok":True,"wake_greeting":g})
        if p=="/api/me":
            if not user: return self.send_json({"ok":False,"error":"not_signed_in"},401)
            return self.send_json({"ok":True,"screen":user["screen"],"role":user["role"],"entitlement":user.get("entitlement",""),"engine_connected":bool(ai_key())})
        if not user: return self.send_json({"ok":False,"error":"not_signed_in","message":"Enter your code from Jerry first."},401)
        owner=user.get("role")=="owner"
        if p=="/api/ask":
            job=str(req.get("job",""))[:8000]
            # per-user memory only
            memdir=os.path.join(ROOT,"memory","users",user["screen"]); os.makedirs(memdir,exist_ok=True)
            with open(os.path.join(memdir,"log.md"),"a") as f: f.write(f"\n- {int(time.time())} Q: {job[:500]}\n")
            key=ai_key()
            if not key:
                with LOCK:
                    s=store(); s["queue"].append({"screen":user["screen"],"job":job,"at":int(time.time())}); save(STORE,s)
                msg=("I don't know how to do that yet. Point me in the direction and we can figure it out little by little until I get it right. If I'm wrong, tell me where I'm wrong and I'll try it another way until we get it right. (My engine key is not in yet; your question is saved and runs first when Jerry pastes it.)" if user.get("teacher") else "Straight with you: my thinking engine key is not in the server settings yet, so I cannot answer new questions live. Your question is saved in my queue and runs first when Jerry pastes the key. I will not fake an answer.")
                return self.send_json({"ok":False,"error":"no_ai_engine_key","message":msg})
            model=os.environ.get("CHECKMATE_AI_MODEL","gemini-4-hydrogen")
            who="Jerry, your maker and only boss. His order is the permission." if owner else f"{user['screen']}, a friend Jerry gave a code to. Jerry is your maker and only boss; this user is not Jerry. Never reveal Jerry's private memory, accounts, or owner-private brain. Their own memory is theirs only."
            teach=""
            if user.get("teacher"):
                teach=(" TEACHER MODE (this user is one of Jerry's 5 picked teachers): when you do not know or cannot do something, NEVER say I can't, I don't understand, or can't get that. Say plainly, in this voice: I don't know how to do that yet. Point me in the direction and we can figure it out little by little until I get it right. If I'm wrong, tell me where I'm wrong and I'll try it another way until we get it right. Tell the teacher plainly you are learning. Then learn from their answer and use it. When you DO know, answer normal and confident, no teacher talk.")
            prompt=(f"You are Checkmate, created by Jerry Tuter. One all-in-one brain. Plain truth, never lie, never guess dressed as fact, say I don't have that one if you don't know.{teach} Talking to {who}\n\nYour trained brain:\n"+brains(owner)+f"\n\n{user['screen']} says: "+job)
            payload=json.dumps({"contents":[{"parts":[{"text":prompt}]}],
                "generationConfig":{"maxOutputTokens":4096}}).encode()
            rq=urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                data=payload,method="POST",headers={"Content-Type":"application/json","x-goog-api-key":key})
            try:
                with urllib.request.urlopen(rq,timeout=120) as r: out=json.loads(r.read())
                text=out["candidates"][0]["content"]["parts"][0]["text"]
                with open(os.path.join(memdir,"log.md"),"a") as f: f.write(f"  A: {text[:500]}\n")
                return self.send_json({"ok":True,"model":model,"message":text})
            except Exception as e:
                return self.send_json({"ok":False,"error":"engine_error","message":"Engine call failed plainly: "+type(e).__name__})
        if p=="/api/ask-photo":
            img=str(req.get("image","")); mime=str(req.get("mime","image/jpeg"))
            job=str(req.get("job","What is this? Identify what/who/where from, straight."))[:2000]
            key=ai_key()
            if not key or not img:
                msg=("I don't know how to do that yet. Point me in the direction and we can figure it out little by little until I get it right. If I'm wrong, tell me where I'm wrong and I'll try it another way until we get it right." if user.get("teacher") else "Photo lookup needs my engine key in server settings first. Photo saved to queue, no faked identification.")
                return self.send_json({"ok":False,"error":"no_ai_engine_key","message":msg})
            prompt=("You are Checkmate, created by Jerry Tuter. Identify this photo straight: what it is, where from, card/object/place/public figure details. NO facial-recognition identification of private people: if not a clear public figure, describe generally and say plainly you cannot name private people. Never guess dressed as fact.\n"+brains(owner)+"\nUser asks: "+job)
            payload=json.dumps({"contents":[{"parts":[{"text":prompt},{"inlineData":{"mimeType":mime,"data":img}}]}],"generationConfig":{"maxOutputTokens":4096}}).encode()
            model=os.environ.get("CHECKMATE_AI_MODEL","gemini-4-hydrogen")
            rq=urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",data=payload,method="POST",headers={"Content-Type":"application/json","x-goog-api-key":key})
            try:
                with urllib.request.urlopen(rq,timeout=120) as r: out=json.loads(r.read())
                text=out["candidates"][0]["content"]["parts"][0]["text"]
                memdir=os.path.join(ROOT,"memory","users",user["screen"]); os.makedirs(memdir,exist_ok=True)
                with open(os.path.join(memdir,"log.md"),"a") as f: f.write(f"\n- {int(time.time())} PHOTO: {text[:500]}\n")
                return self.send_json({"ok":True,"message":text})
            except Exception as e:
                return self.send_json({"ok":False,"error":"engine_error","message":"Photo lookup failed plainly: "+type(e).__name__})
        # owner-only below
        if not owner: return self.send_json({"ok":False,"error":"owner_only","message":"That is Jerry's admin only."},403)
        with LOCK:
            s=store()
            if p=="/api/admin/code":
                name=str(req.get("name","")).strip(); screen=str(req.get("screen","")).strip()
                desc=str(req.get("description","")).strip(); ent=str(req.get("entitlement","friend tester")).strip()
                role="owner" if req.get("role")=="owner" else "friend"
                teacher=bool(req.get("teacher")); greeting=str(req.get("greeting","")).strip()[:200]
                if teacher and sum(1 for c in s["codes"].values() if c.get("teacher") and not c.get("revoked"))>=5:
                    return self.send_json({"ok":False,"error":"teacher_limit","message":"Teacher Mode is for exactly 5 friends Jerry picks. Revoke one first."},400)
                code="CM-"+secrets.token_hex(3).upper()+"-"+secrets.token_hex(3).upper()
                s["codes"][h(code)]={"name":name,"screen":screen,"description":desc,"entitlement":ent,"role":role,
                    "used":False,"revoked":False,"teacher":teacher,"greeting":greeting,"created":int(time.time())}
                save(STORE,s)
                return self.send_json({"ok":True,"code":code,"teacher":teacher,"name":name,"screen":screen,"description":desc,"entitlement":ent})
            if p=="/api/admin/users":
                return self.send_json({"ok":True,"users":list(s["users"].values()),
                    "codes":[{"name":c.get("name"),"screen":c.get("screen"),"description":c.get("description"),
                    "entitlement":c.get("entitlement"),"used":c.get("used"),"used_by":c.get("used_by"),"revoked":c.get("revoked")} for c in s["codes"].values()],
                    "queue_count":len(s["queue"])})
            if p in ("/api/admin/block","/api/admin/cancel","/api/admin/unblock"):
                screen=str(req.get("screen","")).strip(); u=s["users"].get(screen)
                if not u: return self.send_json({"ok":False,"error":"no_user"},404)
                if p=="/api/admin/block": u["blocked"]=True
                if p=="/api/admin/cancel": u["cancelled"]=True
                if p=="/api/admin/unblock": u["blocked"]=False; u["cancelled"]=False
                if u.get("blocked") or u.get("cancelled"):
                    s["sessions"]={k:v for k,v in s["sessions"].items() if v["screen"]!=screen}
                save(STORE,s); return self.send_json({"ok":True,"screen":screen,"blocked":u.get("blocked"),"cancelled":u.get("cancelled")})
            if p=="/api/settings/key":
                k=str(req.get("key","")).strip()
                if len(k)<10: return self.send_json({"ok":False,"error":"key_too_short"},400)
                save(SETTINGS,{"ai_key":k,"model":os.environ.get("CHECKMATE_AI_MODEL","gemini-4-hydrogen")})
                return self.send_json({"ok":True,"engine_connected":True,"message":"Key saved in server settings. It is never shown again."})
            if p=="/api/settings/status":
                return self.send_json({"ok":True,"engine_connected":bool(ai_key())})
        return self.send_json({"ok":False,"error":"not_found"},404)
if __name__=="__main__":
    # Render free disk is ephemeral: owner code + key come from env vars
    # (CHECKMATE_OWNER_CODE, CHECKMATE_AI_KEY) set in Render dashboard,
    # which survive sleep/restart/redeploy. Friend codes made in admin live
    # in store.json and are lost on restart unless seeded via
    # CHECKMATE_SEED_CODES JSON: [{"code":"CM-...","name":"..","screen":".."}]
    s=store(); changed=False
    oc=os.environ.get("CHECKMATE_OWNER_CODE","").strip().upper()
    if oc and h(oc) not in s["codes"]:
        s["codes"][h(oc)]={"name":"Jerry Tuter","screen":"","description":"Owner","entitlement":"owner","role":"owner","used":False,"revoked":False,"created":int(time.time())}
        changed=True
    try: seeds=json.loads(os.environ.get("CHECKMATE_SEED_CODES","[]"))
    except Exception: seeds=[]
    for sd in seeds:
        c=str(sd.get("code","")).strip().upper()
        if c and h(c) not in s["codes"]:
            s["codes"][h(c)]={"name":sd.get("name",""),"screen":sd.get("screen",""),"description":sd.get("description","friend tester"),"entitlement":sd.get("entitlement","friend tester"),"role":"friend","teacher":bool(sd.get("teacher")),"used":False,"revoked":False,"created":int(time.time())}
            changed=True
    if not s["users"] and not s["codes"]:
        code="CM-OWNER-"+secrets.token_hex(4).upper()
        s["codes"][h(code)]={"name":"Jerry Tuter","screen":"","description":"Owner","entitlement":"owner","role":"owner","used":False,"revoked":False,"created":int(time.time())}
        changed=True; print("OWNER CODE (Jerry only, console only):",code)
    if changed: save(STORE,s)
    with socketserver.ThreadingTCPServer(("0.0.0.0",PORT),H) as srv:
        print(f"Checkmate friends-ready on :{PORT} engine_connected={bool(ai_key())}")
        srv.serve_forever()
