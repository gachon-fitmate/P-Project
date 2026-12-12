import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {readOutfitResponse} from './api';
import {useVoice} from './useVoice';
import {quick} from './voice';
import {alikeOf,ClosetMap,DemoDoor,demoMove,dismiss,fetchDemo,fetchStrangers,Inbox,lightUp,Register,sayKnown,slotName,startRegistering} from './service';
import {Standby,useStandby} from './standby';
import './style.css';
import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css';
import './ios.css'; // iOS 느낌 테마. 이 줄을 빼면 원래 모양

const labels={top:'상의',bottom:'하의',outer:'외투',recommend:'추천 받기',register:'옷 등록',closet:'옷장 칸',inbox:'확인할 옷'},categories=['top','bottom','outer'];
// 추천은 웹 화면(frontend)과 같은 방식: 완성된 코디 몇 벌, 다른 코디 다시 받기, 옷 빼기·넣기, 날씨 카드.
// 유사도는 순서를 정하는 데만 쓰고 사용자에게 보이지 않는다
const stages={review:'코디 요청 확인',weather:'날씨 조회',plan:'코디 생성',combine:'코디 조합'};
const statusLabels={pending:'대기',running:'진행 중…',retrying:'재시도 중…',completed:'완료',reused:'완료 (앞 결과 사용)',error:'실패',stopped:'중단'};
const statusIcons={completed:'✓',reused:'✓',running:'●',retrying:'↻'};
const MAX_RETRIES=3; // 같은 조건으로 '다른 코디 추천받기'를 할 수 있는 횟수 (서버의 MAX_RETRIES와 같다)
const MAX_SELECTED=2; // 기준으로 고를 수 있는 옷 수 (서버의 MAX_SELECTED와 같다). 종류마다 한 벌
// 서버는 재시도를 running 과 retry 횟수로, 다시 받기에서 앞 결과를 다시 쓴 단계는 completed 와 reused 로 알린다
const progressStatus=event=>event.status==='running'&&event.retry?'retrying':event.status==='completed'&&event.reused?'reused':event.status;
const inOrder=items=>[...items].sort((a,b)=>categories.indexOf(a.category)-categories.indexOf(b.category));
// storage_location: 칸 번호면 옷장 안, 비어 있으면 옷장 밖
const placeOf=location=>location?slotName(location):'옷장 밖';
// DB 이름은 top-06 같은 코드라서 화면과 음성에는 '베이지 스웨터'처럼 부른다. 분석 전이라 색·종류가 없으면 '상의'
const titleOf=item=>item.clothing_type?[item.color,item.clothing_type].filter(Boolean).join(' '):/^(top|bottom|outer)-/.test(item.name||'')?labels[item.category]:item.name||'이름 없는 옷';
const topic=word=>word+((word.charCodeAt(word.length-1)-0xAC00)%28>0?'은':'는');
const outfitTitle=outfit=>inOrder(outfit.items).map(titleOf).join(' + ');
const degrees=value=>`${Math.round(value*10)/10}°C`;
function Weather({weather}){ // 추천에 쓴 날씨. 요청에 날짜·시간대가 있으면 그 시점의 예보다
 const when=weather.target_label?`${weather.target_label} 예보`:'현재 날씨';
 return <section className="weather" aria-label="날씨"><span className="eyebrow">날씨 · {weather.location_name||'국내'} · {when}</span>
  <p><strong>{degrees(weather.temperature_c)}</strong>{weather.feels_like_c!=null&&<span> · 체감 {degrees(weather.feels_like_c)}</span>}{weather.conditions&&<span> · {weather.conditions}</span>}</p></section>;
}
const whereIs=item=>`${topic(titleOf(item))} ${item.storage_location?`${slotName(item.storage_location)}에 있어요.`:'옷장 밖에 있어요.'}`;
async function fetchClothes(signal){const response=await fetch('/api/clothes',{signal});const data=await response.json();if(!response.ok)throw new Error(data.error||'옷장을 불러오지 못했습니다.');return data.clothes;}
function Photo({item}){
 const [failed,setFailed]=useState(false);
 useEffect(()=>setFailed(false),[item.photo_url]);
 return item.photo_url&&!failed?<img src={item.photo_url} alt={titleOf(item)} loading="lazy" referrerPolicy="no-referrer" onError={()=>setFailed(true)}/>:<span>{failed?'새로고침하면 사진이 다시 보여요':'사진 없음'}</span>;
}
// DB 이름(top-1210-01 같은 코드)은 사용자에게 보이지 않는다. 종류를 모를 때만 색을 덧붙인다
const extraOf=item=>[item.clothing_type?null:item.color,item.material].filter(Boolean).join(' · ');
function Card({item,selected,onSelect,busy,locked=null,number,place,actions=null}){ // locked: 지금 고를 수 없는 이유
 return <article className={'card'+(selected?' selected':'')+(locked?' locked':'')}>
  {onSelect?<button className="image" disabled={busy||Boolean(locked)} title={locked||undefined} aria-label={`${titleOf(item)} ${selected?'선택 취소':'선택'}`} aria-pressed={selected} onClick={()=>onSelect(item)}><Photo item={item}/></button>:<div className="image"><Photo item={item}/></div>}
  <div className="info"><span className="eyebrow">{labels[item.category]}</span><h3>{number&&`${number}번 `}{titleOf(item)}</h3>
   {extraOf(item)&&<div className="detail">{extraOf(item)}</div>}
   {selected&&<div className="badge">선택한 옷</div>}
   {(place||'storage_location' in item)&&<div className={place?'place':'detail'}>{place||placeOf(item.storage_location)}</div>}
   {actions}
  </div>
 </article>;
}
// 별점은 추천 서버에 저장하는 곳이 생기면 켠다(VITE_RATING=on)
const RATING=import.meta.env.VITE_RATING==='on';
function Rating({outfit}){
 const [stars,setStars]=useState(0),[state,setState]=useState('');
 async function send(selected){
  setState('saving');
  try{
   const response=await fetch('/api/feedback',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({outfit_id:outfit,rating:stars||null,selected})});
   setState(response.ok?'saved':'failed');
  }catch{setState('failed');}
 }
 return <div className="rating"><span>이 코디는 어땠나요?</span>
  <div role="radiogroup" aria-label="별점">{[1,2,3,4,5].map(n=><button key={n} role="radio" aria-checked={stars===n} aria-label={`${n}점`} className={n<=stars?'on':''} disabled={state==='saving'||state==='saved'} onClick={()=>setStars(n)}>★</button>)}</div>
  <button className="primary" disabled={state==='saving'||state==='saved'} onClick={()=>send(true)}>이 코디로 입을게요</button>
  {state==='saved'&&<p role="status">고마워요. 다음 추천에 반영할게요.</p>}{state==='failed'&&<p role="alert">지금은 평가를 저장할 수 없어요.</p>}
 </div>;
}
const phases={off:'꺼짐',idle:'"헤이 핏메이트"라고 불러 주세요',listening:'듣고 있어요',busy:'생각하고 있어요',speaking:'대답하고 있어요',live:'대화하고 있어요'};
function VoiceBar({voice}){
 const {supported,phase,heard,reply,problem,realtime,start,stop,talk,choose}=voice;
 return <section className="voice" data-phase={phase} aria-label="음성 명령">
  <button className="orb" aria-label="말하기" disabled={!supported||['off','listening','live'].includes(phase)} onClick={talk}/>
  <div className="voice-text"><strong>{supported?phases[phase]:'이 브라우저에서는 마이크를 쓸 수 없습니다. 크롬에서 https 주소로 열어 주세요.'}</strong>
   {heard&&phase!=='off'&&<p className="heard">{heard}</p>}{reply&&<p className="reply">{reply}</p>}{problem&&<p role="alert">{problem}</p>}</div>
  {supported&&realtime!==null&&<label className="realtime"><input type="checkbox" checked={realtime} onChange={event=>choose(event.target.checked)}/> 실시간 대화</label>}
  {supported&&(phase==='off'?<button className="primary" onClick={()=>start()}>음성 켜기</button>:<button onClick={stop}>음성 끄기</button>)}
 </section>;
}
export function App(){
 const [view,setView]=useState('top'),[clothes,setClothes]=useState([]),[page,setPage]=useState(0);
 const [loading,setLoading]=useState(true),[loadError,setLoadError]=useState(''),[reload,setReload]=useState(0);
 // selected: 기준으로 고른 옷(최대 2벌, 종류마다 한 벌). contextId: 서버가 보관한 앞 단계 결과의 열쇠, 다른 코디 받기에만 보낸다
 const [selected,setSelected]=useState([]),[contextId,setContextId]=useState(null),[location,setLocation]=useState('서울'),[query,setQuery]=useState('');
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[progress,setProgress]=useState(null),[result,setResult]=useState(null);
 const [chosen,setChosen]=useState(null),[places,setPlaces]=useState(null); // 고른 코디의 번호(0부터), 그 옷들의 칸 번호(고른 뒤 새로 조회)
 // attempts: 같은 조건으로 받아 본 추천들 {plan, outfits:[[옷 id…]…]}. 다시 받을 때 서버에 함께 보낸다
 const [attempts,setAttempts]=useState([]),[lastRequest,setLastRequest]=useState(null);
 const [excluded,setExcluded]=useState([]); // '이 옷 빼기'로 고른 옷 {id,title}. 추천 후보에서 뺀다
 const queryRef=useRef(null),requestRef=useRef(null),needsFocus=useRef(false);
 useEffect(()=>{if(!busy&&needsFocus.current){queryRef.current?.focus();needsFocus.current=false;}},[busy]);
 useEffect(()=>{const controller=new AbortController();setLoading(true);setLoadError('');
  fetchClothes(controller.signal).then(data=>{setClothes(data);setPage(0);}).catch(error=>{if(error.name!=='AbortError')setLoadError(error.message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
  return ()=>controller.abort();
 },[reload]);
 useEffect(()=>()=>requestRef.current?.abort(),[]);
 const [strangers,setStrangers]=useState([]),[lit,setLit]=useState(false),[target,setTarget]=useState(null),[asked,setAsked]=useState(null),[open,setOpen]=useState(null),[note,setNote]=useState(''),register=useRef(null);
 const lockRef=useRef(false),[locked,setLocked]=useState(false); // 등록을 분석·저장 확인하는 중이라 다른 메뉴로 못 감
 const lockTo=on=>{lockRef.current=on;setLocked(on);};
 function navigate(key){if(view==='register'&&key!=='register'&&lockRef.current)return;if(key==='register'){openRegister(null);return;}if(view==='register'&&key!=='register')setReload(n=>n+1);setView(key);setPage(0);} // 등록하고 나오면 새 옷이 보이게 다시 불러온다
 /** garment: 보관함의 어느 옷을 등록하는지(U1). 메뉴로 열면 null: 새로 산 옷 */
 function openRegister(garment){if(garment?.startsWith('D'))tellStep(`사용자: ${garment} 은 새 옷. 등록 화면으로 갑니다. DB 저장이 확인되면 목록에서 빠집니다.`);startRegistering(garment);setTarget(garment);setView('register');}
 // 미등록 옷은 팝업을 띄우지 않고 메뉴의 숫자로만 알린다
 useEffect(()=>{const look=()=>fetchStrangers().then(setStrangers);look();const timer=setInterval(look,10000);return ()=>clearInterval(timer);},[]);
 // 시연: 진짜 문 카메라 사진으로 미등록 옷이 들어오고 나가는 과정을 한 단계씩 보여 준다
 const [demo,setDemo]=useState([]),[steps,setSteps]=useState([]),[moving,setMoving]=useState(false),shown=useRef(0);
 useEffect(()=>{fetchDemo().then(setDemo);},[]);
 const tellStep=text=>setSteps(old=>[...old,{at:new Date().toLocaleTimeString('en-GB'),text}].slice(-5));
 const pause=()=>new Promise(resolve=>setTimeout(resolve,900));
 async function demoIn(unsure){
  setMoving(true);
  try{
   const photo=demo[shown.current++%demo.length],[category,color]=photo.split('_');
   const used=[...clothes.map(item=>Number(item.storage_location)),...(strangers||[]).map(item=>item.slot)],slot=[1,2,3,4,5,6,7,8].find(one=>!used.includes(one))||null;
   const alike=clothes.filter(item=>item.category===category).sort((a,b)=>(b.color||'').includes(color)-(a.color||'').includes(color)).slice(0,3);
   tellStep('문 카메라: 옷이 들어갔습니다. 등록된 옷들과 비교합니다.');await pause();
   tellStep(unsure?`판정: 확인필요. ${titleOf(alike[0])}와 비슷하지만 확실하지 않습니다.`:'판정: 미등록. 닮은 등록된 옷이 없습니다.');await pause();
   tellStep(slot?`안쪽 카메라: ${slotName(slot)}에 옷이 걸렸습니다.`:'안쪽 카메라: 빈 칸이 없어 칸은 모릅니다.');await pause();
   const {garment}=await demoMove({photo,unsure,slot,alike:unsure?alike.map(item=>item.id):[]});
   setStrangers(await fetchStrangers());tellStep(`확인할 옷에 쌓였습니다(${garment}). 팝업 없이 메뉴의 숫자만 올라갑니다.`);
  }catch{tellStep('시연 옷을 넣지 못했습니다.');}finally{setMoving(false);}
 }
 async function demoOut(garment){
  setMoving(true);
  try{
   tellStep(`문 카메라: ${garment} 옷이 나갔습니다.`);await pause();
   await demoMove({garment});setStrangers(await fetchStrangers());tellStep(`${garment} 은 목록에서 빠졌고 더는 추적하지 않습니다.`);
  }catch{tellStep('시연 옷을 빼지 못했습니다.');}finally{setMoving(false);}
 }
 /** 보관함에서 n번째 옷을 묻는 말. 답은 '응', '아니', '1번 등록된 옷이야' */
 function askKnown(list,index=0){setAsked(list[index].garment);setOpen(null);return `${index+1}번 옷은 이미 등록된 옷인가요? 등록된 옷이야, 또는 새 옷이야라고 말씀해 주세요.`;}
 /** 어느 등록된 옷인지 고르게 한다. 닮은 옷이 앞에 번호로 나온다 */
 function openKnown(item){
  setAsked(item.garment);setOpen(item.garment);setNote('');
  const alike=alikeOf(item,clothes);
  return alike.length?`어느 옷인가요? ${alike.map((known,index)=>`${index+1}번 ${titleOf(known)}`).join(', ')}. 없으면 없어라고 말씀해 주세요.`:'어느 옷인지 화면에서 골라 주세요. 없으면 없어라고 말씀해 주세요.';
 }
 async function settle(item,known){
  const done=await sayKnown(item.garment,known.id),list=await fetchStrangers();
  setStrangers(list);setOpen(null);setAsked(null);
  if(done&&item.demo)tellStep(`사용자: 이미 등록된 ${titleOf(known)}. 진짜 옷이라면 문 카메라 기록과 DB 위치${item.slot?`(${slotName(item.slot)})`:''}가 이 옷으로 바뀝니다. 시연이라 DB 는 그대로입니다.`);
  const text=done?`${titleOf(known)}, 이미 등록된 옷으로 바로잡을게요.`:'바로잡지 못했어요. 옷이 나갔는지 확인해 주세요.';
  setNote(text);return text+(done&&list?.length?` ${askKnown(list)}`:'');
 }
 /** 보관함에서 뺀다. 문 카메라 기록과 DB 는 그대로 */
 async function drop(garment){
  const done=await dismiss(garment);
  if(open===garment)setOpen(null);
  if(asked===garment)setAsked(null);
  setNote(done?'':'목록에서 빼지 못했어요. 옷이 이미 나갔을 수 있어요.');
  setStrangers(await fetchStrangers());
 }
 /** 옷장 칸 화면의 내용을 새로 받는다. 문 카메라가 기록한 입출고가 여기로 들어온다 */
 async function refreshCloset(){const [data,unknown]=await Promise.all([fetchClothes(),fetchStrangers()]);setClothes(data);setStrangers(unknown);return {data,unknown};}
 // 문 카메라가 입출고·칸을 DB 에 쓰면 허브가 웹소켓으로 바로 알린다(/ws/closet). 기록과 DB 쓰기 순서가 경우마다 달라
 // 2초 뒤 한 번 더 받는다. 끊기면 3초 뒤 다시 붙는다. 이 컴포넌트의 location 은 날씨 지역이라 주소는 window.location 으로 본다.
 // 붙지 못해도 화면은 그대로(10초마다 다시 받기가 있다)
 useEffect(()=>{let socket,again,done=false;const timers=[];
  const open=()=>{try{socket=new WebSocket(`${window.location.protocol==='https:'?'wss':'ws'}://${window.location.host}/ws/closet`);}catch{again=setTimeout(open,3000);return;}
   socket.onmessage=event=>{if(event.data!=='changed')return;const look=()=>refreshCloset().then(()=>setLoadError(''),()=>{});look();timers.push(setTimeout(look,2000));};
   socket.onclose=()=>{if(!done)again=setTimeout(open,3000);};};
  open();return ()=>{done=true;clearTimeout(again);timers.forEach(clearTimeout);socket?.close();};},[]);
 useEffect(()=>{if(view!=='closet')return;const look=()=>refreshCloset().then(()=>setLoadError(''),error=>setLoadError(error.message));look();const timer=setInterval(look,10000);return ()=>clearInterval(timer);},[view]);
 const isSelected=item=>selected.some(entry=>entry.id===item.id);
 // 고를 수 없는 이유. 이미 고른 옷은 다시 눌러 취소할 수 있어 막지 않는다
 const lockReason=item=>isSelected(item)?null:selected.some(entry=>entry.category===item.category)?`${labels[item.category]}는 이미 한 벌을 골랐어요. 고른 옷을 다시 누르면 취소돼요.`:selected.length>=MAX_SELECTED?`최대 ${MAX_SELECTED}벌까지 고를 수 있어요. 고른 옷을 다시 누르면 취소돼요.`:null;
 /** 옷을 누르면 고르고, 고른 옷을 다시 누르면 취소한다. null: 모두 해제 */
 function select(item){
  if(busy||(item&&lockReason(item)))return;
  setSelected(item===null?[]:isSelected(item)?selected.filter(entry=>entry.id!==item.id):[...selected,item]);
  if(item)setExcluded(list=>list.filter(entry=>entry.id!==item.id));
  setResult(null);setProgress(null);setMessage('');setAttempts([]);
 }
 const conditions=text=>({query:text.trim(),location:location.trim(),selected_clothing_ids:selected.map(entry=>entry.id),excluded_clothing_ids:excluded.map(entry=>entry.id)});
 function submit(event){event.preventDefault();if(busy)return;request(conditions(query));}
 function toggleExclude(item){if(busy)return;setExcluded(list=>list.some(entry=>entry.id===item.id)?list.filter(entry=>entry.id!==item.id):[...list,{id:item.id,title:titleOf(item)}]);setSelected(list=>list.filter(entry=>entry.id!==item.id));}
 function pin(item){if(busy||isSelected(item)||lockReason(item))return;setSelected(list=>[...list,item]);setExcluded(list=>list.filter(entry=>entry.id!==item.id));}
 /** 추천 결과를 돌려준다. 실패하면 {error}. previous: 같은 조건으로 앞서 받은 추천(다른 코디 추천받기) */
 async function request(conds,previous=[]){
  if(requestRef.current)return {error:'지금 코디를 찾고 있어요. 조금만 기다려 주세요.'};
  const controller=new AbortController();requestRef.current=controller;setBusy(true);setResult(null);setProgress({});setChosen(null);setPlaces(null);setLit(false);setMessage('코디 추천을 시작합니다…');
  if(!previous.length)setAttempts([]);
  try{
   const response=await fetch('/api/outfit',{method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json',Accept:'application/x-ndjson'},body:JSON.stringify({...conds,previous_attempts:previous})});
   const data=await readOutfitResponse(response,event=>{if(!Object.hasOwn(stages,event.stage))return;const status=progressStatus(event);setProgress(old=>({...old,[event.stage]:status}));setMessage(`${stages[event.stage]} · ${statusLabels[status]||statusLabels.running}`);});
   if(!response.ok||data.error||data.status==='needs_clarification'){if(data.status==='needs_clarification')needsFocus.current=true;throw new Error(data.error||data.message||'요청에 실패했습니다.');}
   // 추천 응답의 옷에는 칸 번호 등이 빠져 있을 수 있어 옷장 목록으로 채운다
   const full=item=>({...clothes.find(known=>known.id===item.id),...item});
   data.outfits=(data.outfits||[]).map(outfit=>({...outfit,items:inOrder(outfit.items.map(full))}));
   setResult(data);setLastRequest(conds);setContextId(data.context_id||null);
   setAttempts(data.plan?[...previous,{plan:data.plan,outfits:data.outfits.map(outfit=>outfit.items.map(item=>item.id))}]:[]);
   const order=previous.length?`${previous.length+1}번째 추천 · `:'';
   setMessage(data.outfits.length?`${order}${data.outfits.length}개의 코디를 추천했습니다. 마음에 드는 코디를 골라 주세요.`:previous.length?'이전과 다른 코디를 찾지 못했습니다. 요청이나 선택한 옷을 바꿔 주세요.':'조건에 맞는 코디를 만들 옷이 부족합니다. 요청이나 선택한 옷을 바꿔 주세요.');
   return data;
  }catch(error){if(error.name!=='AbortError'){setMessage(error instanceof TypeError?'서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.':error instanceof SyntaxError?'추천 서버가 제대로 답하지 않았습니다. 옷장 컴퓨터에서 서버를 다시 켜 주세요.':error.message);setProgress(old=>Object.fromEntries(Object.keys(stages).map(key=>[key,['completed','error'].includes(old?.[key])?old[key]:'stopped'])));}return {error:error.message};}
  finally{requestRef.current=null;setBusy(false);}
 }
 const visible=clothes.filter(item=>item.category===view),pages=Math.ceil(visible.length/8);
 const outfits=result?.outfits||[];
 // 요청·지역·선택한 옷·뺀 옷이 마지막 추천과 같을 때만 '다른 코디 추천받기'를 할 수 있다
 const sameConditions=Boolean(lastRequest)&&lastRequest.query===query.trim()&&lastRequest.location===location.trim()&&[...lastRequest.selected_clothing_ids].sort().join()===selected.map(entry=>entry.id).sort().join()&&lastRequest.excluded_clothing_ids.join()===excluded.map(entry=>entry.id).join();
 const remaining=MAX_RETRIES-Math.max(0,attempts.length-1),exhausted=attempts.length>0&&remaining<=0;
 const pinned=(lastRequest?.selected_clothing_ids||[]).map(id=>clothes.find(item=>item.id===id)?.category); // 직접 고른 옷의 종류는 검색하지 않았다
 const again=()=>request({...lastRequest,context_id:contextId},attempts); // 같은 조건으로 다른 코디. 앞 단계 결과는 서버에 보관된 것을 다시 쓴다
 function retry(){if(busy||!sameConditions||remaining<=0)return;again();}
 function restart(){if(busy||!query.trim()||!location.trim())return;request(conditions(query));} // 다시 받기를 다 쓴 뒤: 바꾼 조건으로 처음부터
 // 손을 대지 않고 고르므로 코디가 나오면 첫 코디로, 고르면 오늘의 코디로 화면을 옮긴다
 useEffect(()=>{if(outfits.length)document.getElementById(chosen===null?'outfit-1':'pick-done')?.scrollIntoView?.({behavior:'smooth',block:'center'});},[result,chosen]);
 /** 코디 목록을 읽어 줄 말. 길어지지 않게 세 개까지만 읽는다 */
 function listOutfits(data){
  const list=data.outfits.slice(0,3).map((outfit,index)=>`${index+1}번 ${inOrder(outfit.items).map(titleOf).join(', ')}`).join('. ');
  return `코디 ${data.outfits.length}개를 찾았어요. ${list}.${data.outfits.length>3?` 화면에 ${data.outfits.length-3}개가 더 있어요.`:''} 몇 번 코디로 할까요?`;
 }
 /** 코디를 고르고 그 옷들이 어디 있는지 말한다 */
 async function choose(index){setChosen(index);return locate(outfits[index].items);}
 /** 물어본 옷들의 위치. 하나뿐이면 그 종류 화면도 보여 준다 */
 async function find(ids){
  const data=await fetchClothes(),found=ids.map(id=>data.find(item=>item.id===id)).filter(Boolean).slice(0,3);setClothes(data);
  if(!found.length)return '그런 옷은 찾지 못했어요. 색이나 종류로 다시 말씀해 주세요.';
  if(found.length===1&&found[0].storage_location)navigate('closet');
  const on=await lightUp(found.map(item=>Number(item.storage_location)).filter(slot=>slot>=1&&slot<=8));
  return found.map(whereIs).join(' ')+(on?' 그 칸에 불을 켰어요.':'');
 }
 async function locate(items){
  setPlaces(null);setLit(false);
  try{
   const data=await fetchClothes(),found=Object.fromEntries(data.map(item=>[item.id,item.storage_location]));
   setClothes(data);setPlaces(found);
   const on=await lightUp(items.map(item=>Number(found[item.id])).filter(slot=>slot>=1&&slot<=8));setLit(on);
   return items.map(item=>whereIs({...item,storage_location:found[item.id]})).join(' ')+(on?' 그 칸에 불을 켰어요.':'');
  }catch{setPlaces({error:'위치를 확인하지 못했습니다'});return '옷 위치를 확인하지 못했어요. 잠시 뒤에 어디 있는지 다시 물어봐 주세요.';}
 }
 async function obey(order,say){ // 음성 명령 → 화면 조작, 돌려준 문장을 읽어 준다
  if(view==='register'&&lockRef.current&&!['register','start','next'].includes(order.type))return '옷을 등록하는 중이에요. 저장이 끝나면 말씀해 주세요.';
  if(order.type==='find')return find(order.clothes);
  if(order.type==='view'&&order.view){
   navigate(order.view);
   if(loading||loadError)return loadError||'옷장을 불러오는 중이에요.';
   const count=clothes.filter(item=>item.category===order.view).length;
   return count?`${labels[order.view]} ${count}벌이에요.`:`등록된 ${labels[order.view]}가 없어요.`;
  }
  if(order.type==='closet'){
   navigate('closet');
   let now;try{now=await refreshCloset();}catch{return '옷장을 확인하지 못했어요. 잠시 뒤에 다시 말씀해 주세요.';}
   const count=now.data.filter(item=>item.storage_location).length,unknown=now.unknown?.length;
   return `옷장에 등록된 옷이 ${count}벌 있어요.`+(unknown?` 확인할 옷도 ${unknown}벌 있어요.`:'');
  }
  if(order.type==='inbox'){
   navigate('inbox');setNote('');
   const list=await fetchStrangers();setStrangers(list);
   return !list?'지금은 확인할 옷을 불러올 수 없어요.':list.length?`확인할 옷이 ${list.length}벌 있어요. ${askKnown(list)}`:'확인할 옷이 없어요.';
  }
  if(view==='inbox'&&open&&order.type==='pick'){
   const item=strangers?.find(one=>one.garment===open),known=item&&alikeOf(item,clothes)[order.picks[0].number-1];
   return known?settle(item,known):'그 번호의 옷이 없어요. 화면에서 골라 주세요.';
  }
  if(order.type==='known'||order.type==='new'||order.number){
   if(!order.number&&view!=='inbox')return '확인할 옷 보여줘라고 먼저 말씀해 주세요.';
   const item=order.number?strangers?.[order.number-1]:strangers?.find(one=>one.garment===asked);
   if(!item)return '그 옷이 없어요. 확인할 옷 보여줘라고 말씀해 주세요.';
   if(order.type==='known'){navigate('inbox');return openKnown(item);}
   openRegister(item.garment);return '그 옷을 옷장에서 꺼내고 문을 닫은 뒤, 시작이라고 말씀해 주세요.';
  }
  if(order.type==='register'&&view!=='register'){navigate('register');return '저장이 확인될 때까지 옷장 문은 닫아 두세요. 옷을 들고 시작이라고 말씀해 주세요.';}
  if(order.type==='register'||order.type==='start'||view==='register'&&order.type==='next'){
   if(view!=='register')return '옷을 등록하려면 옷 등록이라고 말씀해 주세요.';
   return register.current?.(['start','next'])?'':'지금은 시작할 수 없어요. 등록 화면을 확인해 주세요.';
  }
  if(order.type==='next'||order.type==='prev'){
   if(!categories.includes(view))return '상의, 하의, 외투 중에 무엇을 볼까요?';
   const to=page+(order.type==='next'?1:-1);
   if(to<0)return '첫 페이지예요.';
   if(to>=pages)return '마지막 페이지예요.';
   setPage(to);return `${to+1}페이지예요.`;
  }
  if(order.type==='recommend'){
   if(requestRef.current)return '지금 코디를 찾고 있어요. 조금만 기다려 주세요.';
   navigate('recommend');setQuery(order.query);say(order.say||'코디를 찾아볼게요.');
   const data=await request(conditions(order.query));
   if(data.error)return data.error;
   if(!data.outfits.length)return '조건에 맞는 옷이 부족해요. 다르게 말씀해 주세요.';
   return listOutfits(data); // 추천 이유는 길어서 화면으로만 보여 준다
  }
  if(order.type==='retry'){
   if(!attempts.length)return '먼저 코디를 추천받아 주세요. 내일 입을 옷 추천해줘처럼 말씀하시면 돼요.';
   if(requestRef.current)return '지금 코디를 찾고 있어요. 조금만 기다려 주세요.';
   if(remaining<=0)return '다른 코디는 더 받을 수 없어요. 마음에 안 드는 옷을 화면에서 빼고 새로 추천받아 주세요.';
   navigate('recommend');say('다른 코디를 찾아볼게요.');
   const data=await again();
   if(data.error)return data.error;
   return data.outfits.length?listOutfits(data):'이전과 다른 코디를 찾지 못했어요. 다르게 말씀해 주세요.';
  }
  if(order.type==='pick'||order.type==='where'){
   if(!outfits.length)return '먼저 코디를 추천받아 주세요. 내일 입을 옷 추천해줘처럼 말씀하시면 돼요.';
   navigate('recommend');
   if(order.type==='where')return chosen===null?`몇 번 코디로 할까요? ${outfits.length}번까지 있어요.`:locate(outfits[chosen].items);
   const number=order.picks?.[0]?.number; // 코디 번호. '상의 2번'처럼 말해도 코디 번호로 본다
   if(!outfits[number-1])return `코디는 ${outfits.length}번까지 있어요.`;
   return choose(number-1);
  }
  return '잘 못 알아들었어요. 상의 보여줘, 또는 내일 입을 옷 추천해줘처럼 말씀해 주세요.';
 }
 // 최근 대화. "더 따뜻한 걸로"처럼 이어지는 말을 알아듣게 GPT 에 함께 보낸다. 5분 쉬면 새 대화다
 const talks=useRef({at:0,turns:[]});
 function onScreen(){ // GPT 에 알려 줄 지금 화면
  const inbox=strangers?.map((item,index)=>`${index+1}번 ${item.result} ${item.slot?slotName(item.slot):'칸 모름'}`).join(', ');
  return `[확인할 옷] ${inbox||'없음'}`+(outfits.length?`\n[추천 중] ${outfits.map((outfit,index)=>`${index+1}번 코디 ${outfitTitle(outfit)}${chosen===index?'(고름)':''}`).join(' / ')} (다른 코디 ${remaining}회 남음)`:'');
 }
 /** 옷장 비서: 뜻이 뻔한 짧은 말은 바로 하고, 나머지는 GPT 가 이해한 대로 한다. GPT 가 안 되면 아는 명령만이라도 한다 */
 async function assist(order,say,text){
  const memory=talks.current;if(Date.now()-memory.at>300000)memory.turns=[];
  const turns=[...memory.turns,{role:'user',content:text.slice(0,1000)}].slice(-11);
  let done;
  if(quick(order,view))done=await obey(order,say);
  else{
   let answer;
   try{
    const response=await fetch('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages:turns,location:location.trim()||'서울',screen:onScreen().slice(0,4000)}),signal:AbortSignal.timeout?.(30000)});
    answer=response.ok&&await response.json();
   }catch{/* 아래에서 아는 명령으로 처리한다 */}
   if(!answer?.action)done=order.type==='unknown'?'지금은 비서에 연결되지 않아요. 상의 보여줘, 옷장 보여줘처럼 짧게 말씀해 주세요.':await obey(order,say);
   else if(answer.action==='none')done=answer.say;
   else if(answer.action==='end')done={text:answer.say,end:true};
   else done=await obey({...answer,type:answer.action,view:answer.category,query:answer.query||text},say);
  }
  const said=(done.text??done)||'(화면을 조작했다)';
  talks.current={at:Date.now(),turns:[...turns,{role:'assistant',content:said.slice(0,1000)}]};
  return done;
 }
 function itemActions(item){ // 다시 받기를 다 쓰면 코디의 옷마다 빼기·넣기를 고를 수 있다
  const out=excluded.some(entry=>entry.id===item.id),isPinned=isSelected(item),locked=lockReason(item),title=titleOf(item);
  return <div className="card-actions"><button type="button" disabled={busy} aria-pressed={out} aria-label={`${title} ${out?'빼기 취소':'빼기'}`} onClick={()=>toggleExclude(item)}>{out?'빼기 취소':'이 옷 빼기'}</button>
   <button type="button" disabled={busy||isPinned||Boolean(locked)} title={locked||undefined} aria-label={`${title} 넣기`} onClick={()=>pin(item)}>{isPinned?'기준 옷':'이 옷 넣기'}</button></div>;
 }
 const voice=useVoice(assist);
 const standby=useStandby({phase:voice.phase,busy:busy||view==='register'});
 return <div className="app-shell">
  <aside className="sidebar"><a className="brand" href="#" onClick={event=>{event.preventDefault();navigate('top');}}>F<span>Fitmate<small>나의 일상, 나의 옷장</small></span></a>
   <div className="nav-label">내 옷장</div><nav aria-label="주 메뉴">{Object.entries(labels).map(([key,label])=><React.Fragment key={key}>{key==='register'&&<div className="nav-label">옷장 관리</div>}<button aria-current={view===key?'page':undefined} disabled={locked&&key!==view} onClick={()=>navigate(key)}><span>{label}</span>{key==='inbox'&&strangers?.length>0&&<small className="unread">{strangers.length}</small>}{categories.includes(key)&&<small>{clothes.filter(item=>item.category===key).length}</small>}{key==='recommend'&&busy&&<small>진행 중</small>}</button></React.Fragment>)}</nav>
   <div className="sidebar-note">{locked?<>옷을 등록하는 중입니다.<br/>저장이 끝나면 다른 메뉴로 갈 수 있어요.</>:<>가지고 있는 옷으로<br/>오늘의 새로운 조합을.</>}</div>
  </aside>
  <main><div className="topline">MY PERSONAL WARDROBE <span>나만의 스타일 기록</span></div>
   {view==='inbox'&&<section><header className="page-heading"><div><div className="eyebrow">INBOX</div><h1>확인할 옷</h1><p>문 카메라가 알아보지 못한 옷이 여기에 쌓입니다. 원할 때 답해 주세요. 옷이 나가면 목록에서 빠집니다.</p></div></header>{demo.length>0&&<DemoDoor steps={steps} busy={moving} onIn={demoIn}/>}{note&&<p role="status">{note}</p>}<Inbox busy={moving} onOut={demoOut} strangers={strangers} clothes={clothes} titleOf={titleOf} open={open} onOpen={garment=>openKnown(strangers.find(item=>item.garment===garment))} onKnown={settle} onRegister={openRegister} onDismiss={drop}/></section>}
   {view==='register'&&<Register key={target||'new'} target={target} onGuide={voice.tell} control={register} onLock={lockTo} onFinish={()=>{lockTo(false);navigate(target?'inbox':'recommend');}}/>}
   {view==='closet'&&<section><header className="page-heading"><div><div className="eyebrow">CLOSET</div><h1>옷장 칸</h1><p>옷이 드나들면 10초 안에 바뀝니다.</p></div></header>{loadError&&<p role="alert">{loadError}</p>}<ClosetMap clothes={clothes} strangers={strangers} titleOf={titleOf} onCheck={()=>navigate('inbox')}/></section>}
   <section hidden={!categories.includes(view)}>
    <header className="page-heading"><div><div className="eyebrow">COLLECTION</div><h1>{labels[view]}</h1><p>함께 입고 싶은 옷을 선택하고 코디를 추천받아 보세요.</p></div><button onClick={()=>setReload(n=>n+1)} disabled={loading}>새로고침</button></header>
    {selected.length>0&&<div className="selection" role="group" aria-label="고른 옷"><span>고른 옷 {selected.length}/{MAX_SELECTED}</span>{selected.map(entry=><button type="button" key={entry.id} className="chip" disabled={busy} aria-label={`고른 옷에서 ${titleOf(entry)} 빼기`} onClick={()=>select(entry)}>{labels[entry.category]} · {titleOf(entry)} ✕</button>)}<button className="primary" onClick={()=>navigate('recommend')}>이 옷으로 추천 받기</button><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></div>}
    {(()=>{const reason=visible.map(lockReason).find(Boolean);return reason&&<p className="hint lock-hint" role="note">{reason}</p>;})()}
    <div role="status">{loading?'옷장을 불러오는 중…':loadError||`${visible.length}벌의 ${labels[view]}`}</div>
    {loadError&&<button onClick={()=>setReload(n=>n+1)}>다시 시도</button>}
    <div className="wardrobe-grid" aria-busy={loading}>{!loading&&!loadError&&visible.slice(page*8,page*8+8).map(item=><Card key={item.id} item={item} selected={isSelected(item)} locked={lockReason(item)} onSelect={select} busy={busy}/>)}</div>
    {!loading&&!loadError&&!visible.length&&<div className="empty">등록된 {labels[view]}가 없습니다.</div>}
    {pages>1&&<div className="pagination"><button disabled={page===0} onClick={()=>setPage(n=>n-1)}>이전</button><span>{page+1} / {pages}</span><button disabled={page>=pages-1} onClick={()=>setPage(n=>n+1)}>다음</button></div>}
   </section>
   <section hidden={view!=='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">YOUR DAILY STYLING</div><h1>오늘은 무엇을 입을까요?</h1><p>날씨와 일정에 맞춰, 내 옷장에서 찾는 오늘의 코디.</p></div></header>
    <div className="prompt-panel"><h2>어떤 코디를 찾고 있나요?</h2>
     <div className="selection" role="group" aria-label="기준 옷">{selected.length?<><span>고른 옷 {selected.length}/{MAX_SELECTED}</span>{selected.map(entry=><button type="button" key={entry.id} className="chip" disabled={busy} aria-label={`고른 옷에서 ${titleOf(entry)} 빼기`} onClick={()=>select(entry)}>{labels[entry.category]} · {titleOf(entry)} ✕</button>)}<button disabled={busy} onClick={()=>select(null)}>선택 해제</button></>:<span>왼쪽 옷장에서 옷을 두 벌까지 고르거나, 바로 추천을 요청하세요.</span>}</div>
     <form onSubmit={submit}><label htmlFor="location">지역</label><input id="location" required maxLength={200} value={location} disabled={busy} onChange={e=>setLocation(e.target.value)} placeholder="국내 지역만 가능해요. 예: 서울, 강남구, 제주" aria-describedby="location-hint"/><small id="location-hint" className="hint">국내 지역의 날씨를 조회해요. 요청에 '내일 저녁', '3일 뒤'처럼 날짜를 쓰면 그 시점의 예보(최대 14일)를 사용해요.</small><label htmlFor="query">코디 요청</label><textarea id="query" ref={queryRef} required maxLength={2000} value={query} disabled={busy} onChange={e=>setQuery(e.target.value)} placeholder="예: 내일 출근할 때 입을 단정하고 편한 코디를 추천해 줘"/><button className="primary" disabled={busy||!query.trim()||!location.trim()}>{busy?(attempts.length>0?'다른 코디를 찾는 중이에요…':'코디를 만들고 있어요…'):'코디 제안 받기'}</button></form>
     {excluded.length>0&&<div className="excluded" role="group" aria-label="빼기로 한 옷"><span>빼기로 한 옷</span>{excluded.map(entry=><button type="button" key={entry.id} className="chip" disabled={busy} aria-label={`${entry.title} 빼기 취소`} onClick={()=>toggleExclude(entry)}>{entry.title} ✕</button>)}<button type="button" className="chip" disabled={busy} onClick={()=>setExcluded([])}>모두 취소</button></div>}
    </div>
    <p className="result-status" role="status" aria-live="polite">{message}</p>
    {progress&&<ol className="progress" aria-label="코디 추천 진행 상황">{Object.entries(stages).map(([key,label])=><li key={key} data-status={progress[key]||'pending'}><span>{statusIcons[progress[key]]||'○'} {label}</span><small>{statusLabels[progress[key]||'pending']}</small></li>)}</ol>}
    <div aria-busy={busy}>{result&&<>
     {result.weather&&<Weather weather={result.weather}/>}
     {result.reason&&outfits.length>0&&<section className="criteria"><h2>추천 이유</h2><p>{result.reason}</p>{result.search_queries&&<details><summary>AI가 옷장에서 찾은 조건</summary><dl>{categories.map(key=><div key={key}><dt>{labels[key]}</dt><dd>{pinned.includes(key)?'직접 고른 옷이라 따로 찾지 않았습니다.':result.search_queries[key]||'이번 코디에서는 검색하지 않았습니다.'}</dd></div>)}</dl></details>}</section>}
     {outfits.map((outfit,index)=><section className="outfit" id={`outfit-${index+1}`} key={outfit.id||index} aria-label={`추천 코디 ${index+1}`}><h2>추천 코디 {index+1}</h2><p>{outfitTitle(outfit)}</p><div className="match-grid">{outfit.items.map(item=><Card key={item.id} item={item} selected={(lastRequest?.selected_clothing_ids||[]).includes(item.id)} actions={exhausted&&itemActions(item)}/>)}</div><button className="primary" disabled={busy} aria-pressed={chosen===index} onClick={()=>choose(index)}>{chosen===index?'고른 코디':'이 코디로 할게요'}</button></section>)}
     {chosen!==null&&outfits[chosen]&&<section className="outfit" id="pick-done" aria-label="오늘의 코디"><h2>오늘의 코디</h2>{lit&&<p>옷이 있는 칸에 불을 켰습니다.</p>}<div className="match-grid">{outfits[chosen].items.map(item=><Card key={item.id} item={item} place={places?places.error||placeOf(places[item.id]):'위치 확인 중…'}/>)}</div>{RATING&&<Rating key={result.recommendation_id||message} outfit={result.recommendation_id}/>}</section>}
    </>}</div>
    {attempts.length>0&&<div className="retry"><button className="primary" disabled={busy||!sameConditions||remaining<=0} aria-busy={busy||undefined} onClick={retry}>{busy?'다른 코디를 찾고 있어요…':`다른 코디 추천받기 (${remaining}회 남음)`}</button>
     <small>{busy?'추천이 끝날 때까지 다시 받을 수 없습니다.':remaining<=0?'다시 받기 횟수를 모두 사용했습니다.':!sameConditions?'요청이 바뀌었습니다. \'코디 제안 받기\'로 새로 추천받아 주세요.':'같은 요청으로, 앞서 받은 코디와 완전히 같지 않은 코디를 추천합니다.'}</small></div>}
    {exhausted&&<section className="refine" aria-label="조건 바꿔 새로 추천받기"><h2>마음에 드는 코디가 없나요?</h2><p>코디의 옷마다 '이 옷 빼기'나 '이 옷 넣기'를 고른 뒤 새로 추천받아 보세요. 요청 문장을 바꿔도 좋아요.</p>
     <p>{selected.length?<>기준 옷: <strong>{selected.map(titleOf).join(', ')}</strong></>:'기준 옷 없음'} · 뺀 옷 {excluded.length}벌</p>
     <button className="primary" disabled={busy||!query.trim()||!location.trim()} onClick={restart}>이 조건으로 새로 추천받기</button></section>}
   </section>
  </main>
  <VoiceBar voice={voice}/>
  <Standby mode={standby.mode} onWake={standby.wake} onOpen={standby.open}/>
 </div>;
}
if(document.getElementById('root'))createRoot(document.getElementById('root')).render(<App/>);
