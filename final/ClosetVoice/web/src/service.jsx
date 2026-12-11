import React, {useEffect, useRef, useState} from 'react';

async function hub(path,body){
 const response=await fetch(`/hub/${path}`,body&&{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(!response.ok)throw new Error(`hub ${response.status}`);
 return response.json();
}
/** 확인할 옷 보관함(hub.py). 허브가 꺼져 있으면 null: 화면에 모른다고 표시한다 */
export const fetchStrangers=()=>hub('unregistered').then(data=>data.clothes,()=>null);
/** 고른 옷의 칸에 불을 켠다. 켜졌으면 true */
export const lightUp=async slots=>slots.length>0&&hub('led',{slots}).then(()=>true,()=>false);
/** 실제 옷장을 보고 있으면 true, 앱이 만든 옷장이면 false, 모르면 null */
export const isReal=()=>hub('closet').then(()=>true,error=>error.message==='hub 404'?false:null);
/** 시연용 문 카메라 사진 이름들(종류_색). 시연이 꺼져 있으면 빈 목록 */
export const fetchDemo=()=>hub('demo').then(data=>data.photos||[],()=>[]);
export const demoMove=move=>hub('demo',move);
/** 보관함의 옷이 실은 이미 등록된 이 옷이라고 알린다. 저장되면 true */
export const sayKnown=(garment,id)=>hub('known',{garment,id}).then(()=>true,()=>false);
/** 보관함의 옷과 닮은 등록된 옷, 가장 닮은 것부터 */
export const alikeOf=(item,clothes)=>(item?.alike||[]).map(id=>clothes.find(known=>known.id===id)).filter(Boolean);
/** 지금부터 등록하는 옷이 보관함의 어느 옷인지(없으면 null) 알린다 */
export const startRegistering=garment=>hub('registering',{garment}).catch(()=>{});

const kindOf=item=>item.result==='확인필요'?'확인이 필요한 옷':'등록 안 된 옷';
const timeOf=text=>{const at=new Date(text);return isNaN(at)?'':`${at.getMonth()+1}월 ${at.getDate()}일 ${String(at.getHours()).padStart(2,'0')}:${String(at.getMinutes()).padStart(2,'0')}에 들어옴`;};
const Seen=({item})=>item.crop&&<img src={`/hub/unregistered/${item.garment}/photo`} alt="문 카메라가 본 모습" loading="lazy"/>;

/** 메일함처럼 쌓아 두고 사용자가 원할 때 답한다: 문 카메라 사진을 보고 이미 등록된 옷이면 고르고, 아니면 등록한다.
 *  옷이 나가거나 답하면 목록에서 저절로 빠진다. open: 등록된 옷 중에 고르는 중인 옷(U1) */
export function Inbox({strangers,clothes,titleOf,open,onOpen,onKnown,onRegister,busy,onOut}){
 if(!strangers)return <p role="alert">확인할 옷을 지금 불러올 수 없어요.</p>;
 if(!strangers.length)return <div className="empty">확인할 옷이 없어요.</div>;
 return <ol className="inbox">{strangers.map((item,index)=>{
  const alike=alikeOf(item,clothes),rest=clothes.filter(known=>!alike.includes(known));
  const choices=(list,numbered)=><div className="choices">{list.map((known,at)=><button key={known.id} onClick={()=>onKnown(item,known)}>{known.photo_url&&<img src={known.photo_url} alt="" loading="lazy" referrerPolicy="no-referrer"/>}<span>{numbered&&`${at+1}번 `}{titleOf(known)}</span></button>)}</div>;
  return <li key={item.garment}><Seen item={item}/>
   <div><h3>{index+1}번 옷, 등록한 옷인가요?{item.demo&&<span className="demo-tag">시연</span>}</h3><div className="detail">{[kindOf(item),timeOf(item.since),item.slot?`${item.slot}번 칸`:'칸 확인 안 됨'].filter(Boolean).join(' · ')}</div></div>
   {open!==item.garment?<div className="answers"><button onClick={()=>onRegister(item.garment)}>새 옷이에요</button><button className="primary" onClick={()=>onOpen(item.garment)}>등록한 옷이에요</button>{item.demo&&<button disabled={busy} onClick={()=>onOut(item.garment)}>옷장에서 꺼내기</button>}</div>
   :<div className="picker"><strong>어느 옷인가요?</strong>{alike.length>0&&choices(alike,true)}{rest.length>0&&<details open={!alike.length}><summary>다른 옷 {rest.length}벌 보기</summary>{choices(rest)}</details>}<button className="primary" onClick={()=>onRegister(item.garment)}>여기에 없어요</button></div>}
  </li>;})}</ol>;
}
/** 시연: 버튼을 누르면 옷이 들어온 것처럼 진행하고, 그때그때 일어나는 일을 적는다 */
export function DemoDoor({steps,busy,onIn}){
 return <section className="demo" aria-label="시연"><div><strong>시연</strong><span>문 카메라가 찍은 사진으로 옷이 드나드는 것처럼 해 봐요. 판정 결과는 정해 둔 것이고 실제 기록은 바뀌지 않아요. 단, 등록까지 마치면 DB에 저장돼요.</span></div>
  <div className="answers"><button className="primary" disabled={busy} onClick={()=>onIn(false)}>미등록 옷 넣기</button><button disabled={busy} onClick={()=>onIn(true)}>확인필요 옷 넣기</button></div>
  {steps.length>0&&<ol aria-live="polite">{steps.map((step,index)=><li key={index}><time>{step.at}</time>{step.text}</li>)}</ol>}</section>;
}
/** lit: 불이 켜진(고른 옷이 있는) 칸들. 1~8번 칸에 지금 걸린 옷. storage_location 이 칸 번호인 등록된 옷과, 내부 카메라가 짝지은 미등록 옷 */
export function ClosetMap({clothes,strangers,titleOf,onCheck,lit=[]}){
 return <ol className="rail">{[1,2,3,4,5,6,7,8].map(slot=>{
  const items=clothes.filter(item=>item.storage_location===String(slot)),unknown=strangers?.filter(item=>item.slot===slot)||[];
  return <li key={slot} data-empty={!items.length&&!unknown.length} data-lit={lit.includes(slot)||undefined}><span className="slot">{slot}번 칸</span>
   {items.map(item=><React.Fragment key={item.id}>{item.photo_url&&<img src={item.photo_url} alt="" referrerPolicy="no-referrer"/>}<strong>{titleOf(item)}</strong></React.Fragment>)}
   {unknown.map(item=><React.Fragment key={item.garment}><Seen item={item}/><strong>{kindOf(item)}</strong><button onClick={onCheck}>확인하기</button></React.Fragment>)}
   {!items.length&&!unknown.length&&<em>비었어요</em>}</li>;})}</ol>;
}

// 문에는 잠금장치가 없어서 말과 글로 안내한다. DB 에서 다시 읽어 저장이 확인된 뒤에만 '열어도 됩니다'
const STEPS={
 ready:'등록이 끝날 때까지 옷장 문은 닫아 두세요.',
 shooting:'등록하고 있어요. 옷장 문은 아직 열지 마세요.',
 unchecked:'저장됐는지 확인하는 중이에요. 옷장 문은 아직 열지 마세요.',
 saved:'저장된 것을 확인했어요. 이제 문을 열고 옷을 걸어 주세요.',
 failed:'저장되지 않았어요. 문을 열지 말고 다시 등록해 주세요.',
 offline:'등록 서버가 꺼져 있어요. 옷장 컴퓨터를 확인해 주세요.',
};
// hj 등록 화면의 색만 이 사이트에 맞춘다(그 화면의 코드는 고치지 않는다). 촬영 중에는 영상이 잘 보이게 어두운 바탕 그대로 둔다
const SKIN=`:root{--denim:#191f28;--deep:#191f28;--cotton:#fff;--mist:#b0b8c1}
html,body{font-family:"Toss Product Sans",Pretendard,"Noto Sans KR","Malgun Gothic",sans-serif}
button{background:#2272eb;color:#fff;border-radius:16px;font-weight:600}button.quiet{border-radius:12px}
#home{background:#fff;color:#191f28;--mist:#6b7684;--chalk:#4e5968;--tape:#2272eb}#home h1{font-weight:700}.wordmark{display:none}@media(max-width:600px){.home-art{display:none}#home h1{font-size:3.2rem}}
.how li::before{border:0;background:#e8f3ff;color:#2272eb}#guide-bar{background:#191f28e0}#steps .now b{color:#191f28}
.tag{outline:0;border-radius:24px;padding-top:2.2rem}.tag::before{display:none}#result-photos img{background:#f2f4f6;border:0;border-radius:16px}`;
const EARLY='문이 열려 있어요. 저장이 확인될 때까지 닫아 주세요.';
/** hj 등록 화면(/register)을 그대로 넣고, 안내 문구가 바뀔 때마다 onGuide 로 넘겨 읽어 준다.
 *  target: 보관함의 어느 옷을 등록하는지. control.current(단추 이름들) 은 그중 보이는 단추를 눌러 준다(말로 진행) */
export function Register({target,onGuide,control}){
 const [phase,setPhase]=useState('ready'),[door,setDoor]=useState(null);
 const frame=useRef(null),guide=useRef(onGuide),watcher=useRef(null);guide.current=onGuide;
 const early=door==='open'&&['shooting','unchecked','failed'].includes(phase);
 useEffect(()=>()=>{watcher.current?.disconnect();control.current=null;},[control]);
 useEffect(()=>{const timer=setInterval(()=>hub('door').then(data=>setDoor(data.door),()=>setDoor(null)),1000);return ()=>clearInterval(timer);},[]);
 useEffect(()=>{if(early)guide.current(EARLY);},[early]);
 useEffect(()=>{
  if(['saved','failed'].includes(phase))guide.current(STEPS[phase]);
  if(phase!=='unchecked')return;
  let timer,gone=false;
  const look=()=>hub('registration').then(data=>data.state,()=>'unchecked').then(state=>{
   if(gone)return;
   if(state==='unchecked')timer=setTimeout(look,3000);else setPhase(state==='saved'?'saved':'failed');
  });
  look();return ()=>{gone=true;clearTimeout(timer);};
 },[phase]);
 function ready(){
  const page=frame.current?.contentDocument,at=id=>page?.getElementById(id);
  if(!at('start')){setPhase('offline');return;}
  page.head.append(Object.assign(page.createElement('style'),{textContent:SKIN}));
  const shown=id=>at(id)&&!at(id).closest('[hidden]');
  control.current=ids=>{const id=ids.find(shown);if(!id||at(id).disabled)return false;at(id).click();return true;};
  let last='',screen='home';
  watcher.current?.disconnect();
  watcher.current=new MutationObserver(()=>{
   const now=shown('result')?'result':shown('guide-bar')?'shoot':'home';
   if(now!==screen){screen=now;setPhase({result:'unchecked',shoot:'shooting',home:'ready'}[now]);}
   const text=now==='shoot'?at(shown('busy')?'busy-text':'message').textContent:'';
   if(text!==last){last=text;if(text)guide.current(text);}
  });
  watcher.current.observe(page.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['hidden']});
 }
 return <><p className="door" role="status" data-state={early?'early':phase}>{early?EARLY:phase==='ready'&&target?'그 옷을 옷장에서 꺼내고, 문을 닫은 뒤 시작해 주세요.':STEPS[phase]}</p>
  <iframe ref={frame} className="register" src="/register" title="옷 등록" allow="camera" onLoad={ready}/></>;
}
