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
/** 시연용 문 카메라 사진 이름들(종류_색). 시연이 꺼져 있으면 빈 목록 */
export const fetchDemo=()=>hub('demo').then(data=>data.photos||[],()=>[]);
export const demoMove=move=>hub('demo',move);
/** 보관함의 옷이 실은 이미 등록된 이 옷이라고 알린다. 저장되면 true */
export const sayKnown=(garment,id)=>hub('known',{garment,id}).then(()=>true,()=>false);
/** 화면과 음성에 쓰는 칸 이름. 옷장 기록(LED·내부 카메라·DB)의 칸 번호와 반대라서 8번이 1번, 7번이 2번이다 */
export const slotName=slot=>`${9-Number(slot)}번 칸`;
/** 보관함에서만 뺀다(옷이 아닌 것을 잡았거나 같은 옷이 두 번). 빠졌으면 true */
export const dismiss=garment=>hub('dismiss',{garment}).then(()=>true,()=>false);
/** 보관함의 옷과 닮은 등록된 옷, 가장 닮은 것부터 */
export const alikeOf=(item,clothes)=>(item?.alike||[]).map(id=>clothes.find(known=>known.id===id)).filter(Boolean);
/** 옷장 문이 열렸는지('open'·'closed'). 파이가 연결돼 있지 않으면 null */
export const fetchDoor=()=>hub('door').then(data=>data.door??null,()=>null);
/** 지금부터 등록하는 옷이 보관함의 어느 옷인지(없으면 null) 알린다 */
export const startRegistering=garment=>hub('registering',{garment}).catch(()=>{});

const kindOf=item=>item.result==='확인필요'?'확인이 필요한 옷':'등록 안 된 옷';
const timeOf=text=>{const at=new Date(text);return isNaN(at)?'':`${at.getMonth()+1}월 ${at.getDate()}일 ${String(at.getHours()).padStart(2,'0')}:${String(at.getMinutes()).padStart(2,'0')}에 들어옴`;};
const Seen=({item})=>item.crop&&<img src={`/hub/unregistered/${item.garment}/photo`} alt="문 카메라가 본 모습" loading="lazy"/>;

/** 메일함처럼 쌓아 두고 사용자가 원할 때 답한다: 문 카메라 사진을 보고 이미 등록된 옷이면 고르고, 아니면 등록한다.
 *  옷이 나가거나 답하면 목록에서 저절로 빠진다. open: 등록된 옷 중에 고르는 중인 옷(U1) */
export function Inbox({strangers,clothes,titleOf,open,onOpen,onKnown,onRegister,busy,onOut,onDismiss}){
 if(!strangers)return <p role="alert">확인할 옷을 지금 불러올 수 없습니다.</p>;
 if(!strangers.length)return <div className="empty">확인할 옷이 없습니다.</div>;
 return <ol className="inbox">{strangers.map((item,index)=>{
  const alike=alikeOf(item,clothes),rest=clothes.filter(known=>!alike.includes(known));
  const choices=(list,numbered)=><div className="choices">{list.map((known,at)=><button key={known.id} onClick={()=>onKnown(item,known)}>{known.photo_url&&<img src={known.photo_url} alt="" loading="lazy" referrerPolicy="no-referrer"/>}<span>{numbered&&`${at+1}번 `}{titleOf(known)}</span></button>)}</div>;
  return <li key={item.garment}>{onDismiss&&<button className="dismiss" aria-label={`${index+1}번 옷 목록에서 빼기`} title="목록에서 빼기" onClick={()=>onDismiss(item.garment)}>✕</button>}<Seen item={item}/>
   <div><h3>{index+1}번. 이미 등록된 옷인가요?{item.demo&&<span className="demo-tag">시연</span>}</h3><div className="detail">{[kindOf(item),timeOf(item.since),item.slot?slotName(item.slot):'칸 확인 안 됨'].filter(Boolean).join(' · ')}</div></div>
   {open!==item.garment?<div className="answers"><button onClick={()=>onOpen(item.garment)}>네, 등록된 옷</button><button className="primary" onClick={()=>onRegister(item.garment)}>아니요, 등록하기</button>{item.demo&&<button disabled={busy} onClick={()=>onOut(item.garment)}>옷장에서 꺼내기</button>}</div>
   :<div className="picker"><strong>어느 옷인가요?</strong>{alike.length>0&&choices(alike,true)}{rest.length>0&&<details open={!alike.length}><summary>다른 등록된 옷 {rest.length}벌</summary>{choices(rest)}</details>}<button className="primary" onClick={()=>onRegister(item.garment)}>여기에 없어요, 등록하기</button></div>}
  </li>;})}</ol>;
}
/** 시연: 버튼을 누르면 옷이 들어온 것처럼 진행하고, 그때그때 일어나는 일을 적는다 */
export function DemoDoor({steps,busy,onIn}){
 return <section className="demo" aria-label="시연"><div><strong>시연</strong><span>문 카메라가 실제로 찍은 사진으로 옷이 드나드는 것처럼 해 봅니다. 판정 결과는 정해 둔 것이고, 진짜 기록과 DB는 바뀌지 않습니다. 단, 등록까지 마치면 DB에 실제로 저장됩니다.</span></div>
  <div className="answers"><button className="primary" disabled={busy} onClick={()=>onIn(false)}>미등록 옷 넣기</button><button disabled={busy} onClick={()=>onIn(true)}>확인필요 옷 넣기</button></div>
  {steps.length>0&&<ol aria-live="polite">{steps.map((step,index)=><li key={index}><time>{step.at}</time>{step.text}</li>)}</ol>}</section>;
}
/** 1~8번 칸에 지금 걸린 옷. storage_location 이 칸 번호인 등록된 옷과, 내부 카메라가 짝지은 미등록 옷.
 *  기록의 8번 칸부터 놓아서, 화면에는 1번 칸부터 차례로 보인다(slotName) */
const RAIL=[8,7,6,5,4,3,2,1];
export function ClosetMap({clothes,strangers,titleOf,onCheck}){
 return <ol className="rail">{RAIL.map(slot=>{
  const items=clothes.filter(item=>item.storage_location===String(slot)),unknown=strangers?.filter(item=>item.slot===slot)||[];
  return <li key={slot} data-empty={!items.length&&!unknown.length}><span className="slot">{slotName(slot)}</span>
   {items.map(item=><React.Fragment key={item.id}>{item.photo_url&&<img src={item.photo_url} alt="" referrerPolicy="no-referrer"/>}<strong>{titleOf(item)}</strong></React.Fragment>)}
   {unknown.map(item=><React.Fragment key={item.garment}><Seen item={item}/><strong>{kindOf(item)}</strong><button onClick={onCheck}>확인하기</button></React.Fragment>)}
   {!items.length&&!unknown.length&&<em>비어 있음</em>}</li>;})}</ol>;
}

// 문에는 잠금장치가 없어서 말과 글로 안내한다. DB 에서 다시 읽어 저장이 확인된 뒤에만 '열어도 됩니다'
const STEPS={
 ready:'등록이 끝날 때까지 옷장 문은 닫아 두세요.',
 shooting:'등록 중입니다. 옷장 문은 아직 열지 마세요.',
 unchecked:'저장됐는지 확인하는 중입니다. 옷장 문은 아직 열지 마세요.',
 saved:'DB에 저장된 것을 확인했습니다. 이제 문을 열고 옷을 걸어 주세요.',
 failed:'DB에 저장되지 않았습니다. 문을 열지 말고 다시 등록해 주세요.',
 offline:'등록 서버가 꺼져 있습니다. 옷장 컴퓨터를 확인해 주세요.',
};
const EARLY='문이 열려 있습니다. 저장이 확인될 때까지 닫아 주세요.';
// 끝내기를 눌렀을 때: 저장이 확인될 때까지 기다리고, 저장되지 않았으면 넘어가지 않는다
const WAIT='저장을 확인하는 중입니다. 확인되면 다음 화면으로 넘어갈게요. 옷장 문은 아직 열지 마세요.';
const STAY='저장되지 않아 넘어가지 않았습니다. 옷장에 넣기 전에 다음 옷 등록을 눌러 다시 등록해 주세요.';
// 분석·저장 중에 화면을 떠나도 서버는 끝까지 저장한다. 그동안은 다른 메뉴로 못 가게 하되, 서버가 멈춰도 갇히지 않게 이 시간 뒤에는 푼다
export const LOCK_LIMIT=90000; // ms
/** hj 등록 화면(/register)을 그대로 넣고, 안내 문구가 바뀔 때마다 onGuide 로 넘겨 읽어 준다.
 *  target: 보관함의 어느 옷을 등록하는지. control.current(단추 이름들) 은 그중 보이는 단추를 눌러 준다(말로 진행)
 *  onFinish: 등록 화면의 끝내기를 누르고 저장이 확인됐을 때. onLock(true/false): 분석·저장 확인 중인지 */
export function Register({target,onGuide,control,onFinish,onLock}){
 const [phase,setPhase]=useState('ready'),[door,setDoor]=useState(null),[working,setWorking]=useState(false),[leaving,setLeaving]=useState(false);
 const frame=useRef(null),guide=useRef(onGuide),watcher=useRef(null),finish=useRef(onFinish),lock=useRef(onLock);
 guide.current=onGuide;finish.current=onFinish;lock.current=onLock;
 const early=door==='open'&&['shooting','unchecked','failed'].includes(phase);
 useEffect(()=>()=>{watcher.current?.disconnect();control.current=null;lock.current?.(false);},[control]);
 useEffect(()=>{
  const heard=event=>{if(event.origin===window.location.origin&&event.source===frame.current?.contentWindow&&event.data?.type==='fitmate:finish')setLeaving(true);};
  window.addEventListener('message',heard);return ()=>window.removeEventListener('message',heard);
 },[]);
 useEffect(()=>{
  if(!leaving)return;
  if(phase==='saved')finish.current?.();
  else if(phase==='failed')guide.current(STAY);
  else if(phase!=='unchecked')setLeaving(false); // 다음 옷 등록을 눌렀다
 },[leaving,phase]);
 useEffect(()=>{
  const busy=working||phase==='unchecked';lock.current?.(busy);
  if(!busy)return;
  const timer=setTimeout(()=>lock.current?.(false),LOCK_LIMIT);return ()=>clearTimeout(timer);
 },[working,phase]);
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
  const shown=id=>at(id)&&!at(id).closest('[hidden]');
  control.current=ids=>{const id=ids.find(shown);if(!id||at(id).disabled)return false;at(id).click();return true;};
  let last='',screen='home';
  watcher.current?.disconnect();
  watcher.current=new MutationObserver(()=>{
   const now=shown('result')?'result':shown('guide-bar')?'shoot':'home';
   if(now!==screen){screen=now;setPhase({result:'unchecked',shoot:'shooting',home:'ready'}[now]);}
   setWorking(now==='shoot'&&!!shown('busy'));
   const text=now==='shoot'?at(shown('busy')?'busy-text':'message').textContent:'';
   if(text!==last){last=text;if(text)guide.current(text);}
  });
  watcher.current.observe(page.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['hidden']});
 }
 return <><p className="door" role="status" data-state={early?'early':phase}>{early?EARLY:leaving&&phase==='unchecked'?WAIT:leaving&&phase==='failed'?STAY:phase==='ready'&&target?'그 옷을 옷장에서 꺼내고, 문을 닫은 뒤 시작해 주세요.':STEPS[phase]}</p>
  <iframe ref={frame} className="register" src="/register" title="옷 등록" allow="camera" onLoad={ready}/></>;
}
