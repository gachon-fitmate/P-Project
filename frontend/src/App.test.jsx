import React from 'react';
import {afterEach,beforeEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,waitFor,within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {App,THEME_KEY,initialChristmas} from './main';
import {readOutfitResponse} from './api';

// 테스트는 날짜(12월이면 크리스마스 테마)에 따라 달라지지 않도록 기본 테마로 고정한다.
beforeEach(()=>localStorage.setItem(THEME_KEY,'default'));
afterEach(()=>{cleanup();vi.unstubAllGlobals();localStorage.clear();});
const clothes=[{id:'top-1',name:'흰 셔츠',category:'top'},{id:'bottom-1',name:'검정 바지',category:'bottom'},{id:'outer-1',name:'울 코트',category:'outer'}];
function mockFetch(outfit){
 const fetch=vi.fn(async url=>url==='/api/clothes'?{ok:true,json:async()=>({clothes})}:outfit);
 vi.stubGlobal('fetch',fetch);return fetch;
}
test('sidebar filters categories and carries selected clothing into recommendation',async()=>{
 const fetch=mockFetch({ok:true,json:async()=>({recommendation_id:'rec-1',reason:'출근에 맞는 단정한 코디',search_queries:{bottom:'단정한 검정 바지'},outfits:[{id:'outfit-1',summary:'흰색 셔츠 + 검정 슬랙스',items:[{...clothes[0],similarity:null},{...clothes[1],similarity:.876}]},{id:'outfit-2',summary:'흰색 셔츠 + 회색 슬랙스',items:[{...clothes[0],similarity:null},{...clothes[1],id:'bottom-2',similarity:.801}]}]})});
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
 await screen.findByText('단정한 검정 바지');
 // API가 유사도를 보내도 화면에는 유사도를 보이지 않는다.
 expect(screen.queryByText(/유사도/)).toBeNull();
 // 공통 추천 이유는 한 번만, 코디마다 실제 옷 요약이 보이고 추천 ID는 보이지 않는다.
 expect(screen.getAllByText('출근에 맞는 단정한 코디')).toHaveLength(1);
 expect(screen.getByText('흰색 셔츠 + 검정 슬랙스')).toBeTruthy();
 expect(screen.getByText('흰색 셔츠 + 회색 슬랙스')).toBeTruthy();
 expect(screen.queryByText(/추천 ID/)).toBeNull();
 const call=fetch.mock.calls.find(([url])=>url==='/api/outfit');
 expect(JSON.parse(call[1].body).selected_clothing_ids).toEqual(['top-1']);
 await user.click(screen.getByRole('button',{name:'상의 1'}));
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 expect(screen.getByText('흰색 셔츠 + 검정 슬랙스')).toBeTruthy();
});
test('stream progress is visible before final result, clarification recovers form',async()=>{
 let release;
 const stream=new ReadableStream({start(controller){release=controller;}});
 const fetch=mockFetch({ok:true,headers:new Headers({'Content-Type':'application/x-ndjson'}),body:stream});
 const user=userEvent.setup();render(<App/>);
 await screen.findByRole('button',{name:'흰 셔츠 선택'});
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'안녕');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 release.enqueue(new TextEncoder().encode(JSON.stringify({type:'progress',stage:'review',status:'running'})+'\n'));
 await waitFor(()=>expect(within(screen.getByRole('list',{name:'코디 추천 진행 상황'})).getByText('진행 중…')).toBeTruthy());
 expect(screen.getByRole('button',{name:'코디를 만들고 있어요…'}).disabled).toBe(true);
 // 추천을 받는 동안에는 모든 버튼이 막혀 추가 요청이나 화면 이동이 일어나지 않는다.
 for(const name of ['상의 1','하의 1','외투 1','새로고침'])expect(screen.getByRole('button',{name,hidden:true}).disabled).toBe(true);
 const calls=fetch.mock.calls.length;
 await user.click(screen.getByRole('button',{name:'상의 1'}));
 expect(fetch.mock.calls.length).toBe(calls);
 expect(screen.getByRole('heading',{name:'오늘은 무엇을 입을까요?'})).toBeTruthy();
 release.enqueue(new TextEncoder().encode(JSON.stringify({type:'error',data:{status:'needs_clarification',error:'코디 요청을 다시 입력해 주세요.'}})+'\n'));release.close();
 await screen.findByText('코디 요청을 다시 입력해 주세요.');
 expect(screen.getByRole('button',{name:'코디 제안 받기'}).disabled).toBe(false);
 expect(screen.getByRole('button',{name:'상의 1'}).disabled).toBe(false);
 expect(document.activeElement).toBe(screen.getByLabelText('코디 요청'));
});
test('stream parser handles split Korean bytes and premature EOF',async()=>{
 const bytes=new TextEncoder().encode(JSON.stringify({type:'result',data:{message:'코디 완료'}})+'\n');
 const stream=new ReadableStream({start(controller){for(let i=0;i<bytes.length;i+=2)controller.enqueue(bytes.slice(i,i+2));controller.close();}});
 expect(await readOutfitResponse({headers:new Headers({'Content-Type':'application/x-ndjson'}),body:stream},()=>{})).toEqual({message:'코디 완료'});
 await expect(readOutfitResponse({headers:new Headers({'Content-Type':'application/x-ndjson'}),body:new ReadableStream({start(c){c.close();}})},()=>{})).rejects.toThrow('연결이 끊어졌습니다');
});
test('retrying stage is shown as retry, then completes without an error state',async()=>{
 let release;
 const stream=new ReadableStream({start(controller){release=controller;}});
 mockFetch({ok:true,headers:new Headers({'Content-Type':'application/x-ndjson'}),body:stream});
 const user=userEvent.setup();render(<App/>);
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 const send=event=>release.enqueue(new TextEncoder().encode(JSON.stringify(event)+'\n'));
 const progress=()=>screen.getByRole('list',{name:'코디 추천 진행 상황'});
 send({type:'progress',stage:'weather',status:'running'});
 send({type:'progress',stage:'weather',status:'running',retry:1});
 await waitFor(()=>expect(within(progress()).getByText('재시도 중…')).toBeTruthy());
 expect(screen.getByText('날씨 조회 · 재시도 중…')).toBeTruthy();
 expect(within(progress()).getByText('↻ 날씨 조회').closest('li').dataset.status).toBe('retrying');
 send({type:'progress',stage:'weather',status:'completed'});
 await waitFor(()=>expect(within(progress()).getByText('✓ 날씨 조회')).toBeTruthy());
 expect(within(progress()).queryByText('재시도 중…')).toBeNull();
 expect(within(progress()).queryByText('실패')).toBeNull();
 send({type:'result',data:{recommendation_id:'rec-1',outfits:[]}});release.close();
 await screen.findByText('조건에 맞는 코디를 만들 옷이 부족합니다. 요청이나 선택한 옷을 바꿔 주세요.');
});
test('location button flips the card to show storage location without selecting it',async()=>{
 const located=[{id:'top-1',name:'흰 셔츠',category:'top',storage_location:'옷장 왼쪽 2번 칸',is_available:false,location_verified_at:'2026-12-11T04:30:00Z'},{id:'top-2',name:'회색 니트',category:'top'}];
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({clothes:located})})));
 const user=userEvent.setup();render(<App/>);
 const toggle=await screen.findByRole('button',{name:'흰 셔츠 위치 보기'});
 const flip=toggle.closest('.flip');
 expect(flip.classList.contains('flipped')).toBe(false);
 expect(flip.querySelector('.back').hasAttribute('inert')).toBe(true);
 await user.click(toggle);
 expect(flip.classList.contains('flipped')).toBe(true);
 expect(flip.querySelector('.front').hasAttribute('inert')).toBe(true);
 expect(within(flip).getByText('옷장 왼쪽 2번 칸')).toBeTruthy();
 expect(within(flip).getByText('옷장 밖에 있어요')).toBeTruthy();
 // 뒷면 맨 아래에 '위치 밝히기' 버튼이 있고, 눌러도 아무 요청을 보내지 않는다.
 const locate=within(flip.querySelector('.back')).getByRole('button',{name:'위치 밝히기'});
 const calls=fetch.mock.calls.length;
 await user.click(locate);
 expect(fetch.mock.calls.length).toBe(calls);
 expect(flip.classList.contains('flipped')).toBe(true);
 expect(within(flip).getByText(/확인$/)).toBeTruthy();
 expect(screen.queryByText('선택한 옷')).toBeNull();
 await user.click(screen.getByRole('button',{name:'흰 셔츠 사진 보기'}));
 expect(flip.classList.contains('flipped')).toBe(false);
 await user.click(screen.getByRole('button',{name:'회색 니트 위치 보기'}));
 const other=screen.getByRole('button',{name:'회색 니트 사진 보기'}).closest('.flip');
 expect(within(other).getByText('위치 정보 없음')).toBeTruthy();
 expect(within(other).queryByText(/옷장 (안|밖)에/)).toBeNull();
});
test('retry sends every previous recommendation, at most three times, only for the same request',async()=>{
 const plan=n=>({top:{clothing_type:'셔츠',colors:['흰색'],pattern:'무지',sleeve_length:'긴소매',garment_length:'보통',description:`${n}번째`},bottom:{clothing_type:'슬랙스',colors:['회색'],pattern:'무지',sleeve_length:'해당 없음',garment_length:'긺',description:'단정한'},outer:null,reason:'출근'});
 let round=0;
 const fetch=vi.fn(async url=>{
  if(url==='/api/clothes')return {ok:true,json:async()=>({clothes})};
  round+=1;
  return {ok:true,json:async()=>({recommendation_id:`rec-${round}`,reason:'출근',plan:plan(round),search_queries:{},outfits:[{id:`o-${round}`,summary:`코디 ${round}`,items:[{...clothes[0],similarity:.9},{...clothes[1],similarity:.8}]}]})};
 });
 vi.stubGlobal('fetch',fetch);
 const user=userEvent.setup();render(<App/>);
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('코디 1');
 const bodies=()=>fetch.mock.calls.filter(([url])=>url==='/api/outfit').map(([,init])=>JSON.parse(init.body));
 expect(bodies()[0].previous_attempts).toEqual([]);
 for(const left of [3,2,1]){
  await user.click(screen.getByRole('button',{name:`다른 코디 추천받기 (${left}회 남음)`}));
  await screen.findByText(`코디 ${5-left}`);
 }
 const sent=bodies();
 // 다시 받을 때마다 같은 조건에 이전 추천 전부(코디 조건 + 보여 준 조합의 옷 id)를 덧붙인다.
 expect(sent.map(body=>body.previous_attempts.length)).toEqual([0,1,2,3]);
 expect(sent.every(body=>body.query==='출근 코디'&&body.location==='서울')).toBe(true);
 expect(sent[3].previous_attempts.map(attempt=>attempt.plan.top.description)).toEqual(['1번째','2번째','3번째']);
 expect(sent[1].previous_attempts[0].outfits).toEqual([['top-1','bottom-1']]);
 expect(screen.getByText(/4번째 추천/)).toBeTruthy();
 // 세 번 다 쓰면 더 보낼 수 없다.
 const used=screen.getByRole('button',{name:'다른 코디 추천받기 (0회 남음)'});
 expect(used.disabled).toBe(true);
 expect(screen.getByText('다시 받기 횟수를 모두 사용했습니다.')).toBeTruthy();
 // 새로 '코디 제안 받기'를 하면 처음부터 다시 센다.
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('코디 5');
 expect(bodies()[4].previous_attempts).toEqual([]);
 // 요청 문구를 바꾸면 다시 받기는 막힌다.
 await user.type(screen.getByLabelText('코디 요청'),' 편하게');
 expect(screen.getByRole('button',{name:'다른 코디 추천받기 (3회 남음)'}).disabled).toBe(true);
 expect(screen.getByText(/요청이 바뀌었습니다/)).toBeTruthy();
});
test('network failure shows a Korean retry message instead of the browser error',async()=>{
 vi.stubGlobal('fetch',vi.fn(async url=>{if(url==='/api/clothes')return {ok:true,json:async()=>({clothes})};throw new TypeError('Failed to fetch');}));
 const user=userEvent.setup();render(<App/>);
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.');
 expect(screen.queryByText('Failed to fetch')).toBeNull();
});

test('shows forecast weather for the requested time with the recommendation',async()=>{
 mockFetch({ok:true,json:async()=>({recommendation_id:'rec-1',reason:'쌀쌀한 저녁',weather:{temperature_c:2.46,feels_like_c:-1.2,conditions:'맑음',location_name:'서울특별시',target_time:'2026-12-12T19:00:00+09:00',target_label:'12월 12일(토) 저녁'},search_queries:{},outfits:[{id:'o-1',summary:'코디',items:[{...clothes[0],similarity:.9}]}]})});
 const user=userEvent.setup();render(<App/>);
 await screen.findByRole('button',{name:'흰 셔츠 선택'});
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 expect(screen.getByLabelText('지역').getAttribute('placeholder')).toContain('국내');
 await user.type(screen.getByLabelText('코디 요청'),'내일 저녁 약속 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 const weather=await screen.findByRole('region',{name:'날씨'});
 expect(within(weather).getByText('날씨 · 서울특별시 · 12월 12일(토) 저녁 예보')).toBeTruthy();
 expect(within(weather).getByText('2.5°C')).toBeTruthy();
 expect(weather.textContent).toContain('체감 -1.2°C');
 expect(weather.textContent).toContain('맑음');
});

test('retry button is locked while a recommendation is running',async()=>{
 let release;const outfit=n=>({ok:true,json:async()=>({recommendation_id:`rec-${n}`,reason:'출근',plan:{top:null,bottom:null,outer:null,reason:'출근'},search_queries:{},outfits:[{id:`o-${n}`,summary:`코디 ${n}`,items:[{...clothes[0],similarity:.9}]}]})});
 let round=0;
 const fetch=vi.fn(async url=>{
  if(url==='/api/clothes')return {ok:true,json:async()=>({clothes})};
  round+=1;if(round===1)return outfit(1);
  await new Promise(resolve=>{release=resolve;});return outfit(round);
 });
 vi.stubGlobal('fetch',fetch);
 const user=userEvent.setup();render(<App/>);
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('코디 1');
 await user.click(screen.getByRole('button',{name:'다른 코디 추천받기 (3회 남음)'}));
 const locked=await screen.findByRole('button',{name:'다른 코디를 찾고 있어요…'});
 expect(locked.disabled).toBe(true);
 expect(screen.getByText('추천이 끝날 때까지 다시 받을 수 없습니다.')).toBeTruthy();
 // 다시 받는 동안에는 '코디 제안 받기'도 함께 막힌다.
 const submit=screen.getByRole('button',{name:'다른 코디를 찾는 중이에요…'});
 expect(submit.disabled).toBe(true);
 expect(screen.queryByRole('button',{name:'코디 제안 받기'})).toBeNull();
 await user.click(locked);await user.click(locked);await user.click(submit);
 const outfitCalls=()=>fetch.mock.calls.filter(([url])=>url==='/api/outfit').length;
 expect(outfitCalls()).toBe(2);
 release();
 await screen.findByText('코디 2');
 expect(screen.getByRole('button',{name:'다른 코디 추천받기 (2회 남음)'}).disabled).toBe(false);
 expect(screen.getByRole('button',{name:'코디 제안 받기'}).disabled).toBe(false);
 expect(outfitCalls()).toBe(2);
});

test('after retries run out, items can be excluded or kept for a fresh recommendation',async()=>{
 let round=0;
 const fetch=vi.fn(async url=>{
  if(url==='/api/clothes')return {ok:true,json:async()=>({clothes})};
  round+=1;
  return {ok:true,json:async()=>({recommendation_id:`rec-${round}`,reason:'출근',plan:{top:null,bottom:null,outer:null,reason:`${round}`},search_queries:{},outfits:[{id:`o-${round}`,summary:`코디 ${round}`,items:[{...clothes[0],similarity:.9},{...clothes[1],similarity:.8}]}]})};
 });
 vi.stubGlobal('fetch',fetch);
 const user=userEvent.setup();render(<App/>);
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('코디 1');
 // 다시 받기가 남아 있는 동안에는 빼기·넣기가 보이지 않는다.
 expect(screen.queryByRole('button',{name:'흰 셔츠 빼기'})).toBeNull();
 for(const left of [3,2,1]){
  await user.click(screen.getByRole('button',{name:`다른 코디 추천받기 (${left}회 남음)`}));
  await screen.findByText(`코디 ${5-left}`);
 }
 expect(screen.getByRole('region',{name:'조건 바꿔 새로 추천받기'})).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'흰 셔츠 빼기'}));
 expect(screen.getByRole('button',{name:'흰 셔츠 빼기 취소',pressed:true})).toBeTruthy();
 expect(within(screen.getByRole('group',{name:'빼기로 한 옷'})).getByText('흰 셔츠 ✕')).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'검정 바지 넣기'}));
 expect(screen.getByText('기준 옷:',{exact:false}).textContent).toContain('검정 바지');
 await user.click(screen.getByRole('button',{name:'이 조건으로 새로 추천받기'}));
 await screen.findByText('코디 5');
 const body=JSON.parse(fetch.mock.calls.filter(([url])=>url==='/api/outfit').at(-1)[1].body);
 expect(body.excluded_clothing_ids).toEqual(['top-1']);
 expect(body.selected_clothing_ids).toEqual(['bottom-1']);
 expect(body.previous_attempts).toEqual([]);
 // 새 추천이므로 다시 받기 횟수가 리셋되고, 같은 조건(뺀 옷 포함)으로 다시 받을 수 있다.
 await user.click(screen.getByRole('button',{name:'다른 코디 추천받기 (3회 남음)'}));
 await screen.findByText('코디 6');
 const again=JSON.parse(fetch.mock.calls.filter(([url])=>url==='/api/outfit').at(-1)[1].body);
 expect(again.excluded_clothing_ids).toEqual(['top-1']);
 expect(again.previous_attempts).toHaveLength(1);
 // 빼기로 한 옷은 칩에서 취소할 수 있다.
 await user.click(screen.getByRole('button',{name:'흰 셔츠 빼기 취소'}));
 expect(screen.queryByRole('group',{name:'빼기로 한 옷'})).toBeNull();
});
test('up to two clothes, one per category, and clicking again cancels',async()=>{
 const wardrobe=[...clothes,{id:'top-2',name:'회색 니트',category:'top',photo_url:'https://example.test/knit.jpg'}];
 const fetch=vi.fn(async url=>url==='/api/clothes'?{ok:true,json:async()=>({clothes:wardrobe})}:{ok:true,json:async()=>({recommendation_id:'rec-1',reason:'출근',search_queries:{},outfits:[]})});
 vi.stubGlobal('fetch',fetch);
 const user=userEvent.setup();render(<App/>);
 await user.click(await screen.findByRole('button',{name:'흰 셔츠 선택'}));
 // 같은 영역(상의)의 다른 옷은 고를 수 없고, 이유가 안내된다.
 expect(screen.getByRole('button',{name:'회색 니트 선택'}).disabled).toBe(true);
 expect(screen.getByRole('note').textContent).toContain('상의는 이미 한 벌을 골랐어요');
 // 고른 옷을 다시 누르면 취소되고 같은 영역을 다시 고를 수 있다.
 await user.click(screen.getByRole('button',{name:'흰 셔츠 선택 취소'}));
 expect(screen.getByRole('button',{name:'회색 니트 선택'}).disabled).toBe(false);
 await user.click(screen.getByRole('button',{name:'회색 니트 선택'}));
 await user.click(screen.getByRole('button',{name:'하의 1'}));
 await user.click(screen.getByRole('button',{name:'검정 바지 선택'}));
 // 두 벌을 고르면 남은 영역(외투)도 더 고를 수 없다.
 await user.click(screen.getByRole('button',{name:'외투 1'}));
 expect(screen.getByRole('button',{name:'울 코트 선택'}).disabled).toBe(true);
 expect(screen.getByRole('note').textContent).toContain('최대 2벌까지');
 expect(within(screen.getByRole('group',{name:'고른 옷'})).getByText('고른 옷 2/2')).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'이 옷으로 추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await waitFor(()=>expect(fetch.mock.calls.some(([url])=>url==='/api/outfit')).toBe(true));
 const body=JSON.parse(fetch.mock.calls.find(([url])=>url==='/api/outfit')[1].body);
 expect(body.selected_clothing_ids).toEqual(['top-2','bottom-1']);
 // 추천 화면에서 한 벌만 빼면 나머지는 그대로 남는다.
 // 추천 화면에는 고른 옷이 사진으로 보이고, 사진을 누르면 선택이 취소되지만 사진은 흐리게 남는다.
 const shelf=screen.getByRole('group',{name:'기준 옷'});
 expect(within(shelf).getByAltText('회색 니트')).toBeTruthy();
 await user.click(within(shelf).getByRole('button',{name:'기준 옷 회색 니트 선택 취소'}));
 expect(within(shelf).getByText(/고른 옷 1\/2/)).toBeTruthy();
 const cancelled=within(shelf).getByRole('button',{name:'기준 옷 회색 니트 다시 선택'});
 expect(cancelled.getAttribute('aria-pressed')).toBe('false');
 expect(within(cancelled).getByText('선택 취소됨')).toBeTruthy();
 expect(within(cancelled).getByAltText('회색 니트')).toBeTruthy();
 // 다시 누르면 다시 선택되고, 요청에도 다시 담긴다.
 await user.click(cancelled);
 expect(within(shelf).getByText(/고른 옷 2\/2/)).toBeTruthy();
 expect(within(shelf).queryByText('선택 취소됨')).toBeNull();
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await waitFor(()=>expect(fetch.mock.calls.filter(([url])=>url==='/api/outfit')).toHaveLength(2));
 expect(JSON.parse(fetch.mock.calls.filter(([url])=>url==='/api/outfit').at(-1)[1].body).selected_clothing_ids).toEqual(['top-2','bottom-1']);
});
// 다시 받기에서 새 코디가 없으면 팝업이 뜨고, 고른 선택지에 맞춰 처음 상태에서 새로 추천받는다.
async function stuckAfterRetry(){
 const plan={top:null,bottom:null,outer:null,reason:'출근'};
 const found=n=>({ok:true,json:async()=>({recommendation_id:`rec-${n}`,reason:'출근',plan,search_queries:{},outfits:[{id:`o-${n}`,summary:`코디 ${n}`,items:[{...clothes[0],similarity:null},{...clothes[1],similarity:null}]}]})});
 const none={ok:true,json:async()=>({recommendation_id:'rec-x',reason:'출근',plan,search_queries:{},outfits:[]})};
 const replies=[found(1),none,none,found(2)];
 const fetch=vi.fn(async url=>url==='/api/clothes'?{ok:true,json:async()=>({clothes})}:replies.shift());
 vi.stubGlobal('fetch',fetch);
 const user=userEvent.setup();render(<App/>);
 await user.click(await screen.findByRole('button',{name:'흰 셔츠 선택'}));
 await user.click(screen.getByRole('button',{name:'하의 1'}));
 await user.click(screen.getByRole('button',{name:'검정 바지 선택'}));
 await user.click(screen.getByRole('button',{name:'이 옷으로 추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('코디 1');
 await user.click(screen.getByRole('button',{name:'다른 코디 추천받기 (3회 남음)'}));
 await screen.findByRole('dialog',{name:'더 이상 다른 코디를 찾지 못했어요'});
 const outfitBodies=()=>fetch.mock.calls.filter(([url])=>url==='/api/outfit').map(([,init])=>JSON.parse(init.body));
 return {user,outfitBodies};
}
test('no new outfit on retry opens popup; close keeps screen, keep-one starts over',async()=>{
 const {user,outfitBodies}=await stuckAfterRetry();
 // 닫기: 화면은 그대로이고 다시 받기를 이어서 할 수 있다.
 await user.click(screen.getByRole('button',{name:'닫기'}));
 expect(screen.queryByRole('dialog')).toBeNull();
 await user.click(screen.getByRole('button',{name:'다른 코디 추천받기 (2회 남음)'}));
 const dialog=await screen.findByRole('dialog');
 await user.click(within(dialog).getByRole('button',{name:'흰 셔츠만 남기기'}));
 await screen.findByText('코디 2');
 expect(screen.queryByRole('dialog')).toBeNull();
 const last=outfitBodies().at(-1);
 expect(last.selected_clothing_ids).toEqual(['top-1']);
 expect(last.previous_attempts).toEqual([]);
 expect(last.query).toBe('출근 코디');
 // 처음 상태로 돌아가 다시 받기 횟수도 3회로 리셋된다.
 expect(screen.getByRole('button',{name:'다른 코디 추천받기 (3회 남음)'})).toBeTruthy();
 expect(within(screen.getByRole('group',{name:'기준 옷'})).getByText(/고른 옷 1\/2/)).toBeTruthy();
});
test('popup can hand everything to the agent or go back to edit the request',async()=>{
 const {user,outfitBodies}=await stuckAfterRetry();
 await user.click(screen.getByRole('button',{name:/에이전트에게 맡기기/}));
 await waitFor(()=>expect(outfitBodies()).toHaveLength(3));
 expect(outfitBodies().at(-1).selected_clothing_ids).toEqual([]);
 expect(outfitBodies().at(-1).previous_attempts).toEqual([]);
 // 맡긴 추천도 새 코디가 없으면 팝업이 다시 뜨지 않는다(다시 받기가 아니므로). 요청 바꾸기는 입력칸으로 보낸다.
 await screen.findByText('조건에 맞는 코디를 만들 옷이 부족합니다. 요청이나 선택한 옷을 바꿔 주세요.');
 expect(screen.queryByRole('dialog')).toBeNull();
});
test('edit request from popup focuses the request box without a new request',async()=>{
 const {user,outfitBodies}=await stuckAfterRetry();
 await user.click(screen.getByRole('button',{name:'요청 바꾸기'}));
 expect(screen.queryByRole('dialog')).toBeNull();
 expect(document.activeElement).toBe(screen.getByLabelText('코디 요청'));
 expect(outfitBodies()).toHaveLength(2);
 expect(screen.getByLabelText('코디 요청').value).toBe('출근 코디');
});
test('retry sends the server context id, new requests do not',async()=>{
 const plan={top:null,bottom:null,outer:null,reason:'출근'};
 let n=0;
 const fetch=vi.fn(async url=>url==='/api/clothes'?{ok:true,json:async()=>({clothes})}:(n+=1,{ok:true,json:async()=>({recommendation_id:`rec-${n}`,context_id:'ctx-1',reason:'출근',plan,search_queries:{},outfits:[{id:`o-${n}`,summary:`코디 ${n}`,items:[{...clothes[0],similarity:.9}]}]})}));
 vi.stubGlobal('fetch',fetch);
 const user=userEvent.setup();render(<App/>);
 await screen.findByRole('button',{name:'흰 셔츠 선택'});
 await user.click(screen.getByRole('button',{name:'추천 받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('코디 1');
 await user.click(screen.getByRole('button',{name:'다른 코디 추천받기 (3회 남음)'}));
 await screen.findByText('코디 2');
 await user.click(screen.getByRole('button',{name:'코디 제안 받기'}));
 await screen.findByText('코디 3');
 const bodies=fetch.mock.calls.filter(([url])=>url==='/api/outfit').map(([,init])=>JSON.parse(init.body));
 expect(bodies.map(body=>body.context_id)).toEqual([undefined,'ctx-1',undefined]);
});
test('christmas theme turns on in December unless the user chose otherwise',()=>{
 expect(initialChristmas(new Date(2026,11,1),null)).toBe(true);
 expect(initialChristmas(new Date(2026,5,1),null)).toBe(false);
 expect(initialChristmas(new Date(2026,11,1),'default')).toBe(false);
 expect(initialChristmas(new Date(2026,5,1),'christmas')).toBe(true);
});
test('theme toggle switches the christmas theme and remembers the choice',async()=>{
 mockFetch({ok:true,json:async()=>({})});
 const user=userEvent.setup();render(<App/>);
 expect(document.body.classList.contains('theme-christmas')).toBe(false);
 await user.click(screen.getByRole('button',{name:'🎄 크리스마스 테마 켜기'}));
 expect(document.body.classList.contains('theme-christmas')).toBe(true);
 expect(localStorage.getItem(THEME_KEY)).toBe('christmas');
 expect(screen.getByRole('heading',{name:'크리스마스엔 무엇을 입을까요?',hidden:true})).toBeTruthy();
 // 눈은 화면 읽기 프로그램에 읽히지 않는 장식이다.
 expect(document.querySelector('.snow').getAttribute('aria-hidden')).toBe('true');
 // 기능 버튼 이름은 테마와 상관없이 같다.
 expect(screen.getByRole('button',{name:'추천 받기'})).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'🎄 크리스마스 테마 끄기'}));
 expect(document.body.classList.contains('theme-christmas')).toBe(false);
 expect(localStorage.getItem(THEME_KEY)).toBe('default');
 expect(document.querySelector('.snow')).toBeNull();
});
test('service is shown as Fitmate',async()=>{
 mockFetch({ok:true,json:async()=>({})});
 render(<App/>);
 const home=screen.getByRole('link',{name:'Fitmate 홈'});
 expect(home.textContent).toContain('Fitmate');
 expect(screen.getByText(/Fitmate · MY PERSONAL WARDROBE/)).toBeTruthy();
});
