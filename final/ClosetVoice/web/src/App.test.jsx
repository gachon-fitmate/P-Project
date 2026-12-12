import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,waitFor,within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {App} from './main';
import {readOutfitResponse} from './api';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
const clothes=[{id:'top-1',name:'흰 셔츠',category:'top',storage_location:'3'},{id:'bottom-1',name:'검정 바지',category:'bottom',storage_location:null},{id:'outer-1',name:'울 코트',category:'outer'}];
function mockFetch(outfit){
 const fetch=vi.fn(async url=>url==='/api/clothes'?{ok:true,json:async()=>({clothes})}:outfit);
 vi.stubGlobal('fetch',fetch);return fetch;
}
// 웹 화면(frontend)과 같은 응답: 완성된 코디, 추천 이유, 검색 조건, 날씨. 유사도는 들어 있지만 화면에는 보이지 않아야 한다
const outfitResponse={recommendation_id:'r1',reason:'출근에 맞는 단정한 코디예요.',plan:{reason:'출근',top:null,bottom:{clothing_type:'슬랙스'},outer:null},search_queries:{bottom:'단정한 검정 바지'},context_id:'c1',
 weather:{location_name:'서울',target_label:'내일 아침',temperature_c:3.24,feels_like_c:1,conditions:'맑음'},
 outfits:[{id:'o1',summary:'검정 바지 + 흰 셔츠 · 평균 유사도 87.6%',items:[{id:'bottom-1',name:'검정 바지',category:'bottom',similarity:.876},{id:'top-1',name:'흰 셔츠',category:'top',similarity:null}]}]};
test('sidebar filters categories and carries selected clothing into a full-outfit recommendation',async()=>{
 const fetch=mockFetch({ok:true,json:async()=>structuredClone(outfitResponse)});
 const user=userEvent.setup();render(<App/>);
 await screen.findByRole('button',{name:'흰 셔츠 선택'});
 expect(screen.queryByRole('button',{name:'검정 바지 선택'})).toBeNull();
 await user.click(screen.getByRole('button',{name:'하의 1'}));
 expect(screen.getByRole('button',{name:'검정 바지 선택'})).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'외투 1'}));
 expect(screen.getByRole('button',{name:'울 코트 선택'})).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'상의 1'}));
 await user.click(screen.getByRole('button',{name:'흰 셔츠 선택'}));
 await user.click(screen.getByRole('button',{name:'이 옷으로 추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 const first=await screen.findByRole('region',{name:'추천 코디 1'});
 expect(within(first).getByText('흰 셔츠 + 검정 바지')).toBeTruthy();         // 상의부터, 우리 이름으로
 expect(screen.getByText('3.2°C')).toBeTruthy();expect(screen.getByText(/내일 아침 예보/)).toBeTruthy();
 expect(screen.getByText('출근에 맞는 단정한 코디예요.')).toBeTruthy();
 expect(screen.getByText('직접 고른 옷이라 따로 찾지 않았습니다.')).toBeTruthy();expect(screen.getByText('단정한 검정 바지')).toBeTruthy();
 expect(screen.queryByText(/유사도|87\.6/)).toBeNull();                       // 유사도는 사용자에게 보이지 않는다
 const body=()=>JSON.parse(fetch.mock.calls.filter(([url])=>url==='/api/outfit').at(-1)[1].body);
 expect(body()).toEqual({query:'출근 코디',location:'서울',selected_clothing_ids:['top-1'],excluded_clothing_ids:[],previous_attempts:[]});
 expect(screen.queryByRole('region',{name:'오늘의 코디'})).toBeNull();
 await user.click(within(first).getByRole('button',{name:'이 코디로 할게요'}));
 const outfit=await screen.findByRole('region',{name:'오늘의 코디'});
 expect(await within(outfit).findByText('6번 칸')).toBeTruthy();   // 직접 고른 상의(기록의 3번 칸)
 expect(within(outfit).getByText('옷장 밖')).toBeTruthy();          // storage_location 이 null 인 하의
 await user.click(screen.getByRole('button',{name:'상의 1'}));
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 expect(screen.getByRole('region',{name:'추천 코디 1'})).toBeTruthy();   // 메뉴를 오가도 추천 결과가 남아 있다
 // 같은 요청으로 다른 코디를 세 번까지 더 받는다. 앞서 받은 코디를 함께 보낸다
 for(const left of [3,2,1]){
  await user.click(screen.getByRole('button',{name:`다른 코디 추천받기 (${left}회 남음)`}));
  await screen.findByText(`${5-left}번째 추천 · 1개의 코디를 추천했습니다. 마음에 드는 코디를 골라 주세요.`);
  expect(body().previous_attempts.length).toBe(4-left);
  expect(body().context_id).toBe('c1');   // 다시 받기는 서버가 보관한 앞 단계 결과를 다시 쓴다
 }
 expect(body().previous_attempts[0]).toEqual({plan:outfitResponse.plan,outfits:[['top-1','bottom-1']]});
 expect(screen.getByText('다시 받기 횟수를 모두 사용했습니다.')).toBeTruthy();
 // 다 쓰면 옷마다 빼기·넣기를 골라 새로 추천받는다
 await user.click(screen.getByRole('button',{name:'검정 바지 빼기'}));
 expect(screen.getAllByRole('button',{name:'검정 바지 빼기 취소'}).length).toBe(2);   // 카드 버튼과 '빼기로 한 옷' 칩
 await user.click(screen.getByRole('button',{name:'이 조건으로 새로 추천받기'}));
 await screen.findByText('1개의 코디를 추천했습니다. 마음에 드는 코디를 골라 주세요.');
 expect(body()).toMatchObject({excluded_clothing_ids:['bottom-1'],previous_attempts:[],selected_clothing_ids:['top-1']});
 expect(body().context_id).toBeUndefined();   // 조건을 바꿔 새로 받을 때는 처음부터
 expect(screen.getByRole('button',{name:'다른 코디 추천받기 (3회 남음)'})).toBeTruthy();
});
test('up to two clothes of different kinds can be chosen as the base of a recommendation',async()=>{
 const fetch=mockFetch({ok:true,json:async()=>structuredClone(outfitResponse)});
 const user=userEvent.setup();render(<App/>);
 await user.click(await screen.findByRole('button',{name:'흰 셔츠 선택'}));
 await user.click(screen.getByRole('button',{name:'하의 1'}));
 await user.click(screen.getByRole('button',{name:'검정 바지 선택'}));
 const bar=()=>within(screen.getByRole('group',{name:'고른 옷'}));
 expect(bar().getByText('고른 옷 2/2')).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'외투 1'}));
 expect(screen.getByRole('button',{name:'울 코트 선택'}).disabled).toBe(true);   // 세 번째 옷은 고를 수 없다
 expect(screen.getByText('최대 2벌까지 고를 수 있어요. 고른 옷을 다시 누르면 취소돼요.')).toBeTruthy();
 await user.click(bar().getByRole('button',{name:'고른 옷에서 검정 바지 빼기'}));
 expect(bar().getByText('고른 옷 1/2')).toBeTruthy();
 expect(screen.getByRole('button',{name:'울 코트 선택'}).disabled).toBe(false);
 await user.click(screen.getByRole('button',{name:'울 코트 선택'}));
 await user.click(screen.getByRole('button',{name:'이 옷으로 추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByRole('region',{name:'추천 코디 1'});
 const sent=JSON.parse(fetch.mock.calls.filter(([url])=>url==='/api/outfit').at(-1)[1].body);
 expect(sent.selected_clothing_ids).toEqual(['top-1','outer-1']);
});
test('a server that answers with something other than JSON gets a plain message',async()=>{
 mockFetch({ok:false,status:404,headers:new Headers({'Content-Type':'text/plain'}),json:async()=>JSON.parse('Not found')});
 const user=userEvent.setup();render(<App/>);
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('추천 서버가 제대로 답하지 않았습니다. 옷장 컴퓨터에서 서버를 다시 켜 주세요.');
});
test('stream progress is visible before final result, clarification recovers form',async()=>{
 let release;
 const stream=new ReadableStream({start(controller){release=controller;}});
 mockFetch({ok:true,headers:new Headers({'Content-Type':'application/x-ndjson'}),body:stream});
 const user=userEvent.setup();render(<App/>);
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'안녕');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 release.enqueue(new TextEncoder().encode(JSON.stringify({type:'progress',stage:'review',status:'running'})+'\n'));
 await waitFor(()=>expect(within(screen.getByRole('list',{name:'코디 추천 진행 상황'})).getByText('진행 중…')).toBeTruthy());
 expect(screen.getByRole('button',{name:'코디를 만들고 있어요…'}).disabled).toBe(true);
 release.enqueue(new TextEncoder().encode(JSON.stringify({type:'error',data:{status:'needs_clarification',error:'코디 요청을 다시 입력해 주세요.'}})+'\n'));release.close();
 await screen.findByText('코디 요청을 다시 입력해 주세요.');
 expect(screen.getByRole('button',{name:'코디 제안 받기'}).disabled).toBe(false);
 expect(document.activeElement).toBe(screen.getByLabelText('코디 요청'));
});
test('stream parser handles split Korean bytes and premature EOF',async()=>{
 const bytes=new TextEncoder().encode(JSON.stringify({type:'result',data:{message:'코디 완료'}})+'\n');
 const stream=new ReadableStream({start(controller){for(let i=0;i<bytes.length;i+=2)controller.enqueue(bytes.slice(i,i+2));controller.close();}});
 expect(await readOutfitResponse({headers:new Headers({'Content-Type':'application/x-ndjson'}),body:stream},()=>{})).toEqual({message:'코디 완료'});
 await expect(readOutfitResponse({headers:new Headers({'Content-Type':'application/x-ndjson'}),body:new ReadableStream({start(c){c.close();}})},()=>{})).rejects.toThrow('연결이 끊어졌습니다');
});
test('registering: the menu is locked while saving, and finishing goes to recommendations',async()=>{
 const server={state:'unchecked'};
 vi.stubGlobal('fetch',vi.fn(async url=>({ok:true,json:async()=>url==='/api/clothes'?{clothes}:url==='/hub/unregistered'?{clothes:[]}:url==='/hub/door'?{door:'closed'}:url==='/hub/registration'?{state:server.state}:{}})));
 const user=userEvent.setup();render(<App/>);
 await screen.findByRole('button',{name:'흰 셔츠 선택'});
 await user.click(screen.getByRole('button',{name:'옷 등록'}));
 const frame=screen.getByTitle('옷 등록'),doc=document.implementation.createHTMLDocument('');
 doc.body.innerHTML=`<main id="home"><button id="start"></button></main><header id="guide-bar"><p id="message"></p></header><section id="busy"><p id="busy-text">속성을 추출하는 중입니다</p></section><section id="result" hidden></section>`;
 Object.defineProperty(frame,'contentDocument',{value:doc});frame.dispatchEvent(new Event('load'));
 doc.getElementById('home').hidden=true;   // 분석 중
 await waitFor(()=>expect(screen.getByRole('button',{name:/추천 받기/}).disabled).toBe(true));
 expect(screen.getByText(/저장이 끝나면 다른 메뉴로/)).toBeTruthy();
 doc.getElementById('guide-bar').hidden=true;doc.getElementById('result').hidden=false;   // 결과 화면, 저장 확인 중
 window.dispatchEvent(new MessageEvent('message',{data:{type:'fitmate:finish'},origin:window.location.origin,source:frame.contentWindow}));
 await new Promise(resolve=>setTimeout(resolve,500));
 expect(screen.getByTitle('옷 등록')).toBeTruthy();   // 아직 확인 전이라 그대로
 server.state='saved';
 await waitFor(()=>expect(screen.queryByTitle('옷 등록')).toBeNull(),{timeout:5000});
 expect(screen.getByRole('heading',{name:'오늘은 무엇을 입을까요?'})).toBeTruthy();
 expect(screen.getByRole('button',{name:/추천 받기/}).disabled).toBe(false);
},15000);
test('the closet changing (/ws/closet) moves a garment to its new slot without reloading',async()=>{
 let sources=[];vi.stubGlobal('WebSocket',class{constructor(url){this.url=url;sources.push(this);}close(){}});
 let now=structuredClone(clothes);
 vi.stubGlobal('fetch',vi.fn(async url=>url==='/api/clothes'?{ok:true,json:async()=>({clothes:now})}:{ok:true,json:async()=>({clothes:[]})}));
 render(<App/>);
 await screen.findByText('6번 칸');                                            // 기록 3 = 화면 6번
 expect(sources.map(source=>source.url)).toEqual([`ws://${window.location.host}/ws/closet`]); // 이 사이트의 주소로(https 면 wss)
 now=now.map(item=>item.id==='top-1'?{...item,storage_location:'8'}:item);    // 문 카메라가 칸을 바꿨다
 sources[0].onmessage({data:'changed'});
 await screen.findByText('1번 칸');expect(screen.queryByText('6번 칸')).toBeNull();
});
