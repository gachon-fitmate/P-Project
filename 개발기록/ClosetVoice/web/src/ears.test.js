import {expect,test} from 'vitest';
import {cutter,wav} from './ears';

const noise=(count,level)=>Array.from({length:count},()=>Float32Array.from({length:512},(_,at)=>level*Math.SQRT2*Math.sin(at/3)));
function cut(...parts){const cuts=[];let starts=0;const one=cutter({onStart(){starts++;},onEnd:frames=>cuts.push(frames&&frames.length)});parts.flat().forEach(frame=>one.feed(frame));return {cuts,starts};}

test('only speech is cut out, with a little before it',()=>{
 expect(cut(noise(200,.002))).toEqual({cuts:[],starts:0});                                         // 조용함
 expect(cut(noise(60,.002),noise(40,.05),noise(10,.002),noise(30,.05),noise(60,.002)).cuts).toEqual([13+40+10+30+25]); // 말 중간에 잠깐 쉬어도 한 문장
 expect(cut(noise(60,.002),noise(20,.05),noise(40,.002),noise(20,.05),noise(40,.002)).cuts.length).toBe(2);
 expect(cut(noise(60,.002),noise(4,.2),noise(40,.002)).cuts).toEqual([null]);                        // 문 닫는 소리
 expect(cut(noise(300,.02),noise(30,.1),noise(40,.02)).cuts.length).toBe(1);                         // 시끄러운 방에 익숙해진다
 expect(cut(noise(60,.002),noise(900,.03),noise(300,.03)).cuts.length).toBeLessThanOrEqual(2);       // 켜진 선풍기를 계속 보내지 않는다
});
test('wav header and samples',async()=>{
 const blob=wav([new Float32Array(512).fill(.5)]);expect(blob.size).toBe(44+1024);
});
