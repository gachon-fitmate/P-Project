// @vitest-environment node
import {existsSync,readFileSync} from 'node:fs';
import * as ort from 'onnxruntime-web/wasm';
import {expect,test} from 'vitest';
import {listener} from './wakeword';

ort.env.wasm.numThreads=1;ort.env.wasm.wasmBinary=readFileSync(new URL('../node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded.wasm',import.meta.url));
const models={};
const run=async(name,data,shape)=>{
 const model=models[name]??=await ort.InferenceSession.create(new Uint8Array(readFileSync(new URL(`../public/wake/${name}.onnx`,import.meta.url))));
 const out=await model.run({[model.inputNames[0]]:new ort.Tensor('float32',data,shape)});return out[model.outputNames[0]].data;
};
/** 16비트 모노 16kHz wav 를 마이크처럼 512개씩 넣고 부른 것으로 친 횟수를 센다 */
async function calls(...names){
 let count=0;const ears=listener(run,()=>count++),still=seconds=>new Float32Array(16000*seconds);
 for(const part of [still(2.2),...names.flatMap(name=>{const file=readFileSync(new URL(`./testdata/${name}.wav`,import.meta.url)),pcm=new Int16Array(file.buffer.slice(file.byteOffset+44,file.byteOffset+file.length));return [Float32Array.from(pcm,value=>value/32768),still(1.5)];})])
  for(let at=0;at+512<=part.length;at+=512)await ears.feed(part.slice(at,at+512));
 return count;
}
// 시험 소리(testdata/*.wav, 16비트 모노 16kHz)는 저장소에 올리지 않는다. 없으면 건너뛴다
test.skipIf(!existsSync(new URL('./testdata/call1.wav',import.meta.url)))('wakes once for each call and never for other talk',async()=>{
 expect(await calls('call1')).toBe(1);
 expect(await calls('call2','call1')).toBe(2);
 expect(await calls('ask')).toBe(1); // "헤이 핏메이트, 내일 추워?"
 expect(await calls('talk1','talk2')).toBe(0);
},30000);
