import React,{useEffect,useRef,useState} from 'react';

// 태블릿 앱(android/)으로 열었거나 주소에 ?mirror 가 있으면 평소에는 거울이다
export const isMirror=()=>/FitmateMirror/.test(navigator.userAgent)||new URLSearchParams(location.search).has('mirror');
export const BACK=60000; // 조용히 이만큼 지나면 다시 거울

/** 전면 카메라를 좌우로 뒤집어 화면 가득 보여 준다. 영상은 이 기기를 떠나지 않는다. 거울이 닫히면 카메라도 꺼진다(옷 등록이 카메라를 쓴다) */
export function Mirror({problem,onOpen}){
 const video=useRef(null),[blind,setBlind]=useState('');
 useEffect(()=>{
  let stream,gone=false;
  (async()=>{
   try{
    stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:'user',width:{ideal:1920},height:{ideal:1080}}});
    if(gone)return stream.getTracks().forEach(track=>track.stop());
    stream.getVideoTracks()[0].onended=()=>setBlind('카메라가 꺼졌습니다. 화면을 누르면 옷장이 열립니다.');
    video.current.srcObject=stream;await video.current.play();
   }catch(error){if(!gone)setBlind(error.name==='NotAllowedError'?'카메라 사용을 허용해 주세요. 화면을 누르면 옷장이 열립니다.':'카메라를 켜지 못했습니다. 화면을 누르면 옷장이 열립니다.');}
  })();
  return ()=>{gone=true;stream?.getTracks().forEach(track=>{track.onended=null;track.stop();});};
 },[]);
 return <button className="mirror" aria-label="거울. 누르면 옷장이 열립니다" onClick={onOpen}>
  <video ref={video} autoPlay muted playsInline/>
  {blind||problem?<span role="alert">{blind||problem}</span>:<span className="hint">화면을 누르거나 "헤이 핏메이트"라고 불러 주세요</span>}
 </button>;
}
/** 거울이 보이는가. 만지거나 부르면 열리고, 할 일이 없는 채로 BACK 이 지나면 돌아온다 */
export function useMirror(phase,working){
 const [on,setOn]=useState(isMirror),resting=['idle','off'].includes(phase);
 useEffect(()=>{if(['listening','live'].includes(phase))setOn(false);},[phase]);
 useEffect(()=>{
  if(!isMirror()||on||working||!resting)return;
  let timer;const arm=()=>{clearTimeout(timer);timer=setTimeout(()=>setOn(true),BACK);},moves=['pointerdown','scroll','keydown'];
  arm();moves.forEach(name=>addEventListener(name,arm,true));
  return ()=>{clearTimeout(timer);moves.forEach(name=>removeEventListener(name,arm,true));};
 },[on,working,resting]);
 return [on,()=>setOn(false)];
}
