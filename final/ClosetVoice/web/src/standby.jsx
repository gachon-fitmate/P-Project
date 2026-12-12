import React, {useEffect, useRef, useState} from 'react';
import {fetchDoor} from './service';

// 아무도 안 쓰면 쉬는 화면으로 간다. 등록·추천 중에는 넘어가지 않는다
export const APP_IDLE=120000,MIRROR_IDLE=60000; // ms
// 호출어를 들은 때: 호출어 대기(idle)에서 다른 단계로 넘어감. 기기 안 인식기(wakeword.js)가 부르는 말을 들으면 listening 이 된다.
// 마이크를 켜는 동안(off → busy)은 아니다
const woke=(from,to)=>from!==to&&(from==='idle'&&to!=='off'||to==='live');

/** 쉬는 화면(카메라 끔) → 거울(앞면 카메라) → 앱.
 *  터치나 문 열림은 거울로, "헤이 핏메이트"는 바로 앱으로 간다. 음성을 놓쳐도 터치만으로 앱까지 갈 수 있다.
 *  phase: 음성 단계(useVoice), busy: 이 동안은 쉬는 화면으로 가지 않는다 */
export function useStandby({phase,busy}){
 const [mode,setMode]=useState('rest'),last=useRef(Date.now()),door=useRef(null),before=useRef(phase);
 const touch=()=>{last.current=Date.now();};
 const to=next=>{touch();setMode(next);};
 useEffect(()=>{if(woke(before.current,phase))to('app');else touch();before.current=phase;},[phase]);
 useEffect(()=>{
  window.addEventListener('pointerdown',touch);window.addEventListener('keydown',touch);
  return ()=>{window.removeEventListener('pointerdown',touch);window.removeEventListener('keydown',touch);};
 },[]);
 useEffect(()=>{
  const timer=setInterval(()=>{
   const quiet=Date.now()-last.current;
   if(mode==='app'&&!busy&&quiet>=APP_IDLE)setMode('rest');
   if(mode==='mirror'&&door.current!=='open'&&quiet>=MIRROR_IDLE)setMode('rest');
  },1000);
  return ()=>clearInterval(timer);
 },[mode,busy]);
 useEffect(()=>{ // 쉬는 중에 문이 열리면 거울을 켠다. 열려 있는 동안은 거울을 끄지 않는다
  if(mode==='app')return;
  let gone=false;
  const look=()=>fetchDoor().then(state=>{
   if(gone)return;
   if(state==='open'&&door.current!=='open'&&mode==='rest')to('mirror');
   door.current=state;
  });
  look();const timer=setInterval(look,2000);
  return ()=>{gone=true;clearInterval(timer);};
 },[mode]);
 return {mode,wake:()=>to('mirror'),open:()=>to('app')};
}

function Mirror({onOpen}){
 const video=useRef(null),[failed,setFailed]=useState(false);
 useEffect(()=>{
  let stream,gone=false;
  if(!navigator.mediaDevices?.getUserMedia){setFailed(true);return;}
  navigator.mediaDevices.getUserMedia({video:{facingMode:'user'},audio:false}).then(got=>{
   if(gone){got.getTracks().forEach(track=>track.stop());return;}
   stream=got;video.current.srcObject=got;
  },()=>setFailed(true));
  // 거울을 나가면 카메라를 바로 놓는다. 등록 화면이 같은 카메라를 써야 한다
  return ()=>{gone=true;stream?.getTracks().forEach(track=>track.stop());};
 },[]);
 return <section className="standby mirror" aria-label="거울">
  <video ref={video} autoPlay playsInline muted/>
  {failed&&<p className="standby-hint">카메라를 켤 수 없어 거울을 보여 줄 수 없습니다.</p>}
  <button className="primary" onClick={onOpen}>옷장 열기</button>
 </section>;
}

/** 사이트 전체를 전체 화면으로 해 주소창을 숨기고, 화면이 꺼지지 않게 한다. 둘 다 사용자가 누른 직후에만 허용된다.
 *  등록 화면은 이 사이트 안에서는 따로 전체 화면을 하지 않는다(메뉴가 가려지지 않게) */
export function fill(){
 if(!document.fullscreenElement)document.documentElement.requestFullscreen?.().catch(()=>{});
 navigator.wakeLock?.request('screen').catch(()=>{});
}

export function Standby({mode,onWake,onOpen}){
 if(mode==='app')return null;
 if(mode==='mirror')return <Mirror onOpen={()=>{fill();onOpen();}}/>;
 return <button className="standby rest" aria-label="화면 켜기" onClick={()=>{fill();onWake();}}>
  <span className="standby-hint">화면을 누르거나 "헤이 핏메이트"라고 불러 주세요</span>
 </button>;
}
