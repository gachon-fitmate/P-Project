import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {App} from './main';
import {Register} from './service';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
// hj 등록 화면에서 이 사이트가 보는 부분만
const page=`<main id="home"><button id="start">옷 등록하기</button></main><header id="guide-bar" hidden><p id="message"></p></header>
 <section id="busy" hidden><p id="busy-text"></p></section><section id="result" hidden><button id="next"></button></section>`;

test('the door may be opened only after the database was read back',async()=>{
 const server={state:'ready',door:'closed'},said=[],control={current:null};
 vi.stubGlobal('fetch',async url=>({ok:true,json:async()=>url==='/hub/door'?{door:server.door}:{state:server.state}}));
 render(<Register target="U1" control={control} onGuide={text=>said.push(text)}/>);
 const frame=screen.getByTitle('옷 등록'),doc=document.implementation.createHTMLDocument(''),at=id=>doc.getElementById(id),door=()=>screen.getByRole('status').textContent;
 doc.body.innerHTML=page;Object.defineProperty(frame,'contentDocument',{value:doc});fireEvent.load(frame);
 const show=async(id,change=()=>{})=>act(async()=>{for(const name of ['home','guide-bar','busy','result'])at(name).hidden=!(name===id||id==='busy'&&name==='guide-bar');change();});
 const becomes=text=>waitFor(()=>expect(door()).toContain(text),{timeout:5000});
 const says=text=>waitFor(()=>expect(said.at(-1)).toContain(text)); // 글이 바뀐 바로 뒤에 말한다
 expect(door()).toContain('꺼내고, 문을 닫은 뒤');
 let pressed=false;at('start').onclick=()=>{pressed=true;};
 expect(control.current(['start','next'])).toBe(true);expect(pressed).toBe(true);

 await show('guide-bar',()=>{at('message').textContent='옷의 앞면을 보여주세요';});
 await becomes('아직 열지 마세요');await says('옷의 앞면을 보여주세요');
 server.door='open';await becomes('문이 열려 있습니다');await says('닫아 주세요');   // 미리 열었다
 server.door='closed';await becomes('아직 열지 마세요');
 server.state='unchecked';await show('result');
 await becomes('확인하는 중');expect(door()).not.toContain('걸어 주세요');   // 화면은 끝났지만 DB 확인 전
 server.state='saved';await becomes('이제 문을 열고');await says('이제 문을 열고');
 server.door='open';await new Promise(resolve=>setTimeout(resolve,1200));expect(door()).toContain('이제 문을 열고');

 await show('guide-bar');await becomes('문이 열려 있습니다');   // 문을 연 채 다음 옷을 시작했다
 server.state='failed';await show('result');await becomes('문이 열려');server.door='closed';await becomes('다시 등록해 주세요');
},15000);
test('a registration server that is off never says the door may be opened',async()=>{
 vi.stubGlobal('fetch',async()=>{throw new Error('off');});
 render(<Register control={{current:null}} onGuide={()=>{}}/>);
 fireEvent.load(screen.getByTitle('옷 등록'));
 await waitFor(()=>expect(screen.getByRole('status').textContent).toContain('꺼져 있습니다'));
});
test('demo: a garment goes in step by step, piles up, leaves, and is settled',async()=>{
 const clothes=[{id:'v',name:'빨간 조끼',color:'레드',category:'outer',storage_location:'1'},{id:'c',name:'코트',color:'회색',category:'outer',storage_location:null}],moves=[];let box=[];
 vi.stubGlobal('fetch',async(url,init)=>{
  const body=init?.body&&JSON.parse(init.body);let data={};
  if(url==='/api/clothes')data={clothes};
  if(url==='/hub/unregistered')data={clothes:box};
  if(url==='/hub/demo'&&!body)data={photos:['outer_레드']};
  if(url==='/hub/demo'&&body){moves.push(body);if(body.photo){data={garment:`D${moves.length}`};box=[{garment:data.garment,result:body.unsure?'확인필요':'미등록',slot:body.slot,since:'2026-12-10T22:05:00',crop:true,alike:body.alike,demo:true},...box];}else{data=body;box=box.filter(item=>item.garment!==body.garment);}}
  if(url==='/hub/known'){box=box.filter(item=>item.garment!==body.garment);data={ok:true};}
  return {ok:true,json:async()=>data};
 });
 const user=userEvent.setup();render(<App/>);await screen.findByText('0벌의 상의');
 await user.click(screen.getByRole('button',{name:'확인할 옷'}));
 const see=text=>screen.findByText(text,{},{timeout:5000});
 await user.click(await screen.findByRole('button',{name:'미등록 옷 넣기'}));
 await see(/판정: 미등록/);expect(screen.getByText('확인할 옷이 없습니다.')).toBeTruthy();
 await see(/2번 칸에 옷이 걸렸습니다/);await see(/쌓였습니다\(D1\)/);
 await user.click(await screen.findByRole('button',{name:'확인필요 옷 넣기'}));await see(/빨간 조끼와 비슷하지만/);await see(/쌓였습니다\(D2\)/);
 expect(moves.slice(0,2)).toEqual([{photo:'outer_레드',unsure:false,slot:2,alike:[]},{photo:'outer_레드',unsure:true,slot:3,alike:['v','c']}]);
 await user.click(screen.getAllByRole('button',{name:'옷장에서 꺼내기'})[1]);await see(/D1 은 목록에서 빠졌고/);
 await user.click(screen.getByRole('button',{name:'네, 등록된 옷'}));await user.click(screen.getByRole('button',{name:'1번 빨간 조끼'}));
 await see(/시연이라 DB 는 그대로입니다/);expect(screen.getByText('확인할 옷이 없습니다.')).toBeTruthy();
},20000);
