// 실시간 대화(시험판): OpenAI GPT-Live 와 소리로 바로 주고받는다. 말하면서도 듣기 때문에 끼어들 수 있다.
// 대화는 저쪽 모델이 하고, 옷장에 대한 답과 조작은 전부 act(사용자 말) 로 우리 비서에게 넘어온다(client delegation).
const CONNECT=8000,IDLE=12000,LONGEST=600000; // 연결 제한, 이만큼 서로 말이 없으면 끊기, 길어도 10분(켜져 있는 동안 분당 요금)
const SETTLE=300,LATE=1500; // 받아쓴 글은 넘김 신호보다 늦게 온다: 글이 멎고 0.3초, 아예 없으면 1.5초까지 기다린다

export const canTalk=()=>Boolean(window.RTCPeerConnection);
/** 첫 연결은 준비에 1~2초 걸린다. 부르기 전에 미리 해 둔다 */
export const warm=()=>{if(canTalk())new RTCPeerConnection().close();};
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));

/** stream: 이미 열어 둔 마이크. act(말, say) 는 useVoice 의 onCommand 와 같은 답을 돌려준다.
 *  onHeard(사용자 말), onSaid(비서 말): 화면에 보일 글. onEnd(이유): 연결된 뒤 끊기면 한 번
 *  → {ready: 연결되면 true 실패하면 false, open(): 지금 이어져 있나, listen(), say(글, 넘김번호), note(글), finish(), close()} */
export function converse({stream,act,onHeard,onSaid,onEnd}){
 const peer=new RTCPeerConnection(),channel=peer.createDataChannel('oai-events'),audio=new Audio(),track=stream.getAudioTracks()[0].clone();
 const began=Date.now(),queue=[];
 let started=false,over=false,ending=false,working=0,last=Date.now(),count=0;
 let ask='',asked=0,told=0,shown='',line='',newAsk=true,newLine=true; // ask: 아직 넘어오지 않은 사용자 말, told: 그 뒤 저쪽이 말한 글자 수, shown·line: 화면에 보이는 두 줄과 새로 시작할 차례인지
 let settle;const ready=new Promise(resolve=>{settle=resolve;});
 audio.autoplay=true;track.enabled=false; // 부른 뒤 연결될 때까지의 말은 기본 음성(ears.js)이 받는다
 peer.addTrack(track,stream);
 peer.ontrack=event=>{audio.srcObject=new MediaStream([event.track]);audio.play().catch(()=>{});};

 const send=(type,fields)=>{const event=JSON.stringify({type,event_id:`fitmate_${++count}`,...fields});if(started)channel.readyState==='open'&&channel.send(event);else queue.push(event);};
 const say=(text,id=null)=>{if(text){last=Date.now();newLine=true;send('session.commentary.append',{delegation_id:id,content:text.slice(0,700)});}}; // 한 번에 500토큰까지
 const note=(text,id=null)=>send('session.thinking.append',{delegation_id:id,content:text.slice(0,700)});

 function drop(reason){ // 자원을 놓는다
  if(over)return;
  over=true;clearInterval(timer);clearTimeout(late);track.stop();audio.srcObject=null;channel.close();peer.close();
  settle(false);if(started)onEnd(reason);
 }
 function close(reason='closed'){ // 정상으로 끊었다고 알려야 요금이 바로 멎는다
  if(over||ending==='closing')return;
  if(!started)return drop(reason);
  ending='closing';audio.muted=true;track.enabled=false;send('session.close');
  setTimeout(()=>drop(reason),1500);
 }
 function finish(){ending=true;last=Date.now();} // 작별 인사가 끝나면 끊는다
 async function work(id){
  const from=Date.now();working++;
  try{
   while(Date.now()-from<LATE&&(!ask.trim()||Date.now()-asked<SETTLE))await sleep(50);
   const text=ask.trim();ask='';newAsk=true;
   if(!text)return note('새로 들은 요청이 없다.',id);
   const done=await act(text,line=>say(line,id)),answer=done.text??done;
   if(over)return;
   if(answer)say(answer,id);else note('화면에서 처리했고 안내는 따로 나간다.',id);
   if(done.end)finish();
  }finally{working--;last=Date.now();}
 }
 channel.onmessage=({data})=>{
  const event=JSON.parse(data);
  if(event.type==='session.started'){started=true;last=Date.now();clearTimeout(late);queue.splice(0).forEach(one=>channel.send(one));settle(true);}
  else if(event.type==='session.input_transcript.delta'){
   if(told>9&&Date.now()-asked>2000)ask=''; // 저쪽이 혼자 답하고 끝난 말("방금 뭐라고 했어?")은 다음 요청에 섞지 않는다
   last=asked=Date.now();told=0;ask+=event.delta;
   if(newAsk)shown='';newAsk=false;newLine=true;shown+=event.delta;onHeard(shown.trim());
  }else if(event.type==='session.output_transcript.delta'){
   last=Date.now();told+=event.delta.length;if(newLine)line='';newLine=false;newAsk=true;line+=event.delta;onSaid(line.trim());
  }else if(event.type==='session.delegation.created')work(event.delegation.id);
  else if(event.type==='session.closed')drop(event.reason);
  else if(event.type==='error')console.warn('live',event.error?.code,event.error?.message);
 };
 channel.onclose=()=>drop('lost');
 const late=setTimeout(()=>drop('timeout'),CONNECT);
 const timer=setInterval(()=>{
  if(!started||working&&Date.now()-began<LONGEST)return;
  if(Date.now()-last>(ending?2500:IDLE)||Date.now()-began>LONGEST)close('quiet');
 },250);
 (async()=>{
  await peer.setLocalDescription(await peer.createOffer());
  const until=Date.now()+2000;while(peer.iceGatheringState!=='complete'&&Date.now()<until)await sleep(20); // 모인 만큼만으로도 이어진다
  const response=await fetch('/hub/live',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sdp:peer.localDescription.sdp})});
  if(!response.ok)throw new Error(`live ${response.status}`);
  const {sdp}=await response.json();
  if(!over)await peer.setRemoteDescription({type:'answer',sdp});
 })().catch(error=>{console.warn(error);drop('failed');});
 return {ready,open:()=>started&&!over,say,note,finish,close,listen(){track.enabled=true;last=Date.now();}};
}
