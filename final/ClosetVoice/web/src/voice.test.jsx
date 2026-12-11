import React from 'react';
import {afterEach,beforeEach,expect,test,vi} from 'vitest';
import {act,cleanup,render,screen,waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {App} from './main';
import {afterWake,command,wake} from './voice';

test('wake word accepts misheard spellings and returns the rest',()=>{
 expect(wake('헤이 핏메이트')).toBe('');
 expect(wake('해이 피트 메이트, 상의 보여줘')).toBe('상의 보여줘');
 expect(wake('헤이핏메이트야 내일 뭐 입지?')).toBe('내일 뭐 입지?');
 expect(wake('hey fitmate 다음')).toBe('다음');expect(wake('핏메이트, 내일 추워?')).toBe('내일 추워?');expect(wake('저희 핏메이트, 내일 추워.')).toBe('내일 추워.');
 for(const talk of ['오늘 날씨 좋다','핏이 좋은 옷','룸메이트 왔어','헤이 친구'])expect(wake(talk)).toBeNull();
 expect(afterWake('해피메이트 내일 추워?')).toBe('내일 추워?');expect(afterWake('Hey, Pinmate.')).toBe('');expect(afterWake('내일 추워?')).toBe('내일 추워?');
});
test('commands',()=>{
 for(const [text,expected] of [
  ['상의 보여줘',{type:'view',view:'top'}],['바지 좀 보여 줘.',{type:'view',view:'bottom'}],['외투',{type:'view',view:'outer'}],
  ['다음',{type:'next'}],['다음 페이지 보여줘',{type:'next'}],['이전으로',{type:'prev'}],['그만',{type:'stop'}],
  ['다음 주에 입을 옷 추천해줘',{type:'recommend',query:'다음 주에 입을 옷 추천해줘'}],['이 바지랑 어울리는 상의',{type:'recommend',query:'이 바지랑 어울리는 상의'}],
  ['내일 뭐 입지?',{type:'recommend',query:'내일 뭐 입지?'}],['노래 틀어줘',{type:'unknown'}],
  ['1번',{type:'pick',picks:[{category:undefined,number:1}]}],['두 번째 걸로 할게요.',{type:'pick',picks:[{category:undefined,number:2}]}],['이 번',{type:'pick',picks:[{category:undefined,number:2}]}],
  ['상의 1번 하의는 세 번째로',{type:'pick',picks:[{category:'top',number:1},{category:'bottom',number:3}]}],
  ['이번 주말에 입을 옷 추천해줘',{type:'recommend',query:'이번 주말에 입을 옷 추천해줘'}],['그 옷 어디 있어?',{type:'where'}],
  ['옷 등록할래',{type:'register'}],['시작',{type:'start'}],['촬영 시작해 줘',{type:'start'}],['등록 안 된 옷 있어?',{type:'inbox'}],['등록할 옷 보여줘',{type:'inbox'}],['확인할 옷 보여줘',{type:'inbox'}],['확인 필요한 옷',{type:'inbox'}],['1번은 이미 등록된 옷이야',{type:'known',number:1}],['등록된 옷이야',{type:'known'}],['응',{type:'known'}],['네 맞아요',{type:'known'}],['아니요',{type:'new'}],['없어',{type:'new'}],['새 옷이야',{type:'new'}],['1번은 등록 안 된 옷이야',{type:'register',number:1}],['두 번째 옷 등록해줘',{type:'register',number:2}],['12번 등록',{type:'register',number:12}],['옷장 보여줘',{type:'closet'}],['옷장에서 내일 입을 옷 추천해줘',{type:'recommend',query:'옷장에서 내일 입을 옷 추천해줘'}]])expect(command(text),text).toEqual(expected);
});

// 마이크와 스피커를 흉내 낸다. 말소리 대신 글을 넘기고, 받아쓰기는 그 글을 그대로 돌려준다
const ears=vi.hoisted(()=>({on:false}));
vi.mock('./ears',()=>({canHear:()=>true,openEars:async handlers=>{
 if(ears.denied)throw Object.assign(new Error(),{name:'NotAllowedError'});
 Object.assign(ears,handlers);return {stream:{getAudioTracks:()=>[{clone:()=>(ears.track={stop(){this.stopped=true;}})}]},on(value){ears.on=value;},skip(){},mark(){},close(){ears.on=false;ears.closed=true;}};
}}));
// 기기 안의 인식기: 부르는 말이 든 글이면 부른 것으로 친다. 실제 인식기는 wakeword.test.js
vi.mock('./wakeword',()=>({openWake:async called=>{ears.called=called;return {feed(){}};}}));
let spoken;
const hear=async text=>{await waitFor(()=>expect(ears.on).toBe(true));await act(async()=>{ears.onStart();if(wake(text)!==null)ears.called();ears.onEnd(wake(text)===''?null:{text});});};
/** 받아쓰기만 여기서 답하고 나머지 요청은 시험마다 다르게 */
const serve=fetch=>vi.stubGlobal('fetch',(url,init)=>url==='/hub/transcribe'?(written.push(init.body.text),Promise.resolve({ok:true,json:async()=>({text:init.body.text})})):fetch(url,init));
const written=[]; // 서버로 보내 받아쓴 말
beforeEach(()=>{localStorage.clear();spoken=[];written.length=0;Object.assign(ears,{on:false,closed:false,denied:false});
 vi.stubGlobal('isSecureContext',true);
 vi.stubGlobal('SpeechSynthesisUtterance',class{constructor(text){this.text=text;}});
 vi.stubGlobal('speechSynthesis',{cancel(){},speak(line){spoken.push(line.text);expect(ears.on).toBe(false);setTimeout(()=>line.onend(),0);}});
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
/** OpenAI 쪽을 흉내 낸 실시간 연결. got: 우리가 보낸 것, emit: 저쪽에서 온 것 */
function fakePeer(){
 const peer={got:[],count:0};
 vi.stubGlobal('Audio',class{play(){return Promise.resolve();}});
 vi.stubGlobal('RTCPeerConnection',class{
  iceGatheringState='complete';
  createDataChannel(){peer.count++;return peer.channel={readyState:'open',send:text=>{const event=JSON.parse(text);peer.got.push(event);if(event.type==='session.close')setTimeout(()=>peer.channel.onmessage({data:JSON.stringify({type:'session.closed',reason:'close_requested'})}),0);},close(){}};}
  addTrack(){}createOffer(){return Promise.resolve({});}setLocalDescription(){this.localDescription={sdp:'offer'};return Promise.resolve();}setRemoteDescription({sdp}){peer.answer=sdp;return Promise.resolve();}close(){peer.closed=true;}
 });
 peer.emit=event=>act(async()=>{peer.channel.onmessage({data:JSON.stringify(event)});});
 peer.hear=async(text,id)=>{await peer.emit({type:'session.input_transcript.delta',delta:text});await peer.emit({type:'session.delegation.created',delegation:{id,target:'client'}});};
 peer.said=id=>peer.got.filter(event=>event.type==='session.commentary.append'&&event.delegation_id===id).map(event=>event.content);
 return peer;
}
const clothes=[{id:'t',name:'흰 셔츠',category:'top',storage_location:'3'},{id:'t2',name:'top-06',color:'회색',clothing_type:'맨투맨',category:'top',storage_location:'5'},{id:'b',name:'검정 바지',category:'bottom',storage_location:null}];
const plan={reason:'단정해요.',top:{clothing_type:'셔츠',style:'단정',details:[]},bottom:{clothing_type:'바지',style:'단정',details:[]},outer:null};

test('wake → move the closet → follow-up recommendation, with the mic off while speaking',async()=>{
 const strangers=[{garment:'U2',result:'확인필요',slot:null,since:'2026-12-10T22:06:00.000',crop:true,alike:['t2','gone','t']},{garment:'U1',result:'미등록',slot:4,since:'2026-12-10T22:05:00.000',crop:true,alike:[]}];
 const fetch=vi.fn(async url=>({ok:true,json:async()=>url==='/api/clothes'?{clothes}:url==='/hub/unregistered'?{clothes:strangers}:url==='/hub/known'?(strangers.shift(),{ok:true}):url==='/hub/door'?{door:null}:url==='/hub/led'?{ok:true}:{plan,matches:{top:clothes.slice(0,2).map(({id,name,category})=>({id,name,category})),bottom:clothes.slice(2),outer:[]},selected_clothing:null}}));
 serve(fetch);
 const user=userEvent.setup();render(<App/>);await screen.findByText('등록한 옷 3벌');
 const until=text=>waitFor(()=>expect(screen.getByText(text)).toBeTruthy());
 await until('"헤이 핏메이트"라고 불러 주세요');
 await hear('하의 보여줘');                       // 부르지 않은 말
 expect(screen.getByText('등록한 옷 3벌')).toBeTruthy();
 await hear('헤이 핏메이트 하의 보여줘');
 await until('하의 1벌이 있어요');await until('듣고 있어요');
 expect(spoken.at(-1)).toBe('하의 1벌이에요.');
 await hear('내일 출근할 때 입을 옷 추천해줘');   // 다시 부르지 않고 이어서
 const says=line=>waitFor(()=>expect(spoken.at(-1)).toBe(line));
 await says('어울리는 옷을 찾았어요. 상의를 골라 주세요. 1번 흰 셔츠, 2번 회색 맨투맨.');await until('듣고 있어요');
 expect(JSON.parse(fetch.mock.calls.find(([url])=>url==='/api/picks')[1].body).query).toBe('내일 출근할 때 입을 옷 추천해줘');
 await hear('3번');await says('상의는 2번까지 있어요.');await until('듣고 있어요');
 await hear('1번');await says('하의를 골라 주세요. 1번 검정 바지.');await until('듣고 있어요');
 await hear('1번으로 할게');await says('흰 셔츠는 3번 칸에 있어요. 검정 바지는 옷장 밖에 있어요. 그 칸에 불을 켰어요.');await until('듣고 있어요');
 expect(screen.getByRole('region',{name:'오늘의 코디'})).toBeTruthy();
 await hear('상의 2번으로 바꿔줘');await says('회색 맨투맨은 5번 칸에 있어요. 검정 바지는 옷장 밖에 있어요. 그 칸에 불을 켰어요.');
 expect(fetch.mock.calls.filter(([url])=>url==='/hub/led').map(([,init])=>JSON.parse(init.body).slots)).toEqual([[3],[5]]);
 await until('듣고 있어요');await hear('등록 안 된 옷 있어?');
 await says('확인할 옷이 2벌 있어요. 1번 옷은 이미 등록된 옷인가요? 등록된 옷이야, 또는 새 옷이야라고 말씀해 주세요.');
 expect(screen.getByText('등록 안 된 옷 · 12월 10일 22:05에 들어옴 · 4번 칸')).toBeTruthy();
 expect(screen.getAllByAltText('문 카메라가 본 모습')[0].getAttribute('src')).toBe('/hub/unregistered/U2/photo');
 await until('듣고 있어요');await hear('응');await says('어느 옷인가요? 1번 회색 맨투맨, 2번 흰 셔츠. 없으면 없어라고 말씀해 주세요.');
 await until('듣고 있어요');await hear('3번');await says('그 번호의 옷이 없어요. 화면에서 골라 주세요.');
 await until('듣고 있어요');await hear('1번');await says('회색 맨투맨, 이미 등록된 옷으로 바로잡을게요. 1번 옷은 이미 등록된 옷인가요? 등록된 옷이야, 또는 새 옷이야라고 말씀해 주세요.');
 expect(JSON.parse(fetch.mock.calls.findLast(([url])=>url==='/hub/known')[1].body)).toEqual({garment:'U2',id:'t2'});
 await until('듣고 있어요');await hear('옷장 보여줘');await says('옷장에 등록된 옷이 2벌 있어요. 확인할 옷도 1벌 있어요.');
 expect(screen.getByText('4번 칸').parentElement.textContent).toContain('등록 안 된 옷');
 await until('듣고 있어요');await hear('3번 등록해줘');await says('그 옷이 없어요. 확인할 옷 보여줘라고 말씀해 주세요.');
 await until('듣고 있어요');await hear('확인할 옷 보여줘');await says('확인할 옷이 1벌 있어요. 1번 옷은 이미 등록된 옷인가요? 등록된 옷이야, 또는 새 옷이야라고 말씀해 주세요.');
 await until('듣고 있어요');await hear('아니');await says('그 옷을 옷장에서 꺼내고 문을 닫은 뒤, 시작이라고 말씀해 주세요.');
 expect(JSON.parse(fetch.mock.calls.findLast(([url])=>url==='/hub/registering')[1].body)).toEqual({garment:'U1'});
 expect(screen.getByTitle('옷 등록').getAttribute('src')).toBe('/register');
 await until('듣고 있어요');await hear('그만');await until('"헤이 핏메이트"라고 불러 주세요');
 await user.click(screen.getByRole('button',{name:'음성 끄기'}));
 expect(ears.closed).toBe(true);
 cleanup();render(<App/>);await screen.findByText('등록한 옷 3벌');expect(screen.getByRole('button',{name:'음성 켜기'})).toBeTruthy(); // 사용자가 껐으면 다시 열어도 꺼져 있다
});
test('like Siri: the assistant understands free speech, remembers the talk, acts on the closet and ends it',async()=>{
 const asked=[],answers=[
  {action:'none',say:'내일 아침은 2도라 꽤 추워요.'},
  {action:'find',say:'',clothes:['t','b']},
  {action:'recommend',say:'면접 코디를 찾아볼게요.',query:'내일 면접에 입을 편한 코디 추천해 줘'},
  {action:'pick',say:'',picks:[{category:'top',number:2},{category:'bottom',number:1}]},
  null,
  {action:'end',say:'네, 다음에 또 불러 주세요.'}];
 const fetch=vi.fn(async(url,init)=>{
  if(url==='/api/assistant'){asked.push(JSON.parse(init.body));const answer=answers.shift();return {ok:Boolean(answer),json:async()=>answer};}
  return {ok:true,json:async()=>url==='/api/clothes'?{clothes}:url==='/hub/unregistered'?{clothes:[]}:url==='/hub/led'?{ok:true}:{plan,matches:{top:clothes.slice(0,2).map(({id,name,category})=>({id,name,category})),bottom:clothes.slice(2),outer:[]},selected_clothing:null}};
 });
 serve(fetch);
 const user=userEvent.setup();render(<App/>);await screen.findByText('등록한 옷 3벌');
 const until=text=>waitFor(()=>expect(screen.getByText(text)).toBeTruthy()),says=line=>waitFor(()=>expect(spoken.at(-1)).toBe(line));
 await until('"헤이 핏메이트"라고 불러 주세요');
 const before=spoken.length;await hear('헤이 핏메이트');await until('듣고 있어요');expect(spoken.length).toBe(before); // 부르면 말없이 바로 듣는다
 await hear('내일 많이 추울까');await says('내일 아침은 2도라 꽤 추워요.');await until('듣고 있어요');
 await hear('흰 셔츠랑 검정 바지 좀 찾아 줄래');await says('흰 셔츠는 3번 칸에 있어요. 검정 바지는 옷장 밖에 있어요. 그 칸에 불을 켰어요.');await until('듣고 있어요');
 expect(asked[1].messages.map(turn=>turn.role)).toEqual(['user','assistant','user']);   // 앞 대화를 함께 보낸다
 await hear('면접인데 편한 걸로 부탁해');await waitFor(()=>expect(spoken).toContain('면접 코디를 찾아볼게요.'));
 await says('어울리는 옷을 찾았어요. 상의를 골라 주세요. 1번 흰 셔츠, 2번 회색 맨투맨.');await until('듣고 있어요');
 expect(JSON.parse(fetch.mock.calls.find(([url])=>url==='/api/picks')[1].body).query).toBe('내일 면접에 입을 편한 코디 추천해 줘');
 await hear('맨투맨이랑 그 바지로 할게');await says('회색 맨투맨은 5번 칸에 있어요. 검정 바지는 옷장 밖에 있어요. 그 칸에 불을 켰어요.');await until('듣고 있어요');
 expect(asked[3].screen).toContain('[추천 중] 상의 1번 흰 셔츠 2번 회색 맨투맨 / 하의 1번 검정 바지');
 await hear('하의 보여줘');await says('하의 1벌이에요.');await until('듣고 있어요');                          // GPT 가 안 되면 아는 명령으로
 await hear('고마워');await says('네, 다음에 또 불러 주세요.');await until('"헤이 핏메이트"라고 불러 주세요');
});
test('a garment the user decided on is kept, and the rest is recommended around it',async()=>{
 const coat={id:'o',name:'outer-01',color:'네이비',clothing_type:'블레이저',category:'outer',storage_location:'1'},all=[...clothes,coat],asked=[],answers=[
  {action:'recommend',say:'네이비 블레이저에 맞춰 찾아볼게요.',query:'네이비 블레이저에 어울리는 코디',clothes:['o']},
  {action:'recommend',say:'바지를 찾아볼게요.',query:'어울리는 바지',clothes:['o','t'],category:'bottom'},
  {action:'recommend',say:'',query:'상의에 맞는 코디',clothes:['t','t2']},
  {action:'recommend',say:'새로 찾아볼게요.',query:'내일 입을 코디',clothes:[]}];
 const fetch=vi.fn(async(url,init)=>{
  if(url==='/api/assistant'){asked.push(JSON.parse(init.body));const answer=answers.shift();return {ok:true,json:async()=>answer};}
  const id=url==='/api/picks'&&JSON.parse(init.body).selected_clothing_id;
  return {ok:true,json:async()=>url==='/api/clothes'?{clothes:all}:url==='/hub/unregistered'?{clothes:[]}:url==='/hub/led'?{ok:true}:{plan,matches:{top:clothes.slice(0,2),bottom:clothes.slice(2),outer:id?[]:[coat]},selected_clothing:id?{id,name:'outer-01',category:'outer'}:null}};
 });
 serve(fetch);
 render(<App/>);await screen.findByText('등록한 옷 4벌');
 const until=text=>waitFor(()=>expect(screen.getByText(text)).toBeTruthy()),says=line=>waitFor(()=>expect(spoken.at(-1)).toBe(line)),sent=()=>JSON.parse(fetch.mock.calls.findLast(([url])=>url==='/api/picks')[1].body);
 await until('"헤이 핏메이트"라고 불러 주세요');await hear('헤이 핏메이트');await until('듣고 있어요');
 await hear('네이비 블레이저 입을 건데 뭐랑 입지');await says('네이비 블레이저에 어울리는 옷을 찾았어요. 상의를 골라 주세요. 1번 흰 셔츠, 2번 회색 맨투맨.');await until('듣고 있어요');
 expect(sent().selected_clothing_id).toBe('o');expect(screen.getByRole('region',{name:'정한 옷'}).textContent).toContain('네이비 블레이저');
 await hear('흰 셔츠도 정했으니까 바지만 추천해 줘');await says('네이비 블레이저, 흰 셔츠에 어울리는 옷을 찾았어요. 하의를 골라 주세요. 1번 검정 바지.');await until('듣고 있어요');
 expect(asked[1].screen).toContain('[정한 옷] 네이비 블레이저');expect(sent().query).toBe('어울리는 바지 (이미 정한 옷: 네이비 블레이저, 흰 셔츠)');
 await hear('1번');await says('흰 셔츠는 3번 칸에 있어요. 검정 바지는 옷장 밖에 있어요. 네이비 블레이저는 1번 칸에 있어요. 그 칸에 불을 켰어요.');await until('듣고 있어요');
 await hear('상의 입을 건데 뭐랑 입지');await says('어느 옷을 입으실 건가요? 흰 셔츠, 회색 맨투맨 중에서 말씀해 주세요.');await until('듣고 있어요');
 await hear('그냥 처음부터 다시 추천해 줘');await says('어울리는 옷을 찾았어요. 상의를 골라 주세요. 1번 흰 셔츠, 2번 회색 맨투맨.');
 expect(sent().selected_clothing_id).toBeNull();expect(screen.queryByRole('region',{name:'정한 옷'})).toBeNull();
});
test('denied microphone turns voice off and says why; a failed or empty transcription keeps listening',async()=>{
 let text=null;
 vi.stubGlobal('fetch',async url=>url==='/hub/transcribe'?{ok:text!==null,json:async()=>({text})}:{ok:true,json:async()=>({clothes})});
 ears.denied=true;
 const user=userEvent.setup();render(<App/>);
 expect((await screen.findByRole('alert')).textContent).toContain('마이크 사용을 허용');
 ears.denied=false;await user.click(screen.getByRole('button',{name:'음성 켜기'}));
 await screen.findByText('"헤이 핏메이트"라고 불러 주세요');
 await user.click(screen.getByRole('button',{name:'말하기'}));await screen.findByText('듣고 있어요');
 await hear('x');await screen.findByText('받아쓰기 서버에 연결하지 못했습니다.');await screen.findByText('듣고 있어요');
 text='';await hear('x');await screen.findByText('잘 못 들었어요. 다시 말씀해 주세요.');await screen.findByText('듣고 있어요');
});
test('realtime: calling opens it, speech before it connects is kept, requests go to the assistant, goodbye closes it',async()=>{
 const peer=fakePeer();let open;
 const answers=[{action:'none',say:'내일 아침은 2도예요.'},{action:'find',say:'',clothes:['t']}];
 serve(async url=>url==='/hub/live'?new Promise(resolve=>{open=()=>resolve({ok:true,json:async()=>({sdp:'answer'})});}):{ok:true,json:async()=>url==='/api/assistant'?answers.shift():url==='/api/clothes'?{clothes}:url==='/hub/led'?{ok:true}:{clothes:[]}});
 render(<App/>);await screen.findByText('등록한 옷 3벌');await screen.findByText('"헤이 핏메이트"라고 불러 주세요');
 await hear('오늘 날씨 좋다');expect(peer.count).toBe(0);expect(written).toEqual([]);                      // 부르기 전에는 연결하지 않는다(요금)
 await hear('헤이 핏메이트');await screen.findByText('듣고 있어요');expect(peer.count).toBe(1);
 await hear('내일 추워?');                                                   // 연결되는 동안 한 말
 await waitFor(()=>expect(answers.length).toBe(1));expect(ears.track.enabled).toBe(false);
 await act(async()=>open());await waitFor(()=>expect(peer.answer).toBe('answer'));await peer.emit({type:'session.started',session:{id:'s'}});
 await screen.findByText('대화하고 있어요');await waitFor(()=>expect(peer.said(null)).toEqual(['내일 아침은 2도예요.']));
 expect(spoken).toEqual([]);expect(ears.on).toBe(false);expect(ears.track.enabled).toBe(true);
 await peer.emit({type:'session.output_transcript.delta',delta:'내일 아침은 '});await peer.emit({type:'session.output_transcript.delta',delta:'2도예요.'});await screen.findByText('내일 아침은 2도예요.');
 await peer.hear('흰 셔츠 어디 있어',"d1");await screen.findByText('흰 셔츠 어디 있어');
 await waitFor(()=>expect(peer.said('d1')).toEqual(['흰 셔츠는 3번 칸에 있어요. 그 칸에 불을 켰어요.']));
 await peer.emit({type:'session.output_transcript.delta',delta:'흰 셔츠는 3번 칸에 있어요.'});await screen.findByText('흰 셔츠는 3번 칸에 있어요.'); // 앞 대답에 이어 붙지 않는다
 await peer.hear('상의 1번','d2');await waitFor(()=>expect(peer.said('d2')[0]).toContain('먼저 코디를 추천받아'));   // 뻔한 말은 GPT 없이
 await peer.hear('그만','d3');await waitFor(()=>expect(peer.said('d3')).toEqual(['네, 필요하면 불러 주세요.']));
 await waitFor(()=>expect(peer.got.at(-1).type).toBe('session.close'),{timeout:5000});
 await screen.findByText('"헤이 핏메이트"라고 불러 주세요');expect(peer.closed&&ears.track.stopped&&ears.on).toBe(true);
},15000);
test('realtime: when it cannot connect, the basic voice answers; it can be turned off',async()=>{
 const peer=fakePeer();vi.spyOn(console,'warn').mockImplementation(()=>{});
 serve(async url=>url==='/hub/live'?{ok:false,status:502}:{ok:true,json:async()=>url==='/api/clothes'?{clothes}:{clothes:[]}});
 const user=userEvent.setup();render(<App/>);await screen.findByText('등록한 옷 3벌');await screen.findByText('"헤이 핏메이트"라고 불러 주세요');
 await hear('헤이 핏메이트 다음');await waitFor(()=>expect(spoken).toEqual(['상의, 하의, 외투 중에 무엇을 볼까요?']));expect(peer.count).toBe(1);
 await screen.findByText('듣고 있어요');await hear('그만');await screen.findByText('"헤이 핏메이트"라고 불러 주세요');
 await user.click(screen.getByRole('switch',{name:/실시간 대화/}));
 await hear('헤이 핏메이트 다음');await waitFor(()=>expect(spoken.length).toBe(3));expect(peer.count).toBe(1);expect(localStorage.getItem('realtime')).toBe('off');
});
