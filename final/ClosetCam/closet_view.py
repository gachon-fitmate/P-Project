"""간이 실시간 화면 (live.py를 돌리는 PC에서만, localhost): 파이 문 카메라 영상 + live.py의 실시간 판정, 내부 카메라 화면
+ 옷걸이 모델의 실시간 판정, 8칸 상태, 판정 기록, 칸 다시 박스치기.
  python closet_view.py "http://<파이 주소>:8090/stream?key=..."   (live.py --url 과 같은 주소)  -> http://localhost:8095/
같은 PC에서 live.py --url ... 를 함께 돌립니다: 이 화면은 live.py가 쓰는 events.jsonl, doorcam/dets.jsonl, doorcam/track/을
읽습니다. 파이에서는 /incam, /incam/snap, ws://파이:8091/live(문·내부 화면, 내부 판정, 문 상태: 끊기면 스스로 다시 연결).
칸 저장은 이 PC에서 파이로 ssh(pi/key_setup.ps1로 키 등록; FITMATE_PI=사용자@주소 로 바꿀 수 있음)."""
import asyncio, json, os, subprocess, sys, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CLOSET = Path(__file__).resolve().parent
EVENTS, DETS, TRACK = CLOSET / "events.jsonl", CLOSET / "doorcam" / "dets.jsonl", CLOSET / "doorcam" / "track"
STREAM = sys.argv[1]
INCAM, SNAP, NOW, LOOK = (STREAM.replace("/stream?", f"/incam{p}?", 1) for p in ("", "/snap", "/now", "/look"))
_u = urllib.parse.urlparse(STREAM)
LIVE = f"ws://{_u.hostname}:8091/live?{_u.query}"  # pi_stream --ws-port: door + inside pictures + inside looks, pushed
PAGE_WS = 8096  # the page's WebSocket here (localhost): the relay of LIVE
PI = os.environ.get("FITMATE_PI") or "fitmate-admin@" + urllib.parse.urlparse(STREAM).hostname  # ssh: this PC's key
SLOTS_PI = "fitmate/incam/hanger_live_slots.json"  # the 8 slot boxes the inside camera judges by (incam/hanger_pi*.json)
SLOTS_HERE = CLOSET / "models" / "incam" / "hanger_live_slots.json"  # live.py's copy ("칸 전체" from the snap photo)


def ssh(cmd, data=None, timeout=30):
    return subprocess.run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", PI, cmd], input=data, capture_output=True,
                          timeout=timeout)


def save_slots(boxes):
    """8 boxes drawn on the page -> the Pi's slot file (the old one kept as .<time>.bak.json) and this PC's copy, then the
    Pi's camera programs again (they read it at the start). -> what happened, for the page"""
    try:
        boxes = {int(k): [float(x) for x in v] for k, v in boxes.items()}
    except (TypeError, ValueError, AttributeError):
        return "형식이 잘못됐습니다"
    if sorted(boxes) != list(range(1, 9)):
        return "1~8번 박스가 모두 있어야 합니다"
    for i, (x1, y1, x2, y2) in boxes.items():  # as hanger_runtime.parse_slots checks
        if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
            return f"{9 - i}번 박스가 잘못됐습니다"
        for j, (a1, b1, a2, b2) in boxes.items():
            if i < j and max(x1, a1) < min(x2, a2) and max(y1, b1) < min(y2, b2):
                return f"{9 - j}번과 {9 - i}번 박스가 겹칩니다"
    r = ssh(f"cat {SLOTS_PI}")
    if r.returncode:
        return "파이의 칸 파일을 읽지 못했습니다: " + r.stderr.decode("utf-8", "replace")[-200:]
    doc = json.loads(r.stdout)
    doc["slots"] = [{"slot_id": i, "bounds": [round(x, 5) for x in boxes[i]]} for i in range(1, 9)]
    data, when = json.dumps(doc, indent=2).encode(), time.strftime("%Y%m%d-%H%M%S")
    r = ssh(f"cp {SLOTS_PI} {SLOTS_PI[:-5]}.{when}.bak.json && cat > {SLOTS_PI}.tmp && mv {SLOTS_PI}.tmp {SLOTS_PI}", data)
    if r.returncode:
        return "파이에 쓰지 못했습니다: " + r.stderr.decode("utf-8", "replace")[-200:]
    if SLOTS_HERE.exists():
        SLOTS_HERE.with_name(f"hanger_live_slots.{when}.bak.json").write_bytes(SLOTS_HERE.read_bytes())
        SLOTS_HERE.write_bytes(data)
    try:
        ssh("bash fitmate/tools/restart_here.sh", timeout=40)
    except subprocess.TimeoutExpired:
        pass
    return (f"저장했습니다 (이전 파일: hanger_live_slots.{when}.bak.json). 파이의 카메라 프로그램을 다시 시작했습니다: "
            "내부 판정은 모델을 여는 20초쯤 뒤부터 새 칸으로 나옵니다")


def tail(p, n, back=400_000):
    if not p.exists():
        return []
    with p.open("rb") as f:
        f.seek(max(0, f.seek(0, 2) - back))
        lines = f.read().decode("utf-8", "replace").splitlines()[-n:]
    out = []
    for l in lines:
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def judging():
    """live.py writes a move's crops to doorcam/track/ as it starts judging it, and the call to events.jsonl when done:
    a crop newer than the last call (and under 90 s old) = a move being judged now"""
    try:
        newest = max((e.stat().st_mtime for e in os.scandir(TRACK) if e.name.endswith(".jpg")), default=0)
    except OSError:
        return False
    done = EVENTS.stat().st_mtime if EVENTS.exists() else 0
    return newest > done and time.time() - newest < 90


PAGE = r"""<!doctype html><meta charset="utf-8"><title>옷장 실시간</title>
<style>
body{margin:0;font-family:system-ui,"Malgun Gothic",sans-serif;background:#f5f5f4;color:#1c1917}
header{padding:10px 16px;background:#1c1917;color:#fafaf9;display:flex;gap:16px;align-items:baseline}
header b{font-size:18px} header span{font-size:13px;opacity:.75}
main{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(320px,1fr);gap:12px;padding:12px}
section{background:#fff;border-radius:10px;padding:10px 12px;box-shadow:0 1px 2px #0001}
h2{font-size:14px;margin:0 0 8px;color:#57534e}
#views{display:grid;grid-template-columns:1fr 1fr;gap:10px} #views h3{font-size:13px;margin:0 0 4px;color:#57534e;font-weight:600}
.view{position:relative} .view img{width:100%;display:block;border-radius:6px;background:#e7e5e4;aspect-ratio:16/9;object-fit:contain}
.view canvas{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.badge{position:absolute;left:8px;top:8px;padding:3px 9px;border-radius:999px;font-size:13px;font-weight:600;background:#1c1917cc;color:#fff}
.badge.see{background:#16a34add} .badge.judge{background:#ea580cdd} .badge.done{background:#2563ebdd}
#slots{display:grid;grid-template-columns:repeat(8,1fr);gap:6px}
.slot{border-radius:8px;padding:8px 4px;text-align:center;font-size:12px;background:#e7e5e4;min-height:52px}
.slot b{display:block;font-size:18px} .slot.clothes{background:#bbf7d0} .slot.empty{background:#fef3c7} .slot.none{background:#e7e5e4;color:#78716c}
.slot.busy{background:#dbeafe} .slot.flash{outline:3px solid #2563eb} .slot small{display:block;font-size:11px}
#log{max-height:62vh;overflow:auto} .ev{display:flex;gap:10px;padding:6px 0;border-bottom:1px solid #f0efed;font-size:13px}
.ev img{width:56px;height:56px;object-fit:cover;border-radius:6px;background:#eee} .t{color:#78716c;min-width:62px}
.tag{padding:1px 6px;border-radius:4px;font-size:12px} .등록{background:#bbf7d0}.미등록{background:#fecaca}.확인필요{background:#fde68a}.옷아님{background:#e7e5e4}
#snap img{width:100%;border-radius:6px} small{color:#78716c}
button{font:inherit;font-size:13px;padding:4px 10px;border-radius:6px;border:1px solid #d6d3d1;background:#fff;cursor:pointer}
button.on{background:#2563eb;color:#fff;border-color:#2563eb} button.main{background:#1c1917;color:#fff}
#calcv{width:100%;aspect-ratio:16/9;display:block;border-radius:6px;cursor:crosshair;touch-action:none;background:#e7e5e4}
#calbtns{display:flex;gap:4px;flex-wrap:wrap;margin-bottom:6px;align-items:center}
@media (max-width:900px){main{grid-template-columns:1fr} #views{grid-template-columns:1fr} #slots{grid-template-columns:repeat(4,1fr)} #log{max-height:none}}
</style>
<header><b>옷장 실시간</b><span id="st">연결 중…</span></header>
<main>
 <div>
  <section><h2>카메라 (파이) · 실시간 판정</h2><div id="views">
   <div><h3>문 카메라 · live.py <small>(초록 = 옷, 파랑 = 팔, 주황 = 옷걸이)</small></h3>
    <div class="view"><img id="door" alt=""><canvas id="cv"></canvas><span class="badge" id="doorbadge">연결 중</span></div></div>
   <div><h3>내부 카메라 · 옷걸이 모델 <small>(주황 = 고리, 점선 = 칸)</small> <small id="insidet"></small> <button id="calopen">칸 다시 박스치기</button></h3>
    <div class="view"><img id="inside" alt=""><canvas id="icv"></canvas><span class="badge" id="inbadge">연결 중</span></div></div></div></section>
  <section style="margin-top:12px;display:none" id="cal"><h2>칸 다시 박스치기 <small>· 지금 내부 카메라 화면 위에 칸마다 고리가 들어갈 자리를 드래그 (주황 = 지금 보이는 고리)</small></h2>
   <div id="calbtns"></div><canvas id="calcv"></canvas>
   <div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap"><button id="calnew">화면 다시 받기</button>
    <button class="main" id="calsave">저장 (파이에 적용)</button><button id="calno">취소</button><small id="calmsg"></small></div></section>
  <section style="margin-top:12px"><h2>칸 1~8 <small id="slotnote"></small></h2><div id="slots"></div></section>
  <section style="margin-top:12px" id="snap"><h2>문 닫힌 뒤 내부 사진 <small id="snapt"></small></h2><div id="snapimg"><small>아직 없음</small></div></section>
 </div>
 <section><h2>판정 기록 (최근 순)</h2><div id="log"></div></section>
</main>
<script>
const SAY={with_clothes:"옷",empty_hanger:"빈 옷걸이",unknown:"?",null:"없음"};
const N=slot=>9-slot;  // the slot's name as people see it: 1 on the closet's left (the camera's right); records keep slot_id
const hm=t=>new Date(t).toLocaleTimeString("ko-KR",{hour12:false});
const $=id=>document.getElementById(id);
function words(st){ let m; if(!st) return "-";
  const fixed={"No hook":"옷걸이 없음","Initial hook":"옷걸이 있음","Multiple hooks":"고리 여러 개","With clothes":"옷","Empty hanger":"빈 옷걸이","Unclear":"불확실","Hook confirmed":"옷걸이 있음"};
  if(fixed[st]) return fixed[st];
  if(m=st.match(/^Hook ([\d.]+)\/([\d.]+)s$/)) return `걸리는 중 ${m[1]}/${m[2]}초`;
  if(m=st.match(/^Checking removal ([\d.]+)\/([\d.]+)s$/)) return `빠지는 중 ${m[1]}/${m[2]}초`;
  return st; }
let lastSnap="", look=null;
function fit(c){ const r=c.getBoundingClientRect(); c.width=r.width; c.height=r.height; const g=c.getContext("2d"); g.clearRect(0,0,c.width,c.height); return g; }
function drawLook(){
  const g=fit($("icv")), W=$("icv").width, H=$("icv").height;
  if(!look || Date.now()/1000-look.t>3) return;
  g.font="bold 13px sans-serif"; g.lineWidth=1.5;
  for(const s of look.slots){ const [x1,y1,x2,y2]=s.bounds, busy=/Hook |Checking/.test(s.status||"");
    g.setLineDash([5,4]); g.strokeStyle=busy?"#3b82f6":s.holds==="with_clothes"?"#22c55e":s.holds==="empty_hanger"?"#eab308":"#ffffffaa";
    g.strokeRect(x1*W,y1*H,(x2-x1)*W,(y2-y1)*H); g.setLineDash([]);
    g.fillStyle=g.strokeStyle; g.fillText(String(N(s.slot)),x1*W+3,y1*H+14); }
  g.lineWidth=2.5; g.strokeStyle="#f97316";
  for(const [x1,y1,x2,y2] of look.hooks) g.strokeRect(x1*W,y1*H,(x2-x1)*W,(y2-y1)*H);
}
// the Pi's pictures come over one WebSocket (relayed here, see relay()): both sides dial again by themselves when it drops
let piOn=null, doorAt=0, insideT=0, insideBytes=null, doorState=null;  // doorState: the Pi's switch, "open" / "closed"
function show(id, bytes){ const im=$(id), old=im.src; im.src=URL.createObjectURL(new Blob([bytes],{type:"image/jpeg"})); if(old.startsWith("blob:")) URL.revokeObjectURL(old); }
function insideShow(){
  const age=Date.now()/1000-insideT;
  $("insidet").textContent= !insideT?"· 화면 없음": age<3?"· 실시간":`· ${age<120?Math.round(age)+"초":Math.round(age/60)+"분"} 전 화면 (문 닫힘)`;
  drawLook();
  // the door decides, as for the inside camera itself: open = judging, shut = stopped
  const live=look && Date.now()/1000-look.t<3, busy=live && (look.slots||[]).filter(s=>/Hook |Checking/.test(s.status||""));
  const shut=doorState==="closed";
  $("inbadge").textContent= shut?"판정 중지 (문 닫힘)": !doorState?"연결 중": !live?"판정 중 · 모델 준비 중":
    busy.length? "판정 중 · "+busy.map(s=>`${N(s.slot)}번${words(s.status)}`).join(" · ") : `판정 중 · 고리 ${(look.hooks||[]).length}개`;
  $("inbadge").className="badge"+(shut||!doorState?"":busy.length?" judge":" see");
}
(function live(){
  const ws=new WebSocket(`ws://${location.hostname}:8096/`); ws.binaryType="arraybuffer";
  ws.onmessage=e=>{
    if(typeof e.data==="string"){ const m=JSON.parse(e.data);
      if("pi" in m){ piOn=m.pi; if(!m.pi) doorState=null; } else if("door" in m){ doorState=m.door; doorShow(); insideShow(); } else { look=m; insideShow(); } return; }
    const b=new Uint8Array(e.data);
    if(b[0]===68){ show("door", b.subarray(1)); doorAt=Date.now(); }  // "D"
    else if(b[0]===73){ insideT=new DataView(e.data,1,8).getFloat64(0,true); insideBytes=b.slice(9); show("inside", insideBytes); insideShow(); }  // "I"
  };
  ws.onclose=()=>{ piOn=null; setTimeout(live,1000); };
})();
setInterval(insideShow,1000);
// the door: live.py's boxes on its last frame (fetched every 0.15 s: live.py's own pace, ~0.4 s a frame, is the limit),
// and what it is doing
let lastS=null, dets=null;
function doorShow(){
  const s=lastS||{events:[],judging:false};
  const c=$("cv"), g=fit(c), fresh=dets && Date.now()/1000-dets.frame<3, boxes=fresh?(dets.boxes||[]):[];
  g.lineWidth=3; g.font="bold 14px sans-serif";
  // dets.still: garment boxes live.py's Still holds back (a TV taken for a garment): grey, dashed, not "옷 보임"
  const still=new Set(fresh?(dets.still||[]):[]), moving=boxes.filter((_,i)=>!still.has(i));
  boxes.forEach(([lab,conf,x1,y1,x2,y2],i)=>{ const st=still.has(i);
    g.strokeStyle=st?"#9ca3af":lab==="팔"?"#60a5fa":lab==="옷"?"#22c55e":"#f97316"; g.setLineDash(st?[6,5]:[]);
    g.strokeRect(x1*c.width,y1*c.height,(x2-x1)*c.width,(y2-y1)*c.height); g.setLineDash([]);
    g.fillStyle=g.strokeStyle; g.fillText(st?`가만히 있음 (무시) ${(+conf).toFixed(2)}`:`${lab} ${(+conf).toFixed(2)}`,x1*c.width+4,y1*c.height+16); });
  const door=[...s.events].reverse().find(e=>!e.type), recent=door && Date.now()-Date.parse(door.time)<15000;
  const b=$("doorbadge");
  // the door decides: open = judging (always), shut = stopped; what live.py is at goes after "판정 중"
  if(!piOn || Date.now()-doorAt>4000){ b.textContent= piOn?"영상 기다리는 중":"영상 끊김 · 다시 연결 중"; b.className="badge"; }
  else if(doorState==="closed"){ b.textContent="판정 중지 (문 닫힘)"; b.className="badge"; }
  else if(!doorState){ b.textContent="연결 중"; b.className="badge"; }
  else if(!fresh){ b.textContent="판정 중 · live.py 응답 없음"; b.className="badge judge"; }
  else { const more= s.judging?" · 옷 판정 계산 중": moving.some(x=>x[0]==="옷")?" · 옷 보임":
      recent?` · 방금: ${door.action==="in"?"입고":"출고"} · ${door.result}${door.garment?" · "+door.garment:""}`:"";
    b.textContent="판정 중"+more; b.className="badge "+(s.judging?"judge":recent&&!more.includes("옷 보임")?"done":"see"); }
}
(async function detsLoop(){ try{ const r=await fetch("/api/dets"); if(r.ok){ const d=await r.json(); if(d && (!dets || d.seq!==dets.seq || d.frame!==dets.frame)){ dets=d; doorShow(); } } }catch(e){}
  setTimeout(detsLoop,150); })();
async function tick(){
  let s; try{ s=await (await fetch("/api/state")).json(); }catch(e){ $("st").textContent="이 PC 서버 연결 끊김"; return; }
  $("st").textContent=`${hm(Date.now())} · 파이 실시간 영상 ${piOn===true?"연결됨":piOn===false?"끊김 (다시 연결 중)":"이 PC 서버에 연결 중"} · 판정 ${s.events.length}건 표시`;
  lastS=s; doorShow();
  // slots: live from the hanger models while they look; else the last full-rail read + hanger events after it
  const st={}; let base=0, lastSlot=null;
  const full=[...s.events].reverse().find(e=>e.type==="칸 전체");
  if(full){ base=Date.parse(full.photo_time)/1000; for(const x of full.slots) st[x.slot_id]=x.state==="no_hook_detected"?null:x.state; }
  for(const e of s.incam.filter(e=>e.t>base && e.dir!=="snap")){ st[e.slot]= e.dir==="in"?e.state: e.dir==="on"?"with_clothes": e.dir==="off"?"empty_hanger": null; lastSlot=e; }
  const live=look && Date.now()/1000-look.t<3;
  $("slotnote").textContent= live?"(옷걸이 모델 실시간)": full?`(${hm(full.photo_time)} 사진 + 그 뒤 변화)`:"(변화 기록: 문을 한 번 닫으면 8칸 전체를 읽음)";
  $("slots").innerHTML=[1,2,3,4,5,6,7,8].map(i=>{
    const fl=lastSlot&&lastSlot.slot===i&&Date.now()/1000-lastSlot.t<15?" flash":"";
    if(live){ const x=look.slots.find(s=>s.slot===i)||{}, busy=/Hook |Checking/.test(x.status||"");
      const cls=busy?"busy":x.holds==="with_clothes"?"clothes":x.holds==="empty_hanger"?"empty":x.status==="No hook"?"none":"";
      return `<div class="slot ${cls}${fl}"><b>${N(i)}</b>${x.holds&&!busy?SAY[x.holds]:words(x.status)}${x.holds&&busy?`<small>(${SAY[x.holds]})</small>`:""}</div>`; }
    const v=st[i]; const cls=v==="with_clothes"?"clothes":v==="empty_hanger"?"empty":"none";
    return `<div class="slot ${cls}${fl}"><b>${N(i)}</b>${v===undefined?"-":SAY[v]??v}</div>`}).join("");
  // snap photo
  const sn=[...s.incam].reverse().find(e=>e.dir==="snap");
  if(sn && sn.photo!==lastSnap){ lastSnap=sn.photo; $("snapimg").innerHTML=`<img src="/snap?name=${encodeURIComponent(sn.photo)}">`; $("snapt").textContent=hm(sn.t*1000); }
  // log
  $("log").innerHTML=[...s.events].reverse().map(e=>{
    if(e.type==="칸 전체") return `<div class="ev"><span class="t">${hm(e.time)}</span><span>내부 사진으로 8칸 판정: ${e.slots.map(x=>N(x.slot_id)+"="+(SAY[x.state]??(x.state==="no_hook_detected"?"없음":x.state))).join(", ")}</span></div>`;
    if(e.type==="칸") return `<div class="ev"><span class="t">${hm(e.time)}</span><span>짝짓기: ${e.action==="in"?"입고":"출고"} → <b>${e.slot?N(e.slot)+"번 칸":"칸 모름"}</b> ${e.garment?("· "+e.garment):""} <small>${e.result??"문 카메라 판정 없음"}</small></span></div>`;
    if(e.type==="정정") return `<div class="ev">${e.crop?`<img src="/file?path=${encodeURIComponent(e.crop)}">`:"<img>"}<div><span class="t">${hm(e.time)}</span>
      <b>정정</b> ${e.was} → ${e.result==="등록"?`<b>${e.garment}</b> <small>p=${(+e.p).toFixed(2)} · ${e.action==="in"?"입고":"출고"}${e.slot?" · "+N(e.slot)+"번 칸":""}</small>`:`<small>후보: ${(e.candidates||[]).join(", ")}</small>`}
      <br><small>나중에 등록된 옷과 다시 비교</small></div></div>`;
    const r=e.result||""; return `<div class="ev">${e.crop?`<img src="/file?path=${encodeURIComponent(e.crop)}">`:"<img>"}<div><span class="t">${hm(e.time)}</span>
      <b>${e.action==="in"?"입고":e.action==="out"?"출고":e.action}</b> <span class="tag ${r.replace(/\s/g,"")}">${r}</span> ${e.garment??""} ${e.p!=null?`<small>p=${(+e.p).toFixed(2)}</small>`:""}
      ${e.candidates&&e.candidates.length?`<br><small>후보: ${e.candidates.join(", ")}</small>`:""}</div></div>`}).join("") || "<small>아직 판정이 없습니다. 문 카메라 앞에서 옷을 넣거나 꺼내 보세요.</small>";
}
setInterval(tick,700); tick();
// drawing the 8 slot boxes again on the inside camera's picture
let cal=null;
async function calFrame(){ if(!insideBytes) throw 0; cal.img=await createImageBitmap(new Blob([insideBytes],{type:"image/jpeg"})); cal.hooks=look?look.hooks:[]; }
function calButtons(){ $("calbtns").innerHTML="칸: "+[1,2,3,4,5,6,7,8].map(i=>`<button class="${i===cal.cur?"on":""}" data-i="${i}">${N(i)}${cal.boxes[i]?"":" ?"}</button>`).join("")
  +" <small>번호를 눌러 그 칸만 다시 그릴 수 있음</small>";
  for(const b of $("calbtns").querySelectorAll("button")) b.onclick=()=>{cal.cur=+b.dataset.i; calButtons(); calDraw();}; }
function calDraw(){ const c=$("calcv"), r=c.getBoundingClientRect(), k=devicePixelRatio||1; c.width=r.width*k; c.height=r.height*k;
  const g=c.getContext("2d"), W=c.width, H=c.height; g.drawImage(cal.img,0,0,W,H);
  g.lineWidth=2*k; g.strokeStyle="#f97316"; for(const [x1,y1,x2,y2] of cal.hooks) g.strokeRect(x1*W,y1*H,(x2-x1)*W,(y2-y1)*H);
  g.font=`bold ${15*k}px sans-serif`;
  const box=(b,i,cur)=>{ const [x1,y1,x2,y2]=b; g.setLineDash(cur?[]:[6*k,4*k]); g.lineWidth=(cur?3:2)*k; g.strokeStyle=cur?"#2563eb":"#16a34a";
    g.strokeRect(x1*W,y1*H,(x2-x1)*W,(y2-y1)*H); g.setLineDash([]); g.fillStyle=g.strokeStyle; g.fillText(String(N(i)),x1*W+3*k,y1*H-4*k); };
  for(const i in cal.boxes) if(+i!==cal.cur || !cal.drag) box(cal.boxes[i],+i,+i===cal.cur);
  if(cal.drag) box(cal.drag,cal.cur,true); }
function calAt(e){ const r=$("calcv").getBoundingClientRect(); return [Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),Math.min(1,Math.max(0,(e.clientY-r.top)/r.height))]; }
let calStart=null;
$("calcv").onpointerdown=e=>{ if(!cal) return; $("calcv").setPointerCapture(e.pointerId); calStart=calAt(e); };
$("calcv").onpointermove=e=>{ if(!calStart) return; const [x,y]=calAt(e); cal.drag=[Math.min(x,calStart[0]),Math.min(y,calStart[1]),Math.max(x,calStart[0]),Math.max(y,calStart[1])]; calDraw(); };
$("calcv").onpointerup=e=>{ if(!calStart) return; calStart=null; const d=cal.drag; cal.drag=null;
  if(d && d[2]-d[0]>.005 && d[3]-d[1]>.01){ cal.boxes[cal.cur]=d.map(v=>Math.round(v*1e5)/1e5); if(cal.cur<8) cal.cur++; }
  if(cal.sure){ cal.sure=false; $("calsave").textContent="저장 (파이에 적용)"; }
  calButtons(); calDraw(); };
$("calopen").onclick=async()=>{ cal={boxes:{},cur:1,drag:null,hooks:[]};
  if(look) for(const s of look.slots) cal.boxes[s.slot]=s.bounds.slice();
  try{ await calFrame(); }catch(e){ alert("내부 카메라 화면을 받지 못했습니다"); cal=null; return; }
  $("cal").style.display=""; $("calmsg").textContent="이전 칸(초록 점선)에서 시작합니다. 카메라 왼쪽 칸(8번)부터 차례로 드래그하세요."; calButtons(); calDraw(); $("cal").scrollIntoView({behavior:"smooth"}); };
$("calnew").onclick=async()=>{ try{ await calFrame(); calDraw(); }catch(e){} };
$("calno").onclick=()=>{ cal=null; $("cal").style.display="none"; };
$("calsave").onclick=async()=>{
  const b=cal.boxes, miss=[1,2,3,4,5,6,7,8].filter(i=>!b[i]); if(miss.length){ $("calmsg").textContent=`${miss.join(", ")}번 박스가 없습니다`; return; }
  for(let i=1;i<=8;i++) for(let j=i+1;j<=8;j++){ const [x1,y1,x2,y2]=b[i],[a1,b1,a2,b2]=b[j];
    if(Math.max(x1,a1)<Math.min(x2,a2) && Math.max(y1,b1)<Math.min(y2,b2)){ $("calmsg").textContent=`${i}번과 ${j}번 박스가 겹칩니다`; return; } }
  // asked on the page, not with confirm(): the app's browser pane shows no dialogs (confirm() there is a silent "no")
  if(!cal.sure){ cal.sure=true; $("calsave").textContent="정말 저장 (한 번 더 누르기)"; $("calmsg").textContent="파이의 칸 파일을 바꾸고 파이 카메라 프로그램을 다시 시작합니다 (이전 파일은 백업)"; return; }
  cal.sure=false; $("calsave").textContent="저장 (파이에 적용)";
  $("calmsg").textContent="저장 중… (파이 다시 시작에 몇 초)"; $("calsave").disabled=true;
  try{ const r=await fetch("/api/slots",{method:"POST",headers:{"Content-Type":"application/json","X-Closet":"1"},body:JSON.stringify(b)});
    $("calmsg").textContent=(await r.json()).said; }catch(e){ $("calmsg").textContent="저장 실패: 이 PC 서버 연결"; }
  $("calsave").disabled=false; };
addEventListener("resize",()=>cal&&calDraw());
</script>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, kind="application/json", code=200, **head):
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Cache-Control", "no-store")
        for k, v in head.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:  # the page moved on before the answer went out
            pass

    def pi(self, url, kind):
        """one answer of the Pi passed on (with its X-Taken)"""
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return self.send(r.read(), kind, X_Taken=r.headers.get("X-Taken", "0"))
        except OSError:
            return self.send(b"", code=502)

    def do_POST(self):
        # X-Closet: a header no other site's page can send here without asking first (CORS), so only this page saves
        if self.path != "/api/slots" or self.headers.get("X-Closet") != "1":
            return self.send(b"", code=403)
        try:
            boxes = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            said = save_slots(boxes)
        except Exception as x:  # noqa: BLE001 - told on the page
            said = f"저장 실패: {type(x).__name__} {x}"
        print(time.strftime("%H:%M:%S"), "칸 저장:", said, flush=True)
        return self.send(json.dumps({"said": said}, ensure_ascii=False).encode())

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        if u.path == "/":
            return self.send(PAGE.encode(), "text/html; charset=utf-8")
        if u.path == "/api/dets":  # live.py's newest frame's boxes, polled fast
            d = tail(DETS, 1, 8192)
            return self.send(json.dumps(d[0] if d else None, ensure_ascii=False).encode())
        if u.path == "/api/state":
            return self.send(json.dumps({"events": tail(EVENTS, 60), "judging": judging(), **INSIDE},
                                        ensure_ascii=False).encode())
        if u.path == "/file":  # crops / snap photos under ClosetCam/doorcam*
            p = (CLOSET / q.get("path", [""])[0]).resolve()
            if not p.is_file() or not p.is_relative_to(CLOSET) or not p.relative_to(CLOSET).parts[0].startswith("doorcam"):
                return self.send(b"", code=404)
            return self.send(p.read_bytes(), "image/jpeg")
        if u.path == "/inside":
            return self.pi(NOW, "image/jpeg")
        if u.path == "/inside_look":
            return self.pi(LOOK, "application/json")
        if u.path == "/snap":
            return self.pi(SNAP + "&name=" + urllib.parse.quote(q.get("name", [""])[0]), "image/jpeg")
        if u.path == "/door":  # the Pi's MJPEG passed through (the page sees only localhost)
            try:
                r = urllib.request.urlopen(STREAM, timeout=10)
            except OSError:
                return self.send(b"", code=502)
            self.send_response(200); self.send_header("Content-Type", r.headers["Content-Type"]); self.end_headers()
            try:
                while (b := r.read(65536)):
                    self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                r.close()
            return
        self.send(b"", code=404)


INSIDE = {"incam": [], "incam_ok": False}


def relay():
    """thread: one connection to the Pi's LIVE, dialed again 1 s after it drops (2, 4 s if it keeps failing; a ping every
    5 s finds a dead hotspot link), each message passed on to every page connected on PAGE_WS. A page gets the newest of
    each kind, never a queue: a busy or hidden tab skips pictures instead of holding the others up"""
    from websockets.asyncio.client import connect
    from websockets.asyncio.server import serve
    from websockets.exceptions import ConnectionClosed, WebSocketException
    pages, on, kept = set(), {"pi": False}, {}  # kept: the last door state, inside picture and look, for a page that comes later

    def kind(m):
        return m[:1] if isinstance(m, bytes) else "p" if m.startswith('{"pi"') else "d" if m.startswith('{"door"') else "t"

    class Page:
        def __init__(self, ws):
            self.ws, self.newest, self.new = ws, {}, asyncio.Event()

        def put(self, m):
            self.newest[kind(m)] = m
            self.new.set()

        async def run(self):
            while True:
                await self.new.wait()
                self.new.clear()
                ready, self.newest = self.newest, {}
                for m in ready.values():
                    await self.ws.send(m)

    def say(m):
        if kind(m) in ("d", "t", b"I"):
            kept[kind(m)] = m
        for p in list(pages):
            p.put(m)

    async def page(ws):
        p = Page(ws)
        pages.add(p)
        p.put(json.dumps({"pi": on["pi"]}))
        for m in kept.values() if on["pi"] else ():
            p.put(m)
        try:
            await p.run()
        except ConnectionClosed:
            pass
        finally:
            pages.discard(p)

    async def pi():
        wait = 1
        while True:
            try:
                async with connect(LIVE, compression=None, max_size=2 ** 22, open_timeout=8, ping_interval=5, ping_timeout=5) as ws:
                    on["pi"], wait = True, 1
                    say(json.dumps({"pi": True}))
                    print(time.strftime("%H:%M:%S"), "파이 실시간 영상 연결", flush=True)
                    async for m in ws:
                        say(m)
            except (OSError, TimeoutError, WebSocketException) as x:
                if on["pi"]:
                    print(time.strftime("%H:%M:%S"), f"파이 실시간 영상 끊김({type(x).__name__}), 다시 연결", flush=True)
            kept.clear()
            if on["pi"]:
                on["pi"] = False
                say(json.dumps({"pi": False}))
            await asyncio.sleep(wait)
            wait = min(wait * 2, 4)

    async def main():
        async with serve(page, "127.0.0.1", PAGE_WS, compression=None):
            await pi()
    threading.Thread(target=lambda: asyncio.run(main()), daemon=True).start()


def poll_incam():
    """the Pi's hanger events from 6 h back, every 2 s"""
    while True:
        try:
            with urllib.request.urlopen(f"{INCAM}&after={time.time() - 6 * 3600}", timeout=5) as r:
                INSIDE.update(incam=json.load(r)["events"], incam_ok=True)
        except (OSError, ValueError, KeyError):
            INSIDE["incam_ok"] = False
        time.sleep(2)


if __name__ == "__main__":
    threading.Thread(target=poll_incam, daemon=True).start()
    relay()
    print("http://localhost:8095/", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8095), H).serve_forever()
