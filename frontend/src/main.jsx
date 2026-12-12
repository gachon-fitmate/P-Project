import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {readOutfitResponse} from './api';
import './style.css';
import './theme-christmas.css';

const labels={top:'상의',bottom:'하의',outer:'외투',recommend:'추천 받기'};
const stages={review:'코디 요청 확인',weather:'날씨 조회',plan:'코디 생성',combine:'코디 조합'};
const statusLabels={pending:'대기',running:'진행 중…',retrying:'재시도 중…',completed:'완료',reused:'완료 (앞 결과 사용)',error:'실패',stopped:'중단'};
const statusIcons={completed:'✓',reused:'✓',running:'●',retrying:'↻'};
// 같은 조건으로 '다른 코디 추천받기'를 할 수 있는 최대 횟수 (서버의 MAX_RETRIES와 같다).
const MAX_RETRIES=3;
// 기준으로 고를 수 있는 옷의 최대 개수 (서버의 MAX_SELECTED와 같다). 영역마다 한 벌만 고를 수 있다.
const MAX_SELECTED=2;
const NETWORK_ERROR='서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.';
// 서버는 재시도 중인 단계를 status:'running'과 retry 횟수로 알린다.
// 크리스마스 계절 테마. 사용자가 버튼으로 고른 값이 있으면 그 값을, 없으면 12월에만 켠다.
export const THEME_KEY='fitmate-theme';
function storedTheme(){try{return window.localStorage.getItem(THEME_KEY);}catch{return null;}}
function saveTheme(value){try{window.localStorage.setItem(THEME_KEY,value);}catch{/* 저장할 수 없으면 이번 화면에서만 적용 */}}
export function initialChristmas(now=new Date(),stored=storedTheme()){
 if(stored==='christmas')return true;
 if(stored==='default')return false;
 return now.getMonth()===11;
}
// 내리는 눈. 위치·크기·속도는 매번 같은 값(의사 난수)으로 정해 화면이 다시 그려져도 흔들리지 않는다.
const FLAKES=Array.from({length:32},(_,i)=>{const r=n=>((i+1)*n*9301+49297)%233280/233280;
 return {left:`${(r(7)*100).toFixed(1)}%`,fontSize:`${(10+r(3)*12).toFixed(0)}px`,animationDuration:`${(9+r(5)*10).toFixed(1)}s`,animationDelay:`-${(r(11)*18).toFixed(1)}s`,'--drift':`${((r(13)-.5)*120).toFixed(0)}px`};});
function Snow(){return <div className="snow" aria-hidden="true">{FLAKES.map((style,i)=><i key={i} style={style}>❄</i>)}</div>;}
// 다시 받기에서 서버가 앞 결과를 다시 쓴 단계는 reused로 표시한다.
function progressStatus(event){return event.status==='running'&&event.retry?'retrying':event.status==='completed'&&event.reused?'reused':event.status;}
function Photo({item}){
 const [failed,setFailed]=useState(false);
 useEffect(()=>setFailed(false),[item.photo_url]);
 return item.photo_url&&!failed?<img src={item.photo_url} alt={item.name||'의류'} loading="lazy" referrerPolicy="no-referrer" onError={()=>setFailed(true)}/>:<span>{failed?'사진을 불러올 수 없습니다':'사진 없음'}</span>;
}
function checkedAt(value){
 const date=new Date(value);
 return value&&!Number.isNaN(date.getTime())?date.toLocaleString('ko-KR',{month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'}):null;
}
function Location({item,busy}){
 const checked=checkedAt(item.location_verified_at);
 return <div className="location"><span className="eyebrow">보관 위치</span><strong>{item.storage_location||'위치 정보 없음'}</strong>
  {typeof item.is_available==='boolean'&&<span>{item.is_available?'옷장 안에 있어요':'옷장 밖에 있어요'}</span>}
  {checked&&<small>{checked} 확인</small>}
  {/* 자리만 만든 버튼. 아직 연결된 기능이 없다. */}
  <button type="button" className="locate" disabled={busy}>위치 밝히기</button></div>;
}
// 추천과 함께 쓴 날씨. 요청에 날짜·시간대가 있으면 그 시점의 예보다.
const degrees=value=>`${Math.round(value*10)/10}°C`;
function Weather({weather}){
 const when=weather.target_label?`${weather.target_label} 예보`:'현재 날씨';
 return <section className="weather" aria-label="날씨"><span className="eyebrow">날씨 · {weather.location_name||'국내'} · {when}</span>
  <p><strong>{degrees(weather.temperature_c)}</strong>{weather.feels_like_c!=null&&<span> · 체감 {degrees(weather.feels_like_c)}</span>}{weather.conditions&&<span> · {weather.conditions}</span>}</p></section>;
}
// 사진 클릭은 선택, '위치 보기' 버튼은 카드를 뒤집어 Supabase에 저장된 보관 위치를 보여 준다.
// locked: 이 옷을 지금 고를 수 없는 이유(같은 영역을 이미 골랐거나 2벌을 다 골랐을 때). 없으면 null.
function Card({item,selected,onSelect,busy,locked=null,recommendation=false,actions=null}){
 const [flipped,setFlipped]=useState(false);
 const name=item.name||'이름 없는 옷';
 return <article className={'card'+(selected?' selected':'')+(locked?' locked':'')}>
  <div className={'flip'+(flipped?' flipped':'')}>
   <div className="flip-inner">
    <div className="face front" inert={flipped}>{onSelect?<button className="image" disabled={busy||Boolean(locked)} title={locked||undefined} aria-label={`${item.name} ${selected?'선택 취소':'선택'}`} aria-pressed={selected} onClick={()=>onSelect(item)}><Photo item={item}/></button>:<div className="image"><Photo item={item}/></div>}</div>
    <div className="face back" inert={!flipped}><Location item={item} busy={busy}/></div>
   </div>
   <button type="button" className="flip-toggle" disabled={busy} aria-pressed={flipped} aria-label={`${name} ${flipped?'사진 보기':'위치 보기'}`} onClick={()=>setFlipped(value=>!value)}>{flipped?'사진 보기':'위치 보기'}</button>
  </div>
  <div className="info"><span className="eyebrow">{labels[item.category]}</span><h3>{name}</h3>
   <div className="detail">{[item.color,item.material].filter(Boolean).join(' · ')}</div>
   {selected&&<div className="badge">선택한 옷</div>}
   {actions}</div>
 </article>;
}
export function App(){
 const [view,setView]=useState('top'),[clothes,setClothes]=useState([]),[page,setPage]=useState(0);
 const [loading,setLoading]=useState(true),[loadError,setLoadError]=useState(''),[reload,setReload]=useState(0);
 // selected: 기준으로 고른 옷 목록(최대 2벌, 영역마다 한 벌). 고른 순서대로 쌓인다.
 const [christmas,setChristmas]=useState(()=>initialChristmas());
 useEffect(()=>{document.body.classList.toggle('theme-christmas',christmas);return ()=>document.body.classList.remove('theme-christmas');},[christmas]);
 function toggleTheme(){setChristmas(on=>{saveTheme(on?'default':'christmas');return !on;});}
 // shelf: 추천 화면에 사진으로 보일 옷. 사진을 눌러 취소한 옷도 흐리게 남아 다시 누르면 다시 선택된다.
 const [shelf,setShelf]=useState([]);
 const [selected,setSelected]=useState([]),[location,setLocation]=useState('서울'),[query,setQuery]=useState('');
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[progress,setProgress]=useState(null),[result,setResult]=useState(null);
 // attempts: 같은 조건으로 받아 본 추천들 {plan, outfits:[[옷 id…]…]}. 다시 받을 때 서버에 함께 보낸다.
 const [attempts,setAttempts]=useState([]),[lastRequest,setLastRequest]=useState(null);
 // contextId: 서버가 보관한 요청 검토·날씨·의도 분석 결과의 열쇠. '다른 코디 추천받기'에만 함께 보낸다.
 const [contextId,setContextId]=useState(null);
 // excluded: '이 옷 빼기'로 고른 옷 {id,name}. 추천 후보 검색에서 뺀다.
 const [excluded,setExcluded]=useState([]);
 // stuck: '다른 코디 추천받기'로 새 코디를 찾지 못했을 때 팝업에 보일 정보 {selected:[고른 옷…]}. 없으면 null.
 const [stuck,setStuck]=useState(null);
 const queryRef=useRef(null),requestRef=useRef(null),needsFocus=useRef(false),dialogRef=useRef(null),focusQuery=useRef(false);
 useEffect(()=>{if(!busy&&needsFocus.current){queryRef.current?.focus();needsFocus.current=false;}},[busy]);
 // stuck이 생기면 팝업을 모달로 열고, 사라지면 닫는다. '요청 바꾸기'였다면 닫은 뒤 요청 입력칸으로 초점을 옮긴다.
 useEffect(()=>{const dialog=dialogRef.current;if(!dialog)return;
  if(stuck&&!dialog.open){if(typeof dialog.showModal==='function')dialog.showModal();else dialog.setAttribute('open','');}
  if(!stuck&&dialog.open){if(typeof dialog.close==='function')dialog.close();else dialog.removeAttribute('open');}
  if(!stuck&&focusQuery.current){focusQuery.current=false;queryRef.current?.focus();}
 },[stuck]);
 useEffect(()=>{const controller=new AbortController();setLoading(true);setLoadError('');
  fetch('/api/clothes',{signal:controller.signal}).then(async response=>{const data=await response.json();if(!response.ok)throw new Error(data.error||'옷장을 불러오지 못했습니다.');return data;})
   .then(data=>{setClothes(data.clothes);setPage(0);}).catch(error=>{if(error.name!=='AbortError')setLoadError(error.message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
  return ()=>controller.abort();
 },[reload]);
 useEffect(()=>()=>requestRef.current?.abort(),[]);
 // 코디 추천을 받는 동안에는 화면 이동과 모든 버튼을 막아 추가 요청이 나가지 않게 한다.
 function navigate(key){if(busy)return;setView(key);setPage(0);}
 const isSelected=item=>selected.some(entry=>entry.id===item.id);
 // 고를 수 없는 이유. 이미 고른 옷은 다시 눌러 취소할 수 있으므로 막지 않는다.
 const lockReason=item=>isSelected(item)?null:selected.some(entry=>entry.category===item.category)?`${labels[item.category]}는 이미 한 벌을 골랐어요. 고른 옷을 다시 누르면 취소돼요.`:selected.length>=MAX_SELECTED?`최대 ${MAX_SELECTED}벌까지 고를 수 있어요. 고른 옷을 다시 누르면 취소돼요.`:null;
 // 옷장에서 옷을 누르면 선택하고, 이미 고른 옷을 다시 누르면 취소한다. null이면 모두 해제한다.
 function select(item){
  if(busy||(item&&lockReason(item)))return;
  const next=item===null?[]:isSelected(item)?selected.filter(entry=>entry.id!==item.id):[...selected,item];
  setSelected(next);setShelf(next);
  if(item)setExcluded(list=>list.filter(entry=>entry.id!==item.id));
  setResult(null);setProgress(null);setMessage('');setAttempts([]);
 }
 // 추천 화면의 옷 사진을 누르면 선택을 취소하고(사진은 흐리게 남음), 다시 누르면 다시 선택한다.
 // 받아 둔 추천 결과는 그대로 둔다. 다시 고를 수 없는 상태면(lockReason) 다시 선택하지 않는다.
 function togglePicked(item){
  if(busy)return;
  if(isSelected(item))setSelected(list=>list.filter(entry=>entry.id!==item.id));
  // 다시 선택하면 사진 목록 순서대로 되돌린다(취소 전과 같은 순서).
  else if(!lockReason(item))setSelected(list=>shelf.filter(entry=>entry.id===item.id||list.some(other=>other.id===entry.id)));
 }
 const conditions=()=>({query:query.trim(),location:location.trim(),selected_clothing_ids:selected.map(entry=>entry.id),excluded_clothing_ids:excluded.map(entry=>entry.id)});
 function submit(event){event.preventDefault();if(busy)return;setAttempts([]);run(conditions(),[]);}
 // 다시 받기를 다 쓴 뒤: 빼기·넣기로 바꾼 조건으로 처음부터(횟수 리셋) 새로 추천받는다.
 function restart(){if(busy||!query.trim()||!location.trim())return;setAttempts([]);run(conditions(),[]);}
 function toggleExclude(item){if(busy)return;setExcluded(list=>list.some(entry=>entry.id===item.id)?list.filter(entry=>entry.id!==item.id):[...list,{id:item.id,name:item.name||'이름 없는 옷'}]);setSelected(list=>list.filter(entry=>entry.id!==item.id));setShelf(list=>list.filter(entry=>entry.id!==item.id));}
 // '이 옷 넣기': 고를 수 있을 때만 기준 옷에 더한다(영역마다 한 벌, 최대 2벌).
 // 사진 목록에서는 같은 영역의 취소된 옷을 이 옷으로 바꾼다.
 function pin(item){if(busy||isSelected(item)||lockReason(item))return;setSelected(list=>[...list,item]);setShelf(list=>[...list.filter(entry=>entry.category!==item.category),item]);setExcluded(list=>list.filter(entry=>entry.id!==item.id));}
 function retry(){if(busy||!sameConditions||remaining<=0)return;run({...lastRequest,context_id:contextId},attempts);}
 // 팝업의 선택지. 모두 결과·다시 받기 횟수·이전 추천 기록을 지우고 처음 상태에서 새로 추천받는다.
 // 요청 문장·지역·'빼기'로 고른 옷은 그대로 둔다.
 function startOver(nextSelected){
  if(busy)return;
  setStuck(null);setSelected(nextSelected);setShelf(nextSelected);setAttempts([]);
  run({...conditions(),selected_clothing_ids:nextSelected.map(entry=>entry.id)},[]);
 }
 function editRequest(){focusQuery.current=true;setStuck(null);setAttempts([]);setResult(null);setProgress(null);setMessage('요청 문장을 바꾼 뒤 \'코디 제안 받기\'를 눌러 주세요.');}
 async function run(conditions,previous){
  if(requestRef.current)return;
  const controller=new AbortController();requestRef.current=controller;setBusy(true);setResult(null);setProgress({});setMessage('코디 추천을 시작합니다…');
  try{
   const response=await fetch('/api/outfit',{method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json',Accept:'application/x-ndjson'},body:JSON.stringify({...conditions,previous_attempts:previous})});
   const data=await readOutfitResponse(response,event=>{if(!Object.hasOwn(stages,event.stage))return;const status=progressStatus(event);setProgress(old=>({...old,[event.stage]:status}));setMessage(`${stages[event.stage]} · ${statusLabels[status]||statusLabels.running}`);});
   if(!response.ok||data.error||data.status==='needs_clarification'){if(data.status==='needs_clarification')needsFocus.current=true;throw new Error(data.error||data.message||'요청에 실패했습니다.');}
   setResult(data);setLastRequest(conditions);setContextId(data.context_id||null);
   setAttempts(data.plan?[...previous,{plan:data.plan,outfits:(data.outfits||[]).map(outfit=>outfit.items.map(item=>item.id))}]:[]);
   const order=previous.length?`${previous.length+1}번째 추천 · `:'';
   setMessage(data.outfits?.length?`${order}${data.outfits.length}개의 코디를 추천했습니다.`:previous.length?'이전과 다른 코디를 찾지 못했습니다. 요청이나 선택한 옷을 바꿔 주세요.':'조건에 맞는 코디를 만들 옷이 부족합니다. 요청이나 선택한 옷을 바꿔 주세요.');
   // 다시 받기였는데 새 코디가 없으면 다음에 할 일을 팝업으로 고르게 한다.
   if(previous.length&&!data.outfits?.length)setStuck({selected});
  }catch(error){if(error.name!=='AbortError'){setMessage(error instanceof TypeError?NETWORK_ERROR:error.message);setProgress(old=>Object.fromEntries(Object.keys(stages).map(key=>[key,['completed','error'].includes(old?.[key])?old[key]:'stopped'])));}}
  finally{requestRef.current=null;setBusy(false);}
 }
 const visible=clothes.filter(item=>item.category===view),pages=Math.ceil(visible.length/8);
 // 요청·지역·선택한 옷이 마지막 추천과 같을 때만 '다른 코디 추천받기'를 할 수 있다.
 const sameConditions=Boolean(lastRequest)&&lastRequest.query===query.trim()&&lastRequest.location===location.trim()&&[...(lastRequest.selected_clothing_ids||[])].sort().join()===selected.map(entry=>entry.id).sort().join()&&(lastRequest.excluded_clothing_ids||[]).join()===excluded.map(entry=>entry.id).join();
 const remaining=MAX_RETRIES-Math.max(0,attempts.length-1),exhausted=attempts.length>0&&remaining<=0;
 const itemActions=item=>{
  const out=excluded.some(entry=>entry.id===item.id),pinned=isSelected(item),locked=lockReason(item),name=item.name||'이름 없는 옷';
  return <div className="card-actions"><button type="button" disabled={busy} aria-pressed={out} aria-label={`${name} ${out?'빼기 취소':'빼기'}`} onClick={()=>toggleExclude(item)}>{out?'빼기 취소':'이 옷 빼기'}</button>
   <button type="button" disabled={busy||pinned||Boolean(locked)} title={locked||undefined} aria-label={`${name} 넣기`} onClick={()=>pin(item)}>{pinned?'기준 옷':'이 옷 넣기'}</button></div>;
 };
 return <div className="app-shell">
  <aside className="sidebar"><a className="brand" href="#" aria-disabled={busy||undefined} onClick={event=>{event.preventDefault();navigate('top');}} aria-label="Fitmate 홈">F<span>Fitmate<small>나의 일상, 나의 옷장</small></span></a>
   <div className="nav-label">내 옷장</div><nav aria-label="주 메뉴">{Object.entries(labels).map(([key,label])=><button key={key} disabled={busy} aria-current={view===key?'page':undefined} onClick={()=>navigate(key)}><span>{label}</span>{key!=='recommend'&&<small>{clothes.filter(item=>item.category===key).length}</small>}{key==='recommend'&&busy&&<small>진행 중</small>}</button>)}</nav>
   <div className="sidebar-note">{christmas?<>따뜻한 옷으로<br/>즐거운 연말 코디를.</>:<>가지고 있는 옷으로<br/>오늘의 새로운 조합을.</>}</div>
  </aside>
  {christmas&&<Snow/>}
  <main><div className="topline">{christmas?'MERRY CHRISTMAS · Fitmate':'Fitmate · MY PERSONAL WARDROBE'} <span>나만의 스타일 기록</span><button type="button" className="theme-toggle" aria-pressed={christmas} onClick={toggleTheme}>{christmas?'🎄 크리스마스 테마 끄기':'🎄 크리스마스 테마 켜기'}</button></div>
   <section hidden={view==='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">COLLECTION</div><h1>{labels[view]}</h1><p>함께 입고 싶은 옷을 선택하고 코디를 추천받아 보세요.</p></div><button onClick={()=>setReload(n=>n+1)} disabled={loading||busy}>새로고침</button></header>
    {selected.length>0&&<div className="selection" role="group" aria-label="고른 옷"><span>고른 옷 {selected.length}/{MAX_SELECTED}</span>{selected.map(entry=><button type="button" key={entry.id} className="chip" disabled={busy} aria-label={`고른 옷에서 ${entry.name} 빼기`} onClick={()=>select(entry)}>{labels[entry.category]} · {entry.name} ✕</button>)}<button className="primary" disabled={busy} onClick={()=>navigate('recommend')}>이 옷으로 추천 받기</button><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></div>}
    {(()=>{const reason=visible.map(lockReason).find(Boolean);return reason&&<p className="hint lock-hint" role="note">{reason}</p>;})()}
    <div role="status">{loading?'옷장을 불러오는 중…':loadError||`${visible.length}벌의 ${labels[view]}`}</div>
    {loadError&&<button disabled={busy} onClick={()=>setReload(n=>n+1)}>다시 시도</button>}
    <div className="wardrobe-grid" aria-busy={loading}>{!loading&&!loadError&&visible.slice(page*8,page*8+8).map(item=><Card key={item.id} item={item} selected={isSelected(item)} locked={lockReason(item)} onSelect={select} busy={busy}/>)}</div>
    {!loading&&!loadError&&!visible.length&&<div className="empty">등록된 {labels[view]}가 없습니다.</div>}
    {pages>1&&<div className="pagination"><button disabled={busy||page===0} onClick={()=>setPage(n=>n-1)}>이전</button><span>{page+1} / {pages}</span><button disabled={busy||page>=pages-1} onClick={()=>setPage(n=>n+1)}>다음</button></div>}
   </section>
   <section hidden={view!=='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">{christmas?'HOLIDAY STYLING':'YOUR DAILY STYLING'}</div><h1>{christmas?'크리스마스엔 무엇을 입을까요?':'오늘은 무엇을 입을까요?'}</h1><p>날씨와 일정에 맞춰, 내 옷장에서 찾는 오늘의 코디.</p></div></header>
    <div className="prompt-panel"><h2>어떤 코디를 찾고 있나요?</h2>
     <div className="selection" role="group" aria-label="기준 옷">{shelf.length?<>
      <span>고른 옷 {selected.length}/{MAX_SELECTED} · 사진을 누르면 선택을 취소하거나 다시 선택해요</span>
      <div className="picked-list">{shelf.map(entry=>{const active=isSelected(entry),locked=!active&&lockReason(entry),name=entry.name||'이름 없는 옷';
       return <button type="button" key={entry.id} className={'picked'+(active?'':' cancelled')} disabled={busy||Boolean(locked)} title={locked||undefined} aria-pressed={active} aria-label={`기준 옷 ${name} ${active?'선택 취소':'다시 선택'}`} onClick={()=>togglePicked(entry)}>
        <span className="picked-photo"><Photo item={entry}/>{!active&&<span className="picked-overlay">선택 취소됨</span>}</span>
        <span className="picked-name">{labels[entry.category]} · {name}</span></button>;})}</div>
      {selected.length>0&&<button disabled={busy} onClick={()=>select(null)}>선택 해제</button>}</>:<span>왼쪽 옷장에서 옷을 최대 {MAX_SELECTED}벌(상의·하의·외투 중 영역마다 한 벌) 고르거나, 바로 추천을 요청하세요.</span>}</div>
     <form onSubmit={submit}><label htmlFor="location">지역</label><input id="location" required maxLength={200} value={location} disabled={busy} onChange={e=>setLocation(e.target.value)} placeholder="국내 지역만 가능해요. 예: 서울, 강남구, 제주, 강원도" aria-describedby="location-hint"/><small id="location-hint" className="hint">국내 지역의 날씨를 조회해요. 도 이름을 쓰면 도청이 있는 도시의 날씨를 사용해요.요청에 '내일 저녁', '3일 뒤'처럼 날짜를 쓰면 그 시점의 예보(최대 14일)를 사용해요.</small><label htmlFor="query">코디 요청</label><textarea id="query" ref={queryRef} required maxLength={2000} value={query} disabled={busy} onChange={e=>setQuery(e.target.value)} placeholder="예: 내일 출근할 때 입을 단정하고 편한 코디를 추천해 줘"/><button className="primary" disabled={busy||!query.trim()||!location.trim()}>{busy?(attempts.length>0?'다른 코디를 찾는 중이에요…':'코디를 만들고 있어요…'):'코디 제안 받기'}</button></form>
     {excluded.length>0&&<div className="excluded" role="group" aria-label="빼기로 한 옷"><span>빼기로 한 옷</span>{excluded.map(entry=><button type="button" key={entry.id} className="chip" disabled={busy} aria-label={`${entry.name} 빼기 취소`} onClick={()=>toggleExclude(entry)}>{entry.name} ✕</button>)}<button type="button" className="chip" disabled={busy} onClick={()=>setExcluded([])}>모두 취소</button></div>}
    </div>
    <p className="result-status" role="status" aria-live="polite">{message}</p>
    {progress&&<ol className="progress" aria-label="코디 추천 진행 상황">{Object.entries(stages).map(([key,label])=><li key={key} data-status={progress[key]||'pending'}><span>{statusIcons[progress[key]]||'○'} {label}</span><small>{statusLabels[progress[key]||'pending']}</small></li>)}</ol>}
    <div aria-busy={busy}>{result&&<>
     {result.weather&&<Weather weather={result.weather}/>}
     {result.search_queries&&<section className="criteria"><h2>AI가 생성한 옷 검색 기준</h2><dl>{['top','bottom','outer'].map(key=><div key={key}><dt>{labels[key]}</dt><dd>{result.search_queries[key]||(selected.some(entry=>entry.category===key)?'직접 선택한 옷을 사용해 검색하지 않았습니다.':'이번 코디에서는 검색하지 않았습니다.')}</dd></div>)}</dl></section>}
     {result.reason&&result.outfits?.length>0&&<section className="criteria"><h2>추천 이유</h2><p>{result.reason}</p></section>}
     {result.outfits?.map((outfit,index)=><section className="outfit" key={outfit.id||index}><h2>추천 코디 {index+1}</h2><p>{outfit.summary}</p><div className="match-grid">{outfit.items.map(item=><Card key={item.id} item={item} selected={isSelected(item)} recommendation actions={exhausted&&itemActions(item)}/>)}</div></section>)}
    </>}</div>
    {attempts.length>0&&<div className="retry"><button className="primary" disabled={busy||!sameConditions||remaining<=0} aria-busy={busy||undefined} onClick={retry}>{busy?'다른 코디를 찾고 있어요…':`다른 코디 추천받기 (${remaining}회 남음)`}</button>
     <small>{busy?'추천이 끝날 때까지 다시 받을 수 없습니다.':remaining<=0?'다시 받기 횟수를 모두 사용했습니다.':!sameConditions?'요청이 바뀌었습니다. \'코디 제안 받기\'로 새로 추천받아 주세요.':'같은 요청으로, 앞서 받은 코디와 완전히 같지 않은 코디를 추천합니다.'}</small></div>}
    {exhausted&&<section className="refine" aria-label="조건 바꿔 새로 추천받기"><h2>마음에 드는 코디가 없나요?</h2><p>코디의 옷마다 '이 옷 빼기'나 '이 옷 넣기'를 고른 뒤 새로 추천받아 보세요. 요청 문장을 바꿔도 좋아요.</p>
     <p>{selected.length?<>기준 옷: <strong>{selected.map(entry=>entry.name).join(', ')}</strong></>:'기준 옷 없음'} · 뺀 옷 {excluded.length}벌</p>
     <button className="primary" disabled={busy||!query.trim()||!location.trim()} onClick={restart}>이 조건으로 새로 추천받기</button></section>}
   </section>
   {/* 다시 받기로 새 코디를 찾지 못했을 때의 팝업. Esc나 '닫기'로 닫으면 지금 화면을 그대로 둔다. */}
   <dialog ref={dialogRef} className="stuck" aria-labelledby="stuck-title" aria-describedby="stuck-desc" onClose={()=>setStuck(null)} onCancel={()=>setStuck(null)}>
    {stuck&&<>
     <h2 id="stuck-title">더 이상 다른 코디를 찾지 못했어요</h2>
     <p id="stuck-desc">{stuck.selected.length?'고른 옷이 많으면 만들 수 있는 조합이 적어요. 어떻게 할까요?':'같은 요청으로 만들 수 있는 코디를 모두 보여 드렸어요. 요청을 바꿔 보세요.'}</p>
     <div className="stuck-actions">
      {stuck.selected.length>1&&<div role="group" aria-label="고른 옷 1벌만 남기기"><span>고른 옷 1벌만 남기기</span>{stuck.selected.map(item=><button type="button" key={item.id} disabled={busy} onClick={()=>startOver([item])}>{item.name}만 남기기</button>)}</div>}
      {stuck.selected.length>0&&<button type="button" className="primary" disabled={busy} onClick={()=>startOver([])}>에이전트에게 맡기기<small>고른 옷 없이 요청 문장만으로 새로 추천해요</small></button>}
      <button type="button" className={stuck.selected.length?'':'primary'} disabled={busy} onClick={editRequest}>요청 바꾸기</button>
      <button type="button" className="ghost" onClick={()=>setStuck(null)}>닫기</button>
     </div>
    </>}
   </dialog>
   <footer>사진 링크는 10분간 유효합니다. 사진이 만료되면 옷장을 새로고침해 주세요.</footer>
  </main>
 </div>;
}
if(document.getElementById('root'))createRoot(document.getElementById('root')).render(<App/>);
