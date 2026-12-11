import {useEffect,useRef,useState} from 'react';
import {canHear,openEars} from './ears';
import {canTalk,converse,warm} from './live';
import {afterWake,command,wake} from './voice';
import {openWake} from './wakeword';

const FOLLOW=10000; // 부른 뒤, 그리고 대답한 뒤 다음 말을 기다리는 시간(ms)
const remember=(key,value)=>{try{value===null?localStorage.removeItem(key):localStorage.setItem(key,value);}catch{/* 저장소를 막은 브라우저: 다음에는 처음 상태로 켜진다 */}};
const recall=key=>{try{return localStorage.getItem(key);}catch{return null;}};
const DENIED={NotAllowedError:'마이크 사용을 허용해 주세요.',NotFoundError:'마이크를 찾을 수 없습니다.',NotReadableError:'다른 앱이 마이크를 쓰고 있습니다.'};

async function transcribe(wav){
 const response=await fetch('/hub/transcribe',{method:'POST',headers:{'Content-Type':'audio/wav'},body:wav,signal:AbortSignal.timeout?.(20000)});
 if(!response.ok)throw new Error(`transcribe ${response.status}`);
 return (await response.json()).text;
}
let audio;
/** 시리처럼 듣기 시작하면 올라가는 소리, 대화가 끝나면 내려가는 소리 */
function chime(up){
 try{
  audio??=new (window.AudioContext||window.webkitAudioContext)();audio.resume();
  (up?[660,880]:[880,660]).forEach((pitch,at)=>{
   const tone=audio.createOscillator(),gain=audio.createGain(),from=audio.currentTime+at*.09;
   tone.frequency.value=pitch;gain.gain.setValueAtTime(.12,from);gain.gain.exponentialRampToValueAtTime(.001,from+.18);
   tone.connect(gain).connect(audio.destination);tone.start(from);tone.stop(from+.2);
  });
 }catch{/* 소리를 못 내는 기기에서는 화면으로만 알린다 */}
}
const silence=()=>{window.speechSynthesis?.cancel();window.FitmateApp?.hush();};
function speak(text){
 const synth=window.speechSynthesis,app=window.FitmateApp; // app: 안드로이드 앱의 목소리. 앱 안의 화면(WebView)에는 speechSynthesis 가 없다
 if(!synth&&!app||!text)return Promise.resolve();
 return new Promise(resolve=>{
  const timer=setTimeout(resolve,3000+text.length*250); // 끝났다는 신호가 안 오는 기기가 있다
  if(!synth){window.fitmateSpoken=()=>{clearTimeout(timer);resolve();};app.speak(text);return;}
  const voice=new SpeechSynthesisUtterance(text);
  voice.lang='ko-KR';voice.onend=voice.onerror=()=>{clearTimeout(timer);resolve();};
  synth.cancel();synth.speak(voice);
 });
}

/** phase: off → idle(호출어 대기) → listening(명령 듣기) → busy(받아쓰기·처리) → speaking(대답) → listening …
 *  부르는 말은 기기 안에서 알아듣는다(wakeword.js). 부르기 전의 말은 서버로 보내지 않는다.
 *  부른 뒤에는 말한 부분만 잘라(ears.js) 서버에서 받아쓴다. 처리하거나 대답하는 동안에는 듣지 않아 제 목소리에 반응하지 않는다.
 *  실시간 대화(live.js)가 켜져 있으면 부르는 순간 연결을 시작하고, 이어지면 live 로 넘어가 그쪽이 듣고 말한다.
 *  연결될 때까지와 연결이 안 될 때는 위의 순서 그대로라서 부르자마자 말해도 되고, 끊겨도 쓸 수 있다.
 *  onCommand(명령, say, 들은 말) 은 대답할 문장을, 대화를 끝낼 때는 {text,end:true} 를 돌려준다. */
export function useVoice(onCommand){
 const [phase,setPhase]=useState('off'),[heard,setHeard]=useState(''),[reply,setReply]=useState(''),[problem,setProblem]=useState(''),[realtime,setRealtime]=useState(()=>canTalk()&&recall('realtime')!=='off');
 const live=useRef({phase:'off',ears:null,call:null,talking:false,queue:Promise.resolve(),timer:0,until:0,run:0,lock:null,word:null,called:false}).current;
 const handler=useRef(onCommand);handler.current=onCommand;live.realtime=realtime;

 function go(next){live.phase=next;setPhase(next);}
 function hush(){live.talking=false;live.ears?.on(false);}
 function wait(next,ignore=300){ // ignore: 방금 우리가 낸 소리의 끝부분
  if(next==='listening'&&live.call?.open())return handOver();
  live.until=Date.now()+FOLLOW;go(next);live.ears?.skip(ignore);live.ears?.on(true);
 }
 function quiet(){ // 부른 뒤 아무 말이 없으면 다시 호출어를 기다린다
  if(live.phase==='listening'&&!live.talking&&Date.now()>=live.until){live.call?.close();live.call=null;chime(false);wait('idle');}
 }
 /** 실시간 대화를 연결한다. 그동안에도 듣고 답한다 */
 function connect(){
  if(!live.realtime||live.call)return;
  const call=live.call=converse({stream:live.ears.stream,act:(text,say)=>{const order=command(text);return order.type==='stop'?{text:'네, 필요하면 불러 주세요.',end:true}:handler.current(order,say,text).catch(()=>'문제가 생겼어요. 다시 말씀해 주세요.');},
   onHeard:setHeard,onSaid:setReply,onEnd(){if(live.call!==call)return;live.call=null;live.run++;chime(false);wait('idle');}});
  call.ready.then(ok=>{
   if(live.call!==call)return;
   if(!ok){live.call=null;setProblem('실시간 대화에 연결하지 못해 기본 음성으로 답합니다.');}
   else if(live.phase==='listening'&&!live.talking)handOver(); // 말하는 중이면 그 말은 여기서 마저 듣고 답할 때 넘긴다
  });
 }
 /** 기기가 부르는 말을 들었다. 이어서 말하는 중일 수 있으니 그 말이 끝날 때까지 듣는다 */
 function called(){
  if(live.phase!=='idle')return;
  setHeard('');setReply('');connect();
  if(!live.talking){chime(true);return wait('listening',450);}
  live.called=true;live.ears.mark();live.until=Date.now()+FOLLOW;go('listening');
 }
 function handOver(){hush();go('live');live.call.listen();}
 async function hear(wav){
  if(live.phase!=='listening')return;
  const run=live.run,rest=live.called?afterWake:text=>wake(text)??text;
  live.called=false;hush();go('busy');
  let text='';
  try{text=await transcribe(wav);setProblem('');}
  catch{if(run===live.run){setProblem('받아쓰기 서버에 연결하지 못했습니다.');wait('listening');}return;}
  if(run!==live.run)return;
  if(!text){setProblem('잘 못 들었어요. 다시 말씀해 주세요.');return wait('listening');}
  setHeard(text);
  if(rest(text))return act(rest(text));
  setReply('');chime(true);wait('listening',450);
 }
 async function answer(text,next='listening'){
  const run=++live.run;
  hush();
  if(live.call&&await live.call.ready&&run===live.run&&live.call){handOver();live.call.say(text);if(next==='idle')live.call.finish();return;}
  if(run!==live.run)return;
  go('speaking');setReply(text);await speak(text);
  if(run===live.run)wait(next);
 }
 async function act(text){
  const run=++live.run,order=command(text);
  if(order.type==='stop')return answer('네, 필요하면 불러 주세요.','idle');
  go('busy');setReply('');live.call?.note(`사용자가 방금 "${text}"라고 말했다. 처리하고 있다.`);
  let done;
  try{done=await handler.current(order,line=>{if(run!==live.run)return;setReply(line);if(live.call)live.call.say(line);else speak(line);},text);}
  catch{done='문제가 생겼어요. 다시 말씀해 주세요.';}
  if(run===live.run)answer(done.text??done,done.end?'idle':'listening');
 }
 async function awake(){try{live.lock=await navigator.wakeLock?.request('screen');}catch{/* 절전 중이면 거절된다: 음성은 그대로 쓴다 */}}
 /** auto: 페이지가 열리면서 스스로 켠다. 이때는 인사 없이 조용히 호출어를 기다린다 */
 async function start(auto=false){
  if(!window.isSecureContext){setProblem('https 주소로 열어야 마이크를 쓸 수 있습니다.');return;}
  if(live.ears||live.phase!=='off')return;
  setProblem('');setHeard('');go('busy');awake();
  remember('voice',null);
  const run=++live.run;
  let ears;
  try{
   ears=await openEars({
    onFrame(frame){if(live.phase==='idle')live.word?.feed(frame);},
    onStart(){live.talking=true;},
    onEnd(wav){
     live.talking=false;live.until=Math.max(live.until,Date.now()+1000);
     if(live.phase!=='listening')return; // 부르지 않은 말은 흘려보낸다
     if(wav)live.queue=live.queue.then(()=>hear(wav)).catch(()=>{});
     else if(live.called){live.called=false;chime(true);wait('listening',450);} // 부르기만 했다
     else if(live.call?.open())handOver();
    },
    onLevel(level){document.documentElement.style.setProperty('--level',level.toFixed(2));},
    onBlocked(blocked){setProblem(blocked?'화면을 아무 데나 한 번 눌러 주세요. 그때부터 듣습니다.':'');},
    onLost(){close();go('off');setProblem('마이크 연결이 끊겼습니다. 다시 켜 주세요.');},
   });
  }catch(error){close();go('off');setProblem(DENIED[error.name]||'마이크를 켜지 못했습니다.');return;}
  if(run!==live.run){ears.close();return;} // 여는 동안 껐다
  live.ears=ears;
  openWake(called).then(word=>{if(live.ears===ears)live.word=word;},()=>{if(live.ears===ears)setProblem('부르는 말 인식기를 켜지 못했습니다. 동그란 버튼을 눌러 말씀해 주세요.');});
  if(live.realtime)warm();live.timer=setInterval(quiet,500);if(auto===true)wait('idle');else answer('음성을 켰어요. 헤이 핏메이트라고 불러 주세요.','idle');
 }
 function close(){live.run++;clearInterval(live.timer);live.talking=false;live.call?.close();live.call=null;live.ears?.close();live.ears=live.word=null;live.called=false;silence();live.lock?.release().catch(()=>{});live.lock=null;}
 function stop(){close();setReply('');go('off');remember('voice','off');} // 사용자가 끄면 다음에 열어도 꺼져 있다
 function talk(){live.run++;live.called=false;silence();hush();setReply('');setHeard('');setProblem('');chime(true);wait('listening',450);connect();} // 호출어 대신 버튼. 말하는 중에 누르면 끊고 다시 듣는다
 /** 화면이 먼저 말을 걸 때(등록 안내). 꺼져 있거나 명령을 처리하는 중에는 말하지 않는다 */
 function tell(text){if(live.phase==='live')live.call.say(text);else if(live.phase!=='off'&&live.phase!=='busy'){silence();answer(text);}}
 useEffect(()=>{
  const back=()=>{if(document.visibilityState==='visible'&&live.phase!=='off')awake();};
  document.addEventListener('visibilitychange',back);
  if(canHear()&&recall('voice')!=='off')start(true);
  return ()=>{document.removeEventListener('visibilitychange',back);close();};
 },[]);
 function choose(on){setRealtime(on);remember('realtime',on?null:'off');if(!on)live.call?.close();}
 return {supported:canHear(),realtime:canTalk()?realtime:null,choose,phase,heard,reply,problem,start,stop,talk,tell};
}
