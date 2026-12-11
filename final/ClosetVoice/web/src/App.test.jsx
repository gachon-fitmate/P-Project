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
test('the closet filters categories and carries selected clothing into recommendation',async()=>{
 const fetch=mockFetch({ok:true,json:async()=>({plan:{reason:'출근 코디',top:{clothing_type:'셔츠',style:'단정',details:[]},bottom:{clothing_type:'단정한 검정 바지',style:'기본',details:['면']},outer:null},matches:{top:[],bottom:[{...clothes[1],similarity:.876}],outer:[]},selected_clothing:clothes[0]})});
 const user=userEvent.setup();render(<App/>);
 await user.click(await screen.findByRole('button',{name:/등록한 옷 3벌/}));
 await screen.findByRole('button',{name:'흰 셔츠 선택'});
 expect(screen.queryByRole('button',{name:'검정 바지 선택'})).toBeNull();
 await user.click(screen.getByRole('button',{name:'하의 1'}));
 expect(screen.getByRole('button',{name:'검정 바지 선택'})).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'외투 1'}));
 expect(screen.getByRole('button',{name:'울 코트 선택'})).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'상의 1'}));
 await user.click(screen.getByRole('button',{name:'흰 셔츠 선택'}));
 await user.click(screen.getByRole('button',{name:'이 옷으로 추천받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'추천받기'}));
 await screen.findByText('하의를 골라 주세요');
 expect(screen.getByText('출근 코디')).toBeTruthy();expect(screen.getByRole('region',{name:'정한 옷'}).textContent).toContain('흰 셔츠');
 expect(screen.queryByText(/유사도/)).toBeNull();expect(screen.getByRole('button',{name:'이렇게 입을게요'}).disabled).toBe(true);
 const call=fetch.mock.calls.find(([url])=>url==='/api/picks');
 expect(JSON.parse(call[1].body).selected_clothing_id).toBe('top-1');
 expect(screen.queryByRole('region',{name:'오늘의 코디'})).toBeNull();
 await user.click(screen.getByRole('button',{name:'검정 바지 선택'}));await user.click(screen.getByRole('button',{name:'이렇게 입을게요'}));
 const outfit=await screen.findByRole('region',{name:'오늘의 코디'});
 expect(await within(outfit).findByText('3번 칸')).toBeTruthy();   // 직접 고른 상의
 expect(within(outfit).getByText('옷장 밖')).toBeTruthy();          // storage_location 이 null 인 하의
 await user.click(screen.getByRole('button',{name:'뒤로'}));
 expect(screen.getByRole('button',{name:'검정 바지 선택'}).getAttribute('aria-pressed')).toBe('true');   // 돌아가도 고른 옷은 남는다
 await user.click(screen.getByRole('button',{name:'뒤로'}));await user.click(screen.getByRole('button',{name:'데이트'}));
 expect(screen.getByLabelText('코디 요청').value).toBe('오늘 데이트할 때 입을 코디를 추천해 줘');
});
test('stream progress is visible before final result, clarification recovers form',async()=>{
 let release;
 const stream=new ReadableStream({start(controller){release=controller;}});
 mockFetch({ok:true,headers:new Headers({'Content-Type':'application/x-ndjson'}),body:stream});
 const user=userEvent.setup();render(<App/>);await screen.findByText('등록한 옷 3벌');
 await user.click(screen.getByRole('button',{name:'코디 추천받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'안녕');
 await user.click(screen.getByRole('button',{name:'추천받기'}));
 release.enqueue(new TextEncoder().encode(JSON.stringify({type:'progress',stage:'review',status:'running'})+'\n'));
 await waitFor(()=>expect(within(screen.getByRole('list',{name:'코디 추천 진행 상황'})).getByText('진행 중…')).toBeTruthy());
 expect(screen.getByRole('button',{name:'옷을 고르고 있어요…'}).disabled).toBe(true);
 release.enqueue(new TextEncoder().encode(JSON.stringify({type:'error',data:{status:'needs_clarification',error:'코디 요청을 다시 입력해 주세요.'}})+'\n'));release.close();
 await screen.findByText('코디 요청을 다시 입력해 주세요.');
 expect(screen.getByRole('button',{name:'추천받기'}).disabled).toBe(false);
 expect(document.activeElement).toBe(screen.getByLabelText('코디 요청'));
});
test('stream parser handles split Korean bytes and premature EOF',async()=>{
 const bytes=new TextEncoder().encode(JSON.stringify({type:'result',data:{message:'코디 완료'}})+'\n');
 const stream=new ReadableStream({start(controller){for(let i=0;i<bytes.length;i+=2)controller.enqueue(bytes.slice(i,i+2));controller.close();}});
 expect(await readOutfitResponse({headers:new Headers({'Content-Type':'application/x-ndjson'}),body:stream},()=>{})).toEqual({message:'코디 완료'});
 await expect(readOutfitResponse({headers:new Headers({'Content-Type':'application/x-ndjson'}),body:new ReadableStream({start(c){c.close();}})},()=>{})).rejects.toThrow('연결이 끊어졌습니다');
});
test('when the outfit is settled the LEDs of its slots light up; only an app closet is offered the real one',async()=>{
 const raw={...clothes[0],storage_location:'33번 칸',similarity:.9}; // 추천 응답의 위치는 쓰지 않는다
 const outfit={ok:true,json:async()=>({plan:{reason:'',top:null,bottom:null,outer:null},matches:{top:[raw],bottom:[{...clothes[1],similarity:.8}],outer:[]},selected_clothing:null})};
 const lit=[];let real=false;
 vi.stubGlobal('fetch',vi.fn(async(url,options)=>{
  if(url==='/api/clothes')return {ok:true,json:async()=>({clothes})};
  if(url==='/hub/closet')return {ok:real,status:real?200:404,json:async()=>({})};
  if(url==='/hub/led'){lit.push(JSON.parse(options.body).slots);return {ok:true,json:async()=>({ok:true})};}
  return url==='/api/picks'?outfit:{ok:false,status:500};
 }));
 const {unmount}=render(<App/>);
 expect(await screen.findByLabelText('실제 옷장 연결')).toBeTruthy();unmount();
 real=true;const user=userEvent.setup();render(<App/>);
 await screen.findByText('등록한 옷 3벌');
 expect(screen.queryByLabelText('실제 옷장 연결')).toBeNull();
 await user.click(screen.getByRole('button',{name:'코디 추천받기'}));
 await user.type(screen.getByLabelText('코디 요청'),'출근 코디');
 await user.click(screen.getByRole('button',{name:'추천받기'}));
 await screen.findByText('상의를 골라 주세요');expect(screen.getByText('3번 칸에 있어요')).toBeTruthy();
 await user.click(screen.getByRole('button',{name:'흰 셔츠 선택'}));await user.click(screen.getByRole('button',{name:'다음'}));
 await user.click(screen.getByRole('button',{name:'검정 바지 선택'}));
 expect(lit).toEqual([]); // 아직 정하지 않았다
 await user.click(screen.getByRole('button',{name:'이렇게 입을게요'}));
 expect(await screen.findByText('불은 30초 동안 켜져 있어요.')).toBeTruthy();
 expect(lit).toEqual([[3]]); // 옷장 밖인 하의는 빠진다
 await user.click(screen.getByRole('button',{name:'다시 켜기'}));await waitFor(()=>expect(lit).toEqual([[3],[3]]));
 await user.click(await screen.findByRole('button',{name:'다 꺼냈어요'}));await user.click(screen.getByRole('button',{name:'옷장'}));
 await user.click(screen.getByRole('button',{name:'흰 셔츠 불 켜기'}));await screen.findByText('3번 칸에 불을 켰어요.');expect(lit.length).toBe(3);
});
