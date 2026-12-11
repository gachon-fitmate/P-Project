import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {readOutfitResponse} from './api';
import {useVoice} from './useVoice';
import {quick} from './voice';
import {Mirror,useMirror} from './mirror';
import {alikeOf,ClosetMap,DemoDoor,demoMove,fetchDemo,fetchStrangers,Inbox,isReal,lightUp,Register,sayKnown,startRegistering} from './service';
import './style.css';

const labels={top:'상의',bottom:'하의',outer:'외투',closet:'옷장 칸',inbox:'확인할 옷',register:'옷 등록',recommend:'추천 받기'},categories=['top','bottom','outer'];
const stages={review:'코디 요청 확인',weather:'날씨 조회',plan:'어울리는 옷 찾기'};
const statusLabels={pending:'대기',running:'진행 중…',completed:'완료',error:'실패',stopped:'중단'};
// storage_location: 칸 번호(1~8)면 옷장 안, 비어 있으면 옷장 밖. 다른 번호는 서버(assistant.wardrobe)가 비운다
const placeOf=location=>location?`${location}번 칸`:'옷장 밖';
// DB 이름은 top-06 같은 코드라서 화면과 음성에는 '베이지 스웨터'처럼 부른다. 분석 전이라 색·종류가 없으면 '상의'
const titleOf=item=>item.clothing_type?[item.color,item.clothing_type].filter(Boolean).join(' '):/^(top|bottom|outer)-/.test(item.name||'')?labels[item.category]:item.name||'이름 없는 옷';
const topic=word=>word+((word.charCodeAt(word.length-1)-0xAC00)%28>0?'은':'는');
const whereIs=item=>`${topic(titleOf(item))} ${item.storage_location?`${item.storage_location}번 칸에 있어요.`:'옷장 밖에 있어요.'}`;
async function fetchClothes(signal){const response=await fetch('/api/clothes',{signal});const data=await response.json();if(!response.ok)throw new Error(data.error||'옷장을 불러오지 못했습니다.');return data.clothes;}
function Photo({item}){
 const [failed,setFailed]=useState(false);
 useEffect(()=>setFailed(false),[item.photo_url]);
 return item.photo_url&&!failed?<img src={item.photo_url} alt={titleOf(item)} loading="lazy" referrerPolicy="no-referrer" onError={()=>setFailed(true)}/>:<span>{failed?'사진을 불러올 수 없습니다':'사진 없음'}</span>;
}
function Card({item,selected,onSelect,busy,number,place}){
 return <article className={'card'+(selected?' selected':'')}>
  {onSelect?<button className="image" disabled={busy} aria-label={`${titleOf(item)} 선택`} aria-pressed={selected} onClick={()=>onSelect(item)}><Photo item={item}/></button>:<div className="image"><Photo item={item}/></div>}
  <div className="info"><span className="eyebrow">{labels[item.category]}</span><h3>{number&&`${number}번 `}{titleOf(item)}</h3>
   <div className="detail">{[item.clothing_type?item.name:item.color,item.material].filter(Boolean).join(' · ')}</div>
   {selected&&<div className="badge">선택한 옷</div>}
   {number&&Number.isFinite(item.similarity)&&<div className="score">유사도 {(item.similarity*100).toFixed(1)}%</div>}
   {(place||'storage_location' in item)&&<div className={place?'place':'detail'}>{place||placeOf(item.storage_location)}</div>}
  </div>
 </article>;
}
const phases={off:'꺼짐',idle:'"헤이 핏메이트"라고 불러 주세요',listening:'듣고 있어요',busy:'생각하고 있어요',speaking:'대답하고 있어요',live:'대화하고 있어요'};
function VoiceBar({voice}){
 const {supported,phase,heard,reply,problem,realtime,start,stop,talk,choose}=voice;
 return <section className="voice" data-phase={phase} aria-label="음성 명령">
  <button className="orb" aria-label="말하기" disabled={!supported||['off','listening','live'].includes(phase)} onClick={talk}/>
  <div className="voice-text"><strong>{supported?phases[phase]:'이 브라우저에서는 마이크를 쓸 수 없습니다. 크롬에서 https 주소로 열어 주세요.'}</strong>
   {heard&&phase!=='off'&&<p className="heard">{heard}</p>}{reply&&<p className="reply">{reply}</p>}{problem&&<p role="alert">{problem}</p>}</div>
  {supported&&realtime!==null&&<label className="realtime"><input type="checkbox" checked={realtime} onChange={event=>choose(event.target.checked)}/> 실시간 대화(시험판)</label>}
  {supported&&(phase==='off'?<button className="primary" onClick={()=>start()}>음성 켜기</button>:<button onClick={stop}>음성 끄기</button>)}
 </section>;
}
export function App(){
 const [view,setView]=useState('top'),[clothes,setClothes]=useState([]),[page,setPage]=useState(0);
 const [loading,setLoading]=useState(true),[loadError,setLoadError]=useState(''),[reload,setReload]=useState(0);
 const [selected,setSelected]=useState(null),[location,setLocation]=useState('서울'),[query,setQuery]=useState('');
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[progress,setProgress]=useState(null),[result,setResult]=useState(null);
 const [chosen,setChosen]=useState({}),[places,setPlaces]=useState(null); // 종류별로 고른 옷, 그 옷들의 칸 번호(고른 뒤 새로 조회)
 const queryRef=useRef(null),requestRef=useRef(null),needsFocus=useRef(false);
 useEffect(()=>{if(!busy&&needsFocus.current){queryRef.current?.focus();needsFocus.current=false;}},[busy]);
 useEffect(()=>{const controller=new AbortController();setLoading(true);setLoadError('');
  fetchClothes(controller.signal).then(data=>{setClothes(data);setPage(0);}).catch(error=>{if(error.name!=='AbortError')setLoadError(error.message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
  return ()=>controller.abort();
 },[reload]);
 useEffect(()=>()=>requestRef.current?.abort(),[]);
 const [real,setReal]=useState(null);
 useEffect(()=>{isReal().then(setReal);},[]);
 const [strangers,setStrangers]=useState([]),[lit,setLit]=useState(false),[target,setTarget]=useState(null),[asked,setAsked]=useState(null),[open,setOpen]=useState(null),[note,setNote]=useState(''),register=useRef(null);
 function navigate(key){if(key==='register'){openRegister(null);return;}if(view==='register'&&key!=='register')setReload(n=>n+1);setView(key);setPage(0);} // 등록하고 나오면 새 옷이 보이게 다시 불러온다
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
   tellStep(slot?`안쪽 카메라: ${slot}번 칸에 옷이 걸렸습니다.`:'안쪽 카메라: 빈 칸이 없어 칸은 모릅니다.');await pause();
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
  if(done&&item.demo)tellStep(`사용자: 이미 등록된 ${titleOf(known)}. 진짜 옷이라면 문 카메라 기록과 DB 위치${item.slot?`(${item.slot}번 칸)`:''}가 이 옷으로 바뀝니다. 시연이라 DB 는 그대로입니다.`);
  const text=done?`${titleOf(known)}, 이미 등록된 옷으로 바로잡을게요.`:'바로잡지 못했어요. 옷이 나갔는지 확인해 주세요.';
  setNote(text);return text+(done&&list?.length?` ${askKnown(list)}`:'');
 }
 /** 옷장 칸 화면의 내용을 새로 받는다. 문 카메라가 기록한 입출고가 여기로 들어온다 */
 async function refreshCloset(){const [data,unknown]=await Promise.all([fetchClothes(),fetchStrangers()]);setClothes(data);setStrangers(unknown);return {data,unknown};}
 useEffect(()=>{if(view!=='closet')return;const look=()=>refreshCloset().then(()=>setLoadError(''),error=>setLoadError(error.message));look();const timer=setInterval(look,10000);return ()=>clearInterval(timer);},[view]);
 function select(item){if(busy)return;setSelected(current=>current?.id===item?.id?null:item);setResult(null);setProgress(null);setMessage('');}
 function submit(event){event.preventDefault();request(query);}
 /** 추천 결과를 돌려준다. 실패하면 {error}. worn: 사용자가 입기로 정한 옷(종류마다 한 벌), only: 이 종류만 찾는다 */
 async function request(text,worn=selected?[selected]:[],only=null){
  if(requestRef.current)return {error:'지금 코디를 찾고 있어요. 조금만 기다려 주세요.'};
  const controller=new AbortController();requestRef.current=controller;setBusy(true);setResult(null);setProgress({});setMessage('코디 추천을 시작합니다…');
  try{
   const response=await fetch('/api/picks',{method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json',Accept:'application/x-ndjson'},body:JSON.stringify({query:text.trim()+(worn.length>1?` (이미 정한 옷: ${worn.map(titleOf).join(', ')})`:''),location:location.trim(),selected_clothing_id:worn[0]?.id||null})});
   const data=await readOutfitResponse(response,event=>{if(!Object.hasOwn(stages,event.stage))return;setProgress(old=>({...old,[event.stage]:event.status}));setMessage(`${stages[event.stage]} · ${statusLabels[event.status]}`);});
   if(!response.ok||data.error||data.status==='needs_clarification'){if(data.status==='needs_clarification')needsFocus.current=true;throw new Error(data.error||data.message||'요청에 실패했습니다.');}
   // 추천 응답에는 색과 종류가 없어 옷장 목록에서 채운다
   const full=item=>{const known=clothes.find(one=>one.id===item.id);return {...known,...item,storage_location:known?.storage_location};},fixed=data.selected_clothing&&full(data.selected_clothing);
   data.worn=fixed?[fixed,...worn.slice(1)]:[]; // 추천은 한 벌만 기준으로 받으므로 나머지 정한 옷은 여기서 고른 것으로 둔다
   for(const key of categories)data.matches[key]=only&&key!==only||data.worn.some(item=>item.category===key)?[]:data.matches[key].map(full);
   setChosen(Object.fromEntries(data.worn.map(item=>[item.category,item])));setPlaces(null);
   setResult(data);setMessage(groupsOf(data).length?'종류마다 한 벌씩 골라 주세요.':'조건에 맞는 코디를 만들 옷이 부족합니다. 요청이나 선택한 옷을 바꿔 주세요.');
   return data;
  }catch(error){if(error.name!=='AbortError'){setMessage(error.message);setProgress(old=>Object.fromEntries(Object.keys(stages).map(key=>[key,['completed','error'].includes(old?.[key])?old[key]:'stopped'])));}return {error:error.message};}
  finally{requestRef.current=null;setBusy(false);}
 }
 const visible=clothes.filter(item=>item.category===view),pages=Math.ceil(visible.length/8);
 const groupsOf=data=>categories.filter(key=>data?.matches[key].length),groups=groupsOf(result);
 // 손을 대지 않고 고르므로 다음에 고를 종류(다 골랐으면 오늘의 코디)로 화면을 옮긴다
 useEffect(()=>{if(result&&groups.length)document.getElementById(`pick-${groups.find(key=>!chosen[key])||'done'}`)?.scrollIntoView?.({behavior:'smooth',block:'center'});},[result,chosen]);
 /** 고른 옷을 반영하고 다음에 할 말을 돌려준다: 남은 종류 묻기, 다 골랐으면 위치 안내. */
 async function choose(picks){
  const next={...chosen,...picks};setChosen(next);
  return ask(result,next)||locate(next);
 }
 function ask(data,picked){
  const key=groupsOf(data).find(name=>!picked[name]);
  return key&&`${labels[key]}를 골라 주세요. ${data.matches[key].map((item,index)=>`${index+1}번 ${titleOf(item)}`).join(', ')}.`;
 }
 /** 물어본 옷들의 위치. 하나뿐이면 그 종류 화면도 보여 준다 */
 async function find(ids){
  const data=await fetchClothes(),found=ids.map(id=>data.find(item=>item.id===id)).filter(Boolean).slice(0,3);setClothes(data);
  if(!found.length)return '그런 옷은 찾지 못했어요. 색이나 종류로 다시 말씀해 주세요.';
  if(found.length===1&&found[0].storage_location)navigate('closet');
  const on=await lightUp(found.map(item=>Number(item.storage_location)).filter(Boolean));
  return found.map(whereIs).join(' ')+(on?' 그 칸에 불을 켰어요.':'');
 }
 /** 말로 정한 옷들. 말로 정하지 않았으면 화면에서 눌러 둔 옷을 쓴다(지난번에 말로 정한 옷은 푼다) */
 async function wear(ids){
  if(!ids.length){if(selected?.spoken)setSelected(null);return selected&&!selected.spoken?[selected]:[];}
  let list=clothes;if(ids.some(id=>!list.some(item=>item.id===id)))setClothes(list=await fetchClothes());
  const worn=ids.map(id=>list.find(item=>item.id===id)).filter(Boolean);
  setSelected(worn.length?{...worn[0],spoken:true}:null);return worn;
 }
 async function locate(picked){
  setPlaces(null);setLit(false);
  try{
   const data=await fetchClothes(),found=Object.fromEntries(data.map(item=>[item.id,item.storage_location]));
   setClothes(data);setPlaces(found);
   const on=await lightUp(categories.map(key=>Number(found[picked[key]?.id])).filter(Boolean));setLit(on);
   return categories.filter(key=>picked[key]).map(key=>whereIs({...picked[key],storage_location:found[picked[key].id]})).join(' ')+(on?' 그 칸에 불을 켰어요.':'');
  }catch{setPlaces({error:'위치를 확인하지 못했습니다'});return '옷 위치를 확인하지 못했어요. 잠시 뒤에 어디 있는지 다시 물어봐 주세요.';}
 }
 async function obey(order,say){ // 음성 명령 → 화면 조작, 돌려준 문장을 읽어 준다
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
   const worn=await wear(order.clothes||[]),twins=worn.filter((item,index)=>worn.some((one,at)=>at!==index&&one.category===item.category));
   if(twins.length){setSelected(null);return `어느 옷을 입으실 건가요? ${twins.map(titleOf).join(', ')} 중에서 말씀해 주세요.`;} // 한 종류에 두 벌은 못 정한다
   navigate('recommend');setQuery(order.query);say(order.say||'코디를 찾아볼게요.');
   const data=await request(order.query,worn,worn.some(item=>item.category===order.category)?null:order.category);
   if(data.error)return data.error;
   if(!groupsOf(data).length)return '조건에 맞는 옷이 부족해요. 다르게 말씀해 주세요.';
   return `${data.worn.length?`${data.worn.map(titleOf).join(', ')}에 `:''}어울리는 옷을 찾았어요. ${ask(data,{})}`; // 추천 이유는 길어서 화면으로만 보여 준다
  }
  if(order.type==='pick'||order.type==='where'){
   if(!groups.length)return '먼저 코디를 추천받아 주세요. 내일 입을 옷 추천해줘처럼 말씀하시면 돼요.';
   navigate('recommend');
   if(order.type==='where')return ask(result,chosen)||locate(chosen);
   const picks={};
   for(const {category,number} of order.picks){
    const key=category||groups.find(name=>!chosen[name]&&!picks[name]);
    if(!key)return '어느 옷을 바꿀까요? 상의 2번처럼 말씀해 주세요.';
    const item=groups.includes(key)&&result.matches[key][number-1];
    if(!item)return groups.includes(key)?`${labels[key]}는 ${result.matches[key].length}번까지 있어요.`:`고를 수 있는 ${labels[key]}가 없어요.`;
    picks[key]=item;
   }
   return choose(picks);
  }
  return '잘 못 알아들었어요. 상의 보여줘, 또는 내일 입을 옷 추천해줘처럼 말씀해 주세요.';
 }
 // 최근 대화. "더 따뜻한 걸로"처럼 이어지는 말을 알아듣게 GPT 에 함께 보낸다. 5분 쉬면 새 대화다
 const talks=useRef({at:0,turns:[]});
 function onScreen(){ // GPT 에 알려 줄 지금 화면
  const inbox=strangers?.map((item,index)=>`${index+1}번 ${item.result} ${item.slot?`${item.slot}번 칸`:'칸 모름'}`).join(', ');
  const worn=result?.worn.length?result.worn:selected?[selected]:[];
  return `[확인할 옷] ${inbox||'없음'}`+(worn.length?`\n[정한 옷] ${worn.map(titleOf).join(', ')}`:'')+(groups.length?`\n[추천 중] ${groups.map(key=>`${labels[key]} ${result.matches[key].map((item,index)=>`${index+1}번 ${titleOf(item)}${chosen[key]?.id===item.id?'(고름)':''}`).join(' ')}`).join(' / ')}`:'');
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
 const voice=useVoice(assist),[mirror,openCloset]=useMirror(voice.phase,busy||view==='register');
 return <div className="app-shell">
  {mirror&&<Mirror problem={voice.problem} onOpen={openCloset}/>}
  <aside className="sidebar"><a className="brand" href="#" onClick={event=>{event.preventDefault();navigate('top');}}>W<span>WARDROBE<small>나의 일상, 나의 옷장</small></span></a>
   <div className="nav-label">내 옷장</div><nav aria-label="주 메뉴">{Object.entries(labels).map(([key,label])=><button key={key} aria-current={view===key?'page':undefined} onClick={()=>navigate(key)}><span>{label}</span>{key==='inbox'&&strangers?.length>0&&<small className="unread">{strangers.length}</small>}{categories.includes(key)&&<small>{clothes.filter(item=>item.category===key).length}</small>}{key==='recommend'&&busy&&<small>진행 중</small>}</button>)}</nav>
   <div className="sidebar-note">가지고 있는 옷으로<br/>오늘의 새로운 조합을.</div>
  </aside>
  <main><div className="topline">MY PERSONAL WARDROBE <span>나만의 스타일 기록</span></div>
   {view==='inbox'&&<section><header className="page-heading"><div><div className="eyebrow">INBOX</div><h1>확인할 옷</h1><p>문 카메라가 알아보지 못한 옷이 여기에 쌓입니다. 원할 때 답해 주세요. 옷이 나가면 목록에서 빠집니다.</p></div></header>{demo.length>0&&<DemoDoor steps={steps} busy={moving} onIn={demoIn}/>}{note&&<p role="status">{note}</p>}<Inbox busy={moving} onOut={demoOut} strangers={strangers} clothes={clothes} titleOf={titleOf} open={open} onOpen={garment=>openKnown(strangers.find(item=>item.garment===garment))} onKnown={settle} onRegister={openRegister}/></section>}
   {view==='register'&&<Register key={target||'new'} target={target} onGuide={voice.tell} control={register}/>}
   {view==='closet'&&<section><header className="page-heading"><div><div className="eyebrow">CLOSET</div><h1>옷장 칸</h1><p>옷이 드나들면 10초 안에 바뀝니다.</p></div></header>{loadError&&<p role="alert">{loadError}</p>}<ClosetMap clothes={clothes} strangers={strangers} titleOf={titleOf} onCheck={()=>navigate('inbox')}/></section>}
   <section hidden={!categories.includes(view)}>
    <header className="page-heading"><div><div className="eyebrow">COLLECTION</div><h1>{labels[view]}</h1><p>함께 입고 싶은 옷을 선택하고 코디를 추천받아 보세요.</p></div><button onClick={()=>setReload(n=>n+1)} disabled={loading}>새로고침</button></header>
    {selected&&<div className="selection"><span>선택한 {labels[selected.category]} · <strong>{titleOf(selected)}</strong></span><button className="primary" onClick={()=>navigate('recommend')}>이 옷으로 추천 받기</button><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></div>}
    <div role="status">{loading?'옷장을 불러오는 중…':loadError||`${visible.length}벌의 ${labels[view]}`}</div>
    {loadError&&<button onClick={()=>setReload(n=>n+1)}>다시 시도</button>}
    <div className="wardrobe-grid" aria-busy={loading}>{!loading&&!loadError&&visible.slice(page*8,page*8+8).map(item=><Card key={item.id} item={item} selected={selected?.id===item.id} onSelect={select} busy={busy}/>)}</div>
    {!loading&&!loadError&&!visible.length&&<div className="empty">등록된 {labels[view]}가 없습니다.</div>}
    {pages>1&&<div className="pagination"><button disabled={page===0} onClick={()=>setPage(n=>n-1)}>이전</button><span>{page+1} / {pages}</span><button disabled={page>=pages-1} onClick={()=>setPage(n=>n+1)}>다음</button></div>}
   </section>
   <section hidden={view!=='recommend'}>
    <header className="page-heading"><div><div className="eyebrow">YOUR DAILY STYLING</div><h1>오늘은 무엇을 입을까요?</h1><p>날씨와 일정에 맞춰, 내 옷장에서 찾는 오늘의 코디.</p></div></header>
    <div className="prompt-panel"><h2>어떤 코디를 찾고 있나요?</h2>
     <div className="selection">{selected?<><span>선택한 {labels[selected.category]} · <strong>{titleOf(selected)}</strong></span><button disabled={busy} onClick={()=>select(null)}>선택 해제</button></>:<span>왼쪽 옷장에서 옷을 선택하거나, 바로 추천을 요청하세요.</span>}</div>
     <form onSubmit={submit}><label htmlFor="location">지역</label><input id="location" required maxLength={200} value={location} disabled={busy} onChange={e=>setLocation(e.target.value)}/><label htmlFor="query">코디 요청</label><textarea id="query" ref={queryRef} required maxLength={2000} value={query} disabled={busy} onChange={e=>setQuery(e.target.value)} placeholder="예: 내일 출근할 때 입을 단정하고 편한 코디를 추천해 줘"/><button className="primary" disabled={busy||!query.trim()||!location.trim()}>{busy?'코디를 만들고 있어요…':'코디 제안 받기'}</button></form>
    </div>
    <p className="result-status" role="status" aria-live="polite">{message}</p>
    {progress&&<ol className="progress" aria-label="코디 추천 진행 상황">{Object.entries(stages).map(([key,label])=><li key={key} data-status={progress[key]||'pending'}><span>{progress[key]==='completed'?'✓':progress[key]==='running'?'●':'○'} {label}</span><small>{statusLabels[progress[key]||'pending']}</small></li>)}</ol>}
    <div aria-busy={busy}>{result&&<>
     <section className="criteria"><h2>AI가 생성한 유사도 검색 기준</h2><p>{result.plan.reason}</p><dl>{categories.map(key=><div key={key}><dt>{labels[key]}</dt><dd>{result.worn.some(item=>item.category===key)?'직접 선택한 옷을 사용해 유사도 검색을 하지 않았습니다.':result.plan[key]?[result.plan[key].clothing_type,result.plan[key].style,...result.plan[key].details].join('. '):'이번 코디에서는 검색하지 않았습니다.'}</dd></div>)}</dl></section>
     {result.worn.length>0&&<section className="outfit" aria-label="정한 옷"><h2>정한 옷</h2><div className="match-grid">{result.worn.map(item=><Card key={item.id} item={item}/>)}</div></section>}
     {groups.map(key=><section className="outfit" id={`pick-${key}`} key={key}><h2>{labels[key]} 고르기</h2><div className="match-grid">{result.matches[key].map((item,index)=><Card key={item.id} item={item} number={index+1} selected={chosen[key]?.id===item.id} onSelect={()=>choose({[key]:item})}/>)}</div></section>)}
     {groups.length>0&&groups.every(key=>chosen[key])&&<section className="outfit" id="pick-done" aria-label="오늘의 코디"><h2>오늘의 코디</h2>{lit&&<p>옷이 있는 칸에 불을 켰습니다.</p>}<div className="match-grid">{categories.filter(key=>chosen[key]).map(key=><Card key={key} item={chosen[key]} place={places?places.error||placeOf(places[chosen[key].id]):'위치 확인 중…'}/>)}</div></section>}
    </>}</div>
   </section>
   {real===false&&<form className="link-closet" action="/" onSubmit={()=>localStorage.setItem('linked','1')}><label htmlFor="closet-key">실제 옷장 연결</label><p>실제 옷장의 key 를 넣으면 거기 걸린 옷으로 추천받고, 고른 옷의 칸에 LED 가 켜집니다.</p>{new URLSearchParams(window.location.search).has('key')&&<p role="alert">key 가 맞지 않습니다.</p>}<input id="closet-key" name="key" type="password" autoComplete="off" required/><button className="primary">연결</button></form>}
   {real&&localStorage.getItem('linked')&&<p className="link-closet">실제 옷장에 연결됨 · <a href="/?leave" onClick={()=>localStorage.removeItem('linked')}>내 앱 옷장으로 돌아가기</a></p>}
   <footer>사진 링크는 10분간 유효합니다. 사진이 만료되면 옷장을 새로고침해 주세요.</footer>
  </main>
  <VoiceBar voice={voice}/>
 </div>;
}
if(document.getElementById('root'))createRoot(document.getElementById('root')).render(<App/>);
