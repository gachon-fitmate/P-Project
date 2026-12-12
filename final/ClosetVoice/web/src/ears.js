// 마이크를 켜 두고 사람이 말한 부분만 잘라 낸다. 조용할 때는 아무것도 보내지 않는다.
const RATE=16000,FRAME=512; // 한 조각 32 ms
// ponytail: 소리 크기만 본다. 시끄러운 곳에서 자꾸 잘리면 이 값들을 맞추고, 그래도 안 되면 음성 감지 모델(Silero)로 바꾼다
const LOUDER=2.5,QUIETEST=.004; // 주변 소음의 몇 배면 말소리인가, 아무리 조용해도 이보다는 커야 한다(RMS)
const BEFORE=16,SILENCE=25,LONGEST=469,SHORTEST=5; // 조각 수: 말 시작 전 0.5초도 넣고, 0.8초 조용하면 끝, 길어도 15초, 0.16초보다 짧으면 잡음

/** 소리 조각을 차례로 넣으면 말이 시작될 때 onStart(), 끝나면 onEnd(말한 부분의 조각들, 잡음이면 null) */
export function cutter({onStart,onEnd}){
 let floor=null,recent=[],cut=null,loud=0,quiet=0;
 const reset=()=>{recent=[];cut=null;};
 return {reset,cutting:()=>Boolean(cut),mark(){loud=0;},feed(frame){
  let sum=0;for(const value of frame)sum+=value*value;
  const level=Math.sqrt(sum/frame.length);floor??=level; // 켰을 때의 방 소리에서 시작한다
  const voiced=level>Math.max(floor*LOUDER,QUIETEST);
  if(!cut){
   floor+=(level-floor)*(level<floor?.2:.01);
   recent.push({frame,voiced});if(recent.length>BEFORE)recent.shift();
   if(recent.slice(-5).filter(one=>one.voiced).length>=3){cut=recent.map(one=>one.frame);recent=[];loud=3;quiet=0;onStart();}
   return level;
  }
  cut.push(frame);
  if(voiced){loud++;quiet=0;}else quiet++;
  if(quiet>=SILENCE||cut.length>=LONGEST){
   const done=loud>=SHORTEST?cut:null;
   if(cut.length>=LONGEST&&!quiet)floor=level; // 15초 내내 컸다: 말이 아니라 새로 생긴 소음
   reset();onEnd(done);
  }
  return level;
 }};
}
/** 조각들 → 16비트 모노 wav */
export function wav(frames){
 const count=frames.length*FRAME,view=new DataView(new ArrayBuffer(44+count*2)),text=(at,word)=>[...word].forEach((letter,index)=>view.setUint8(at+index,letter.charCodeAt(0)));
 text(0,'RIFF');view.setUint32(4,36+count*2,true);text(8,'WAVEfmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);
 view.setUint32(24,RATE,true);view.setUint32(28,RATE*2,true);view.setUint16(32,2,true);view.setUint16(34,16,true);text(36,'data');view.setUint32(40,count*2,true);
 frames.forEach((frame,index)=>frame.forEach((value,at)=>view.setInt16(44+(index*FRAME+at)*2,Math.max(-1,Math.min(1,value))*32767,true)));
 return new Blob([view],{type:'audio/wav'});
}
const WORKLET=`registerProcessor('ears',class extends AudioWorkletProcessor{constructor(){super();this.frame=new Float32Array(${FRAME});this.at=0;}
process([[sound]]){if(sound)for(const value of sound){this.frame[this.at++]=value;if(this.at===${FRAME}){this.port.postMessage(this.frame);this.frame=new Float32Array(${FRAME});this.at=0;}}return true;}});`;
export const canHear=()=>Boolean(navigator.mediaDevices?.getUserMedia&&window.AudioWorkletNode);

/** 마이크를 연다. onFrame(소리 조각), onStart(), onEnd(wav|null), onLevel(크기 0~1), onLost(), onBlocked(막혔나)
 *  → {stream, on(켜기), skip(ms), mark(여기부터 더 말했는지 본다: 더 없으면 onEnd(null)), close()} */
export async function openEars({onFrame,onStart,onEnd,onLevel,onLost,onBlocked}){
 const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
 const context=new AudioContext({sampleRate:RATE}),code=URL.createObjectURL(new Blob([WORKLET],{type:'text/javascript'}));
 try{await context.audioWorklet.addModule(code);}catch(error){stream.getTracks().forEach(track=>track.stop());context.close();throw error;}finally{URL.revokeObjectURL(code);}
 const node=new AudioWorkletNode(context,'ears'),cut=cutter({onStart,onEnd:frames=>onEnd(frames&&wav(frames))});
 let open=false,deaf=0;
 node.port.onmessage=({data})=>{if(!open||performance.now()<deaf&&!cut.cutting())return;onLevel(Math.min(1,cut.feed(data)*8));onFrame(data);};
 context.createMediaStreamSource(stream).connect(node).connect(context.destination); // 소리는 내지 않는다. 이어야 처리가 돈다
 stream.getAudioTracks()[0].onended=onLost;
 // 브라우저는 화면을 한 번이라도 누르기 전에는 소리 처리를 막을 수 있다. 아무 데나 누르면 풀린다
 const wake=()=>context.resume(),taps=['pointerdown','keydown'];
 const free=()=>taps.forEach(name=>removeEventListener(name,wake));
 context.onstatechange=()=>{if(context.state==='running'){free();onBlocked(false);}};
 context.resume();
 setTimeout(()=>{if(context.state==='suspended'){taps.forEach(name=>addEventListener(name,wake));onBlocked(true);}},700);
 return {stream,
  on(value){open=value;if(value)context.resume();else{cut.reset();onLevel(0);}},
  mark:cut.mark,
  skip(ms){deaf=performance.now()+ms;}, // 우리가 낸 소리를 듣지 않게 잠깐 쉰다
  close(){open=false;free();context.onstatechange=null;stream.getAudioTracks()[0].onended=null;stream.getTracks().forEach(track=>track.stop());context.close();onLevel(0);},
 };
}
