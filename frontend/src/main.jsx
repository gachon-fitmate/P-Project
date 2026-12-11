import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {readOutfitResponse} from './api';
import './style.css';

const labels={top:'상의',bottom:'하의',outer:'외투',recommend:'추천 받기'};
const stages={review:'코디 요청 확인',weather:'날씨 조회',plan:'코디 생성',combine:'코디 조합'};
const statusLabels={pending:'대기',running:'진행 중…',retrying:'재시도 중…',completed:'완료',error:'실패',stopped:'중단'};
const statusIcons={completed:'✓',running:'●',retrying:'↻'};
// 같은 조건으로 '다른 코디 추천받기'를 할 수 있는 최대 횟수 (서버의 MAX_RETRIES와 같다).
const MAX_RETRIES=3;
const NETWORK_ERROR='서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.';
// 서버는 재시도 중인 단계를 status:'running'과 retry 횟수로 알린다.
function progressStatus(event){return event.status==='running'&&event.retry?'retrying':event.status;}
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
function Card({item,selected,onSelect,busy,recommendation=false,actions=null}){
 const [flipped,setFlipped]=useState(false);
 const name=item.name||'이름 없는 옷';
 return <article className={'card'+(selected?' selected':'')}>
  <div className={'flip'+(flipped?' flipped':'')}>
   <div className="flip-inner">
    <div className="face front" inert={flipped}>{onSelect?<button className="image" disabled={busy} aria-label={`${item.name} 선택`} aria-pressed={selected} onClick={()=>onSelect(item)}><Photo item={item}/></button>:<div className="image"><Photo item={item}/></div>}</div>
    <div className="face back" inert={!flipped}><Location item={item} busy={busy}/></div>
   </div>
   <button type="button" className="flip-toggle" disabled={busy} aria-pressed={flipped} aria-label={`${name} ${flipped?'사진 보기':'위치 보기'}`} onClick={()=>setFlipped(value=>!value)}>{flipped?'사진 보기':'위치 보기'}</button>
  </div>
  <div className="info"><span className="eyebrow">{labels[item.category]}</span><h3>{name}</h3>
   <div className="detail">{[item.color,item.material].filter(Boolean).join(' · ')}</div>
   {selected&&<div className="badge">선택한 옷</div>}
   {recommendation&&<div className="score">{Number.isFinite(item.similarity)?`유사도 ${(item.similarity*100).toFixed(1)}%`:selected?'유사도 계산 대상 아님':'유사도 정보 없음'}</div>}
   {actions}</div>
 </article>;
}
export function App(){
 const [view,setView]=useState('top'),[clothes,setClothes]=useState([]),[page,setPage]=useState(0);
 const [loading,setLoading]=useState(true),[loadError,setLoadError]=useState(''),[reload,setReload]=useState(0);
 const [selected,setSelected]=useState(null),[location,setLocation]=useState('서울'),[query,setQuery]=useState('');
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[progress,setProgress]=useState(null),[result,setResult]=useState(null);
 // attempts: 같은 조건으로 받아 본 추천들 {plan, outfits:[[옷 id…]…]}. 다시 받을 때 서버에 함께 보낸다.
 const [attempts,setAttempts]=useState([]),[lastRequest,setLastRequest]=useState(null);
 // excluded: '이 옷 빼기'로 고른 옷 {id,name}. 추천 후보 검색에서 뺀다.
 const [excluded,setExcluded]=useState([]);
 const queryRef=useRef(null),requestRef=useRef(null),needsFocus=useRef(false);
 useEffect(()=>{if(!busy&&needsFocus.current){queryRef.current?.focus();needsFocus.current=false;}},[busy]);
 useEffect(()=>{const controller=new AbortController();setLoading(true);setLoadError('');
  fetch('/api/clothes',{signal:controller.signal}).then(async response=>{const data=await response.json();if(!response.ok)throw new Error(data.error||'옷장을 불러오지 못했습니다.');return data;})
   .then(data=>{setClothes(data.clothes);setPage(0);}).catch(error=>{if(error.name!=='AbortError')setLoadError(error.message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
  return ()=>controller.abort();
 },[reload]);
 useEffect(()=>()=>requestRef.current?.abort(),[]);
 // 코디 추천을 받는 동안에는 화면 이동과 모든 버튼을 막아 추가 요청이 나가지 않게 한다.
 function navigate(key){if(busy)return;setView(key);setPage(0);}
 function select(item){if(busy)return;setSelected(current=>current?.id===item?.id?null:item);setExcluded(list=>list.filter(entry=>entry.id!==item?.id));setResult(null);setProgress(null);setMessage('');setAttempts([]);}
 const conditions=()=>({query:query.trim(),location:location.trim(),selected_clothing_id:selected?.id||null,excluded_clothing_ids:excluded.map(entry=>entry.id)});
 function submit(event){event.preventDefault();if(busy)return;setAttempts([]);run(conditions(),[]);}
 // 다시 받기를 다 쓴 뒤: 빼기·넣기로 바꾼 조건으로 처음부터(횟수 리셋) 새로 추천받는다.
 function restart(){if(busy||!query.trim()||!location.trim())return;setAttempts([]);run(conditions(),[]);}
 function toggleExclude(item){if(busy)return;setExcluded(list=>list.some(entry=>entry.id===item.id)?list.filter(entry=>entry.id!==item.id):[...list,{id:item.id,name:item.name||'이름 없는 옷'}]);if(selected?.id===item.id)setSelected(null);}
 function pin(item){if(busy)return;setSelected(item);setExcluded(list=>list.filter(entry=>entry.id!==item.id));}
 function retry(){if(busy||!sameConditions||remaining<=0)return;run(lastRequest,attempts);}
 async function run(conditions,previous){
  if(requestRef.current)return;
  const controller=new AbortController();requestRef.current=controller;setBusy(true);setResult(null);setProgress({});setMessage('코디 추천을 시작합니다…');
  try{
   const response=await fetch('/api/outfit',{method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json',Accept:'application/x-ndjson'},body:JSON.stringify({...conditions,previous_attempts:previous})});
   const data=await readOutfitResponse(response,event=>{if(!Object.hasOwn(stages,event.stage))return;const status=progressStatus(event);setProgress(old=>({...old,[event.stage]:status}));setMessage(`${stages[event.stage]} · ${statusLabels[status]||statusLabels.running}`);});
   if(!response.ok||data.error||data.status==='needs_clarification'){if(data.status==='needs_clarification')needsFocus.current=true;throw new Error(data.error||data.message||'요청에 실패했습니다.');}
   setResult(data);setLastRequest(conditions);
   setAttempts(data.plan?[...previous,{plan:data.plan,outfits:(data.outfits||[]).map(outfit=>outfit.items.map(item=>item.id))}]:[]);
   const order=previous.length?`${previous.length+1}번째 추천 · `:'';
   setMessage(data.outfits?.length?`${order}${data.outfits.length}개의 코디를 추천했습니다.`:previous.length?'이전과 다른 코디를 찾지 못했습니다. 요청이나 선택한 옷을 바꿔 주세요.':'조건에 맞는 코디를 만들 옷이 부족합니다. 요청이나 선택한 옷을 바꿔 주세요.');
  }catch(error){if(error.name!=='AbortError'){setMessage(error instanceof TypeError?NETWORK_ERROR:error.message);setProgress(old=>Object.fromEntries(Object.keys(stages).map(key=>[key,['completed','error'].includes(old?.[key])?old[key]:'stopped'])));}}
  finally{requestRef.current=null;setBusy(false);}
 }
 const visible=clothes.filter(item=>item.category===view),pages=Math.ceil(visible.length/8);
 // 요청·지역·선택한 옷이 마지막 추천과 같을 때만 '다른 코디 추천받기'를 할 수 있다.
 const sameConditions=Boolean(lastRequest)&&lastRequest.query===query.trim()&&lastRequest.location===location.trim()&&lastRequest.selected_clothing_id===(selected?.id||null)&&(lastRequest.excluded_clothing_ids||[]).join()===excluded.map(entry=>entry.id).join();
 const remaining=MAX_RETRIES-Math.max(0,attempts.length-1),exhausted=attempts.length>0&&remaining<=0;
 const itemActions=item=>{
  const out=excluded.some(entry=>entry.id===item.id),pinned=selected?.id===item.id,name=item.name||'이름 없는 옷';
  return <div className="card-actions"><button type="button" disabled={busy} aria-pressed={out} aria-label={`${name} ${out?'빼기 취소':'빼기'}`} onClick={()=>toggleExclude(item)}>{out?'빼기 취소':'이 옷 빼기'}</button>
   <button type="button" disabled={busy||pinned} aria-label={`${name} 넣기`} onClick={()=>pin(item)}>{pinned?'기준 옷':'이 옷 넣기'}</button></div>;
 };
 return <div className="app-shell">
  <aside className="sidebar"><a className="brand" href="#" aria-disabled={busy||undefined} onClick={event=>{event.preventDefault();navigate('top');}}>W<span>WARDROBE<small>나의 일상, 나의 옷장</small></span></a>
   <div className="nav-label">내 옷장</div><nav aria-label="주 메뉴">{Object.entries(labels).map(([key,label])=><button key={key} disabled={busy} aria-current={view===key?'page':undefined} onClick={()=>navigate(key)}><span>{label}</span>{key!=='recommend'&&<small>{clothes.filter(item=>item.category===key).length}</small>}{key==='recommend'&&busy&&<small>진행 중</small>}</button>)}</nav>
   <div className="sidebar-note">가지고 있는 옷으로<br/>오늘의 새로운 조합을.</div>
  </aside>
  <main><div className="topline">MY PERSONAL WARDROBE <span>나만의 스타일 기록</span></div>
   <section hidden={view==='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">COLLECTION</div><h1>{labels[view]}</h1><p>함께 입고 싶은 옷을 선택하고 코디를 추천받아 보세요.</p></div><button onClick={()=>setReload(n=>n+1)} disabled={loading||busy}>새로고침</button></header>
    {selected&&<div className="selection"><span>선택한 {labels[selected.category]} · <strong>{selected.name}</strong></span><button className="primary" disabled={busy} onClick={()=>navigate('recommend')}>이 옷으로 추천 받기</button><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></div>}
    <div role="status">{loading?'옷장을 불러오는 중…':loadError||`${visible.length}벌의 ${labels[view]}`}</div>
    {loadError&&<button disabled={busy} onClick={()=>setReload(n=>n+1)}>다시 시도</button>}
    <div className="wardrobe-grid" aria-busy={loading}>{!loading&&!loadError&&visible.slice(page*8,page*8+8).map(item=><Card key={item.id} item={item} selected={selected?.id===item.id} onSelect={select} busy={busy}/>)}</div>
    {!loading&&!loadError&&!visible.length&&<div className="empty">등록된 {labels[view]}가 없습니다.</div>}
    {pages>1&&<div className="pagination"><button disabled={busy||page===0} onClick={()=>setPage(n=>n-1)}>이전</button><span>{page+1} / {pages}</span><button disabled={busy||page>=pages-1} onClick={()=>setPage(n=>n+1)}>다음</button></div>}
   </section>
   <section hidden={view!=='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">YOUR DAILY STYLING</div><h1>오늘은 무엇을 입을까요?</h1><p>날씨와 일정에 맞춰, 내 옷장에서 찾는 오늘의 코디.</p></div></header>
    <div className="prompt-panel"><h2>어떤 코디를 찾고 있나요?</h2>
     <div className="selection">{selected?<><span>선택한 {labels[selected.category]} · <strong>{selected.name}</strong></span><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></>:<span>왼쪽 옷장에서 옷을 선택하거나, 바로 추천을 요청하세요.</span>}</div>
     <form onSubmit={submit}><label htmlFor="location">지역</label><input id="location" required maxLength={200} value={location} disabled={busy} onChange={e=>setLocation(e.target.value)} placeholder="국내 지역만 가능해요. 예: 서울, 강남구, 제주" aria-describedby="location-hint"/><small id="location-hint" className="hint">국내 지역의 날씨를 조회해요. 요청에 '내일 저녁', '3일 뒤'처럼 날짜를 쓰면 그 시점의 예보(최대 14일)를 사용해요.</small><label htmlFor="query">코디 요청</label><textarea id="query" ref={queryRef} required maxLength={2000} value={query} disabled={busy} onChange={e=>setQuery(e.target.value)} placeholder="예: 내일 출근할 때 입을 단정하고 편한 코디를 추천해 줘"/><button className="primary" disabled={busy||!query.trim()||!location.trim()}>{busy?(attempts.length>0?'다른 코디를 찾는 중이에요…':'코디를 만들고 있어요…'):'코디 제안 받기'}</button></form>
     {excluded.length>0&&<div className="excluded" role="group" aria-label="빼기로 한 옷"><span>빼기로 한 옷</span>{excluded.map(entry=><button type="button" key={entry.id} className="chip" disabled={busy} aria-label={`${entry.name} 빼기 취소`} onClick={()=>toggleExclude(entry)}>{entry.name} ✕</button>)}<button type="button" className="chip" disabled={busy} onClick={()=>setExcluded([])}>모두 취소</button></div>}
    </div>
    <p className="result-status" role="status" aria-live="polite">{message}</p>
    {progress&&<ol className="progress" aria-label="코디 추천 진행 상황">{Object.entries(stages).map(([key,label])=><li key={key} data-status={progress[key]||'pending'}><span>{statusIcons[progress[key]]||'○'} {label}</span><small>{statusLabels[progress[key]||'pending']}</small></li>)}</ol>}
    <div aria-busy={busy}>{result&&<>
     {result.weather&&<Weather weather={result.weather}/>}
     {result.search_queries&&<section className="criteria"><h2>AI가 생성한 유사도 검색 기준</h2><dl>{['top','bottom','outer'].map(key=><div key={key}><dt>{labels[key]}</dt><dd>{result.search_queries[key]||(selected?.category===key?'직접 선택한 옷을 사용해 유사도 검색을 하지 않았습니다.':'이번 코디에서는 검색하지 않았습니다.')}</dd></div>)}</dl></section>}
     {result.reason&&result.outfits?.length>0&&<section className="criteria"><h2>추천 이유</h2><p>{result.reason}</p></section>}
     {result.outfits?.map((outfit,index)=><section className="outfit" key={outfit.id||index}><h2>추천 코디 {index+1}</h2><p>{outfit.summary}</p><div className="match-grid">{outfit.items.map(item=><Card key={item.id} item={item} selected={selected?.id===item.id} recommendation actions={exhausted&&itemActions(item)}/>)}</div></section>)}
    </>}</div>
    {attempts.length>0&&<div className="retry"><button className="primary" disabled={busy||!sameConditions||remaining<=0} aria-busy={busy||undefined} onClick={retry}>{busy?'다른 코디를 찾고 있어요…':`다른 코디 추천받기 (${remaining}회 남음)`}</button>
     <small>{busy?'추천이 끝날 때까지 다시 받을 수 없습니다.':remaining<=0?'다시 받기 횟수를 모두 사용했습니다.':!sameConditions?'요청이 바뀌었습니다. \'코디 제안 받기\'로 새로 추천받아 주세요.':'같은 요청으로, 앞서 받은 코디와 완전히 같지 않은 코디를 추천합니다.'}</small></div>}
    {exhausted&&<section className="refine" aria-label="조건 바꿔 새로 추천받기"><h2>마음에 드는 코디가 없나요?</h2><p>코디의 옷마다 '이 옷 빼기'나 '이 옷 넣기'를 고른 뒤 새로 추천받아 보세요. 요청 문장을 바꿔도 좋아요.</p>
     <p>{selected?<>기준 옷: <strong>{selected.name}</strong></>:'기준 옷 없음'} · 뺀 옷 {excluded.length}벌</p>
     <button className="primary" disabled={busy||!query.trim()||!location.trim()} onClick={restart}>이 조건으로 새로 추천받기</button></section>}
   </section>
   <footer>사진 링크는 10분간 유효합니다. 사진이 만료되면 옷장을 새로고침해 주세요.</footer>
  </main>
 </div>;
}
if(document.getElementById('root'))createRoot(document.getElementById('root')).render(<App/>);
