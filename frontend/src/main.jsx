import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {readOutfitResponse} from './api';
import './style.css';

const labels={top:'상의',bottom:'하의',outer:'외투',recommend:'추천 받기'};
const stages={review:'코디 요청 확인',weather:'날씨 조회',plan:'코디 생성',combine:'코디 조합'};
const statusLabels={pending:'대기',running:'진행 중…',completed:'완료',error:'실패',stopped:'중단'};
function Photo({item}){
 const [failed,setFailed]=useState(false);
 useEffect(()=>setFailed(false),[item.photo_url]);
 return item.photo_url&&!failed?<img src={item.photo_url} alt={item.name||'의류'} loading="lazy" referrerPolicy="no-referrer" onError={()=>setFailed(true)}/>:<span>{failed?'사진을 불러올 수 없습니다':'사진 없음'}</span>;
}
function Card({item,selected,onSelect,busy,recommendation=false}){
 return <article className={'card'+(selected?' selected':'')}>
  {onSelect?<button className="image" disabled={busy} aria-label={`${item.name} 선택`} aria-pressed={selected} onClick={()=>onSelect(item)}><Photo item={item}/></button>:<div className="image"><Photo item={item}/></div>}
  <div className="info"><span className="eyebrow">{labels[item.category]}</span><h3>{item.name||'이름 없는 옷'}</h3>
   <div className="detail">{[item.color,item.material].filter(Boolean).join(' · ')}</div>
   {selected&&<div className="badge">선택한 옷</div>}
   {recommendation&&<div className="score">{Number.isFinite(item.similarity)?`유사도 ${(item.similarity*100).toFixed(1)}%`:selected?'유사도 계산 대상 아님':'유사도 정보 없음'}</div>}
   {item.storage_location&&<div className="detail">보관 위치 {item.storage_location}</div>}
  </div>
 </article>;
}
export function App(){
 const [view,setView]=useState('top'),[clothes,setClothes]=useState([]),[page,setPage]=useState(0);
 const [loading,setLoading]=useState(true),[loadError,setLoadError]=useState(''),[reload,setReload]=useState(0);
 const [selected,setSelected]=useState(null),[location,setLocation]=useState('서울'),[query,setQuery]=useState('');
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[progress,setProgress]=useState(null),[result,setResult]=useState(null);
 const queryRef=useRef(null),requestRef=useRef(null),needsFocus=useRef(false);
 useEffect(()=>{if(!busy&&needsFocus.current){queryRef.current?.focus();needsFocus.current=false;}},[busy]);
 useEffect(()=>{const controller=new AbortController();setLoading(true);setLoadError('');
  fetch('/api/clothes',{signal:controller.signal}).then(async response=>{const data=await response.json();if(!response.ok)throw new Error(data.error||'옷장을 불러오지 못했습니다.');return data;})
   .then(data=>{setClothes(data.clothes);setPage(0);}).catch(error=>{if(error.name!=='AbortError')setLoadError(error.message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
  return ()=>controller.abort();
 },[reload]);
 useEffect(()=>()=>requestRef.current?.abort(),[]);
 function navigate(key){setView(key);setPage(0);}
 function select(item){if(busy)return;setSelected(current=>current?.id===item?.id?null:item);setResult(null);setProgress(null);setMessage('');}
 async function submit(event){
  event.preventDefault();if(requestRef.current)return;
  const controller=new AbortController();requestRef.current=controller;setBusy(true);setResult(null);setProgress({});setMessage('코디 추천을 시작합니다…');
  try{
   const response=await fetch('/api/outfit',{method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json',Accept:'application/x-ndjson'},body:JSON.stringify({query:query.trim(),location:location.trim(),selected_clothing_id:selected?.id||null})});
   const data=await readOutfitResponse(response,event=>{if(!Object.hasOwn(stages,event.stage))return;setProgress(old=>({...old,[event.stage]:event.status}));setMessage(`${stages[event.stage]} · ${statusLabels[event.status]}`);});
   if(!response.ok||data.error||data.status==='needs_clarification'){if(data.status==='needs_clarification')needsFocus.current=true;throw new Error(data.error||data.message||'요청에 실패했습니다.');}
   setResult(data);setMessage(data.outfits?.length?`${data.outfits.length}개의 코디를 추천했습니다.`:'조건에 맞는 코디를 만들 옷이 부족합니다. 요청이나 선택한 옷을 바꿔 주세요.');
  }catch(error){if(error.name!=='AbortError'){setMessage(error.message);setProgress(old=>Object.fromEntries(Object.keys(stages).map(key=>[key,['completed','error'].includes(old?.[key])?old[key]:'stopped'])));}}
  finally{requestRef.current=null;setBusy(false);}
 }
 const visible=clothes.filter(item=>item.category===view),pages=Math.ceil(visible.length/8);
 return <div className="app-shell">
  <aside className="sidebar"><a className="brand" href="#" onClick={event=>{event.preventDefault();navigate('top');}}>W<span>WARDROBE<small>나의 일상, 나의 옷장</small></span></a>
   <div className="nav-label">내 옷장</div><nav aria-label="주 메뉴">{Object.entries(labels).map(([key,label])=><button key={key} aria-current={view===key?'page':undefined} onClick={()=>navigate(key)}><span>{label}</span>{key!=='recommend'&&<small>{clothes.filter(item=>item.category===key).length}</small>}{key==='recommend'&&busy&&<small>진행 중</small>}</button>)}</nav>
   <div className="sidebar-note">가지고 있는 옷으로<br/>오늘의 새로운 조합을.</div>
  </aside>
  <main><div className="topline">MY PERSONAL WARDROBE <span>나만의 스타일 기록</span></div>
   <section hidden={view==='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">COLLECTION</div><h1>{labels[view]}</h1><p>함께 입고 싶은 옷을 선택하고 코디를 추천받아 보세요.</p></div><button onClick={()=>setReload(n=>n+1)} disabled={loading}>새로고침</button></header>
    {selected&&<div className="selection"><span>선택한 {labels[selected.category]} · <strong>{selected.name}</strong></span><button className="primary" onClick={()=>navigate('recommend')}>이 옷으로 추천 받기</button><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></div>}
    <div role="status">{loading?'옷장을 불러오는 중…':loadError||`${visible.length}벌의 ${labels[view]}`}</div>
    {loadError&&<button onClick={()=>setReload(n=>n+1)}>다시 시도</button>}
    <div className="wardrobe-grid" aria-busy={loading}>{!loading&&!loadError&&visible.slice(page*8,page*8+8).map(item=><Card key={item.id} item={item} selected={selected?.id===item.id} onSelect={select} busy={busy}/>)}</div>
    {!loading&&!loadError&&!visible.length&&<div className="empty">등록된 {labels[view]}가 없습니다.</div>}
    {pages>1&&<div className="pagination"><button disabled={page===0} onClick={()=>setPage(n=>n-1)}>이전</button><span>{page+1} / {pages}</span><button disabled={page>=pages-1} onClick={()=>setPage(n=>n+1)}>다음</button></div>}
   </section>
   <section hidden={view!=='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">YOUR DAILY STYLING</div><h1>오늘은 무엇을 입을까요?</h1><p>날씨와 일정에 맞춰, 내 옷장에서 찾는 오늘의 코디.</p></div></header>
    <div className="prompt-panel"><h2>어떤 코디를 찾고 있나요?</h2>
     <div className="selection">{selected?<><span>선택한 {labels[selected.category]} · <strong>{selected.name}</strong></span><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></>:<span>왼쪽 옷장에서 옷을 선택하거나, 바로 추천을 요청하세요.</span>}</div>
     <form onSubmit={submit}><label htmlFor="location">지역</label><input id="location" required maxLength={200} value={location} disabled={busy} onChange={e=>setLocation(e.target.value)}/><label htmlFor="query">코디 요청</label><textarea id="query" ref={queryRef} required maxLength={2000} value={query} disabled={busy} onChange={e=>setQuery(e.target.value)} placeholder="예: 내일 출근할 때 입을 단정하고 편한 코디를 추천해 줘"/><button className="primary" disabled={busy||!query.trim()||!location.trim()}>{busy?'코디를 만들고 있어요…':'코디 제안 받기'}</button></form>
    </div>
    <p className="result-status" role="status" aria-live="polite">{message}</p>
    {progress&&<ol className="progress" aria-label="코디 추천 진행 상황">{Object.entries(stages).map(([key,label])=><li key={key} data-status={progress[key]||'pending'}><span>{progress[key]==='completed'?'✓':progress[key]==='running'?'●':'○'} {label}</span><small>{statusLabels[progress[key]||'pending']}</small></li>)}</ol>}
    <div aria-busy={busy}>{result&&<>
     {result.search_queries&&<section className="criteria"><h2>AI가 생성한 유사도 검색 기준</h2><dl>{['top','bottom','outer'].map(key=><div key={key}><dt>{labels[key]}</dt><dd>{result.search_queries[key]||(selected?.category===key?'직접 선택한 옷을 사용해 유사도 검색을 하지 않았습니다.':'이번 코디에서는 검색하지 않았습니다.')}</dd></div>)}</dl></section>}
     {result.outfits?.map((outfit,index)=><section className="outfit" key={outfit.id||index}><h2>추천 코디 {index+1}</h2><p>{outfit.reason}</p><div className="match-grid">{outfit.items.map(item=><Card key={item.id} item={item} selected={selected?.id===item.id} recommendation/>)}</div></section>)}
     <p className="detail">추천 ID: {result.recommendation_id}</p>
    </>}</div>
   </section>
   <footer>사진 링크는 10분간 유효합니다. 사진이 만료되면 옷장을 새로고침해 주세요.</footer>
  </main>
 </div>;
}
if(document.getElementById('root'))createRoot(document.getElementById('root')).render(<App/>);
