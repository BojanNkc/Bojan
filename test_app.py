import subprocess,app
from fastapi.testclient import TestClient
SEGS=[[(i*5+k,i*5+k+.8,"Warum?" if k==0 else "krass.") for k in range(5)] for i in range(20)]
def test_links():
    assert app.allowed("https://youtu.be/x") and not app.allowed("https://evil.com/youtube.com")
    c=TestClient(app.app)
    assert c.post("/api/jobs",data={"url":"http://localhost"}).status_code==400
    assert "Bojan" in c.get("/").text
def test_pick():
    p=app.pick(SEGS,30,3)
    assert len(p)==3 and all(a[2]<=b[1] or b[2]<=a[1] for i,a in enumerate(p) for b in p[i+1:])
def test_render(tmp_path):
    src=tmp_path/"in.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc=s=640x360:d=4","-f","lavfi","-i","sine=d=4","-shortest",str(src)],check=True)
    for fmt in app.SIZES:
        app.render(src,tmp_path,"clip1",SEGS,0,3,fmt,"viral")
        assert abs(app.duration(tmp_path/"clip1.mp4")-3)<.3
