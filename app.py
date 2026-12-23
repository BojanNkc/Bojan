import os,re,json,uuid,time,shutil,base64,secrets,threading,subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI,UploadFile,Form,HTTPException,Request
from fastapi.responses import FileResponse,Response

DATA=Path(os.getenv("DATA_DIR","/tmp/bojan"));DATA.mkdir(parents=True,exist_ok=True)
MAX_MB=int(os.getenv("MAX_MB","1000"));MAX_MIN=int(os.getenv("MAX_MIN","60"))
HOSTS=("youtube.com","youtu.be","twitch.tv","kick.com","vimeo.com")
SIZES={"9:16":(1080,1920),"1:1":(1080,1080),"16:9":(1920,1080)}
STYLES={"viral":(90,"&H00FFFFFF","&H0000E5FF",6),"minimal":(64,"&H00FFFFFF","&H00FFFFFF",2),"gaming":(84,"&H00FFFFFF","&H0000FF66",7)}
HOOKS=set("krass unglaublich niemals wahnsinn geheimnis problem warum wie nie alter digga omg crazy insane secret never why how wow".split())
jobs={};pool=ThreadPoolExecutor(1);model=None
app=FastAPI()

@app.middleware("http")
async def lock(req:Request,call_next):
    pw=os.getenv("APP_PASSWORD")
    if pw:
        try: given=base64.b64decode(req.headers.get("authorization","")[6:]).decode().split(":",1)[1]
        except Exception: given=""
        if not secrets.compare_digest(given.encode(),pw.encode()):
            return Response(status_code=401,headers={"WWW-Authenticate":"Basic"})
    return await call_next(req)

def allowed(url):
    p=urlparse(url);h=(p.hostname or "").lower()
    return p.scheme in("http","https") and any(h==d or h.endswith("."+d) for d in HOSTS)

def run(cmd,cwd=None):
    r=subprocess.run(cmd,cwd=cwd,capture_output=True,text=True,timeout=3600)
    if r.returncode: raise RuntimeError("Videoverarbeitung fehlgeschlagen: "+r.stderr[-300:])
    return r.stdout

def duration(f):
    try: return float(run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(f)]).strip())
    except ValueError: raise RuntimeError("Die Datei ist kein lesbares Video.")

def download(url,d):
    import yt_dlp
    def check(info,*,incomplete):
        if info.get("is_live"): return "Laufende Livestreams gehen nicht. Warte, bis der Stream beendet ist."
        if (info.get("duration") or 0)>MAX_MIN*60: return f"Video ist länger als {MAX_MIN} Minuten."
    o={"outtmpl":str(d/"source.%(ext)s"),"format":"bv*[height<=1080]+ba/b[height<=1080]/b","merge_output_format":"mp4",
       "noplaylist":True,"match_filter":check,"max_filesize":MAX_MB*1024*1024,"quiet":True}
    try:
        with yt_dlp.YoutubeDL(o) as y: y.download([url])
    except Exception as e: raise RuntimeError("Die Plattform hat den Zugriff abgelehnt. Lade die Datei stattdessen hoch. Details: "+str(e)[-200:])
    f=next((p for p in d.glob("source.*") if p.suffix!=".part"),None)
    if not f: raise RuntimeError("Nichts geladen (Livestream, zu lang oder zu groß). Lade die Datei stattdessen hoch.")
    return f

def transcribe(f,total,job):
    global model
    if model is None:
        from faster_whisper import WhisperModel
        model=WhisperModel(os.getenv("WHISPER_MODEL","base"),compute_type="int8")
    segs,_=model.transcribe(str(f),word_timestamps=True,vad_filter=True)
    out=[]
    for s in segs:
        words=[(w.start,w.end,w.word.strip()) for w in (s.words or [])]
        if words: out.append(words)
        job["progress"]=min(100,int(s.end/total*100))
    return out

def pick(segs,length,count):
    """Ganze Sätze sammeln, nach Auffälligkeit bewerten, ohne Überschneidung wählen."""
    cands=[]
    for i in range(len(segs)):
        a=segs[i][0][0];words=[];
        for s in segs[i:]:
            if s[-1][1]-a>length*1.15: break
            words+=s;b=s[-1][1]
            if b-a>=length*.7:
                text=[w[2].lower().strip(".,!?") for w in words]
                head=" ".join(w[2] for w in words[:25])
                score=(sum(t in HOOKS for t in text)*3+sum(w[2].endswith(("!","?")) for w in words)*2
                       +len(words)/(b-a)+(5 if "?" in head or "!" in head else 0)+(3 if words[-1][2].endswith((".","!","?")) else 0))
                cands.append((score,a,b))
    chosen=[]
    for c in sorted(cands,reverse=True):
        if all(c[2]<=x[1] or c[1]>=x[2] for x in chosen): chosen.append(c)
        if len(chosen)==count: break
    return chosen

def face_x(f,a,b):
    import cv2
    cap=cv2.VideoCapture(str(f));det=cv2.CascadeClassifier(cv2.data.haarcascades+"haarcascade_frontalface_default.xml");xs=[]
    for i in range(12):
        cap.set(cv2.CAP_PROP_POS_MSEC,(a+(b-a)*i/12)*1000);ok,img=cap.read()
        if not ok: continue
        faces=det.detectMultiScale(cv2.cvtColor(img,cv2.COLOR_BGR2GRAY),1.1,5,minSize=(60,60))
        if len(faces):
            x,y,w,h=max(faces,key=lambda r:r[2]*r[3]);xs.append((x+w/2)/img.shape[1])
    cap.release()
    return sorted(xs)[len(xs)//2] if xs else .5

def stamp(t):
    c=int(round(max(t,0)*100));return f"{c//360000}:{c//6000%60:02}:{c//100%60:02}.{c%100:02}"

def subtitles(segs,a,b,w,h,style):
    size,color,hi,border=STYLES[style]
    out=f"[Script Info]\nPlayResX: {w}\nPlayResY: {h}\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,Bold,Outline,Alignment,MarginL,MarginR,MarginV\nStyle: S,DejaVu Sans,{size},{color},&H00000000,-1,{border},2,60,60,{h//5}\n[Events]\nFormat: Layer,Start,End,Style,Text\n"
    words=[x for s in segs for x in s if x[0]>=a and x[1]<=b+.1]
    for i in range(0,len(words),3):
        group=words[i:i+3]
        for k,x in enumerate(group):
            end=group[k+1][0] if k+1<len(group) else x[1]
            line=" ".join(("{\\c%s&}%s{\\c%s&}"%(hi,t,color)) if j==k else t for j,t in enumerate(re.sub(r"[{}\\]","",g[2]) for g in group))
            out+=f"Dialogue: 0,{stamp(x[0]-a)},{stamp(end-a)},S,{line}\n"
    return out

def render(src,d,name,segs,a,b,fmt,style):
    w,h=SIZES[fmt];x=face_x(src,a,b)
    (d/f"{name}.ass").write_text(subtitles(segs,a,b,w,h,style),encoding="utf-8")
    vf=(f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:'max(0,min(iw-{w},iw*{x:.3f}-{w//2}))':(ih-{h})/2,ass={name}.ass")
    run(["ffmpeg","-y","-ss",str(a),"-i",str(src.resolve()),"-t",str(b-a),"-vf",vf,"-c:v","libx264","-preset","veryfast","-crf","20","-threads","2",
         "-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart",f"{name}.mp4"],cwd=d)

def process(jid,url,src,count,length,fmt,style):
    job=jobs[jid];d=DATA/jid
    try:
        if url: job["status"]="Video wird geladen";src=download(url,d)
        total=duration(src)
        if total>MAX_MIN*60: raise RuntimeError(f"Video ist länger als {MAX_MIN} Minuten.")
        job["status"]="Sprache wird erkannt";segs=transcribe(src,total,job)
        job["status"]="Momente werden gesucht";picks=pick(segs,length,count)
        if not picks: raise RuntimeError("Keine passende Stelle gefunden. Ist im Video genug Sprache? Probiere kürzere Clips.")
        job.update(src=str(src),segs=segs,fmt=fmt,style=style)
        for n,(_,a,b) in enumerate(picks,1):
            job.update(status=f"Clip {n} von {len(picks)} wird exportiert",progress=int((n-1)/len(picks)*100))
            render(src,d,f"clip{n}",segs,a,b,fmt,style)
            job["clips"].append({"name":f"clip{n}","start":round(a,1),"end":round(b,1)})
        job.update(status="Fertig",progress=100,done=True)
    except Exception as e: job.update(error=str(e),done=True)

def cleanup():
    for d in DATA.iterdir():
        j=jobs.get(d.name)
        if time.time()-d.stat().st_mtime>6*3600 and (not j or j["done"]): shutil.rmtree(d,ignore_errors=True);jobs.pop(d.name,None)

@app.post("/api/jobs")
def create(url:str=Form(""),file:UploadFile|None=None,count:int=Form(3),length:int=Form(45),fmt:str=Form("9:16"),style:str=Form("viral")):
    cleanup()
    if count not in(1,3,5,10) or length not in(30,45,60,90) or fmt not in SIZES or style not in STYLES: raise HTTPException(400,"Ungültige Auswahl.")
    has=bool(file and file.filename)
    if not has and not allowed(url): raise HTTPException(400,"Bitte Datei wählen oder einen Link von YouTube, Twitch, Kick oder Vimeo einfügen.")
    jid=uuid.uuid4().hex;d=DATA/jid;d.mkdir();src=None
    if has:
        src=d/"source.video";n=0
        with src.open("wb") as out:
            while chunk:=file.file.read(1<<20):
                n+=len(chunk)
                if n>MAX_MB<<20: shutil.rmtree(d);raise HTTPException(413,f"Datei ist größer als {MAX_MB} MB.")
                out.write(chunk)
    jobs[jid]={"status":"Wartet","progress":0,"done":False,"error":None,"clips":[]}
    pool.submit(process,jid,None if has else url,src,count,length,fmt,style)
    return {"id":jid}

def get(jid):
    if jid not in jobs: raise HTTPException(404,"Projekt nicht mehr vorhanden (Server neu gestartet oder abgelaufen).")
    return jobs[jid]

@app.get("/api/jobs/{jid}")
def status(jid:str): return {k:v for k,v in get(jid).items() if k not in("src","segs")}

@app.post("/api/jobs/{jid}/{name}")
def redo(jid:str,name:str,start:float=Form(...),end:float=Form(...),style:str=Form("viral")):
    job=get(jid);clip=next((c for c in job["clips"] if c["name"]==name),None)
    if not job["done"] or not clip or style not in STYLES or not(0<=start<end<=start+180): raise HTTPException(400,"Ungültige Zeiten.")
    def work():
        try:
            render(Path(job["src"]),DATA/jid,name,job["segs"],start,end,job["fmt"],style);clip.update(start=start,end=end)
            job.update(status="Fertig",error=None)
        except Exception as e: job["error"]=str(e)
        job["done"]=True
    job.update(done=False,status="Clip wird neu gerendert",progress=0);pool.submit(work);return {"ok":True}

@app.get("/clips/{jid}/{name}.mp4")
def clip(jid:str,name:str):
    get(jid)
    if not re.fullmatch(r"clip\d+",name) or not (DATA/jid/f"{name}.mp4").exists(): raise HTTPException(404)
    return FileResponse(DATA/jid/f"{name}.mp4",media_type="video/mp4")

@app.get("/")
def home(): return FileResponse(Path(__file__).parent/"static/index.html")
