// "헤이 핏메이트"를 이 기기 안에서 알아듣는다. 소리는 밖으로 나가지 않고, 다른 말에는 아무 일도 하지 않는다.
// 앞의 두 모델은 openWakeWord 의 것(소리 → 특징), hey_fitmate 는 우리가 학습한 작은 판별기. 출처와 성능은 ../../README.md
const CHUNK=1280,BEFORE=480,MELS=76*32,WORDS=16*96; // 80 ms 마다 최근 2초를 본다
export const LIMIT=.7,ROW=2; // 이 점수를 연달아 ROW 번 넘으면 부른 것이다

/** run(이름, 값, 모양) → 값. 소리 조각을 넣으면 부른 순간 onCall(점수) */
export function listener(run,onCall){
 let sound=new Float32Array(0),tail=new Float32Array(BEFORE),mel=new Float32Array(MELS).fill(1),words=new Float32Array(WORDS),heard=0,row=0,work=Promise.resolve(),waiting=0;
 const push=(old,more)=>{const next=new Float32Array(old.length);next.set(old.subarray(more.length));next.set(more,old.length-more.length);return next;};
 async function look(chunk){
  const input=new Float32Array(BEFORE+CHUNK);input.set(tail);input.set(chunk,BEFORE);tail=input.slice(CHUNK);
  mel=push(mel,(await run('melspectrogram',input.map(value=>value*32767),[1,input.length])).map(value=>value/10+2));
  words=push(words,await run('embedding_model',mel,[1,76,32,1]));
  if(++heard<26)return; // 앞이 다 찰 때까지(약 2초)는 믿지 않는다
  const [score]=await run('hey_fitmate',words,[1,16,96]);
  row=score>LIMIT?row+1:0;
  if(row===ROW){heard=10;onCall(score);} // 한 번 부른 것에 두 번 대답하지 않게 1초 남짓 쉰다
 }
 return {feed(frame){
  const joined=new Float32Array(sound.length+frame.length);joined.set(sound);joined.set(frame,sound.length);sound=joined;
  while(sound.length>=CHUNK){
   const chunk=sound.slice(0,CHUNK);sound=sound.slice(CHUNK);
   if(waiting>25)continue; // 기기가 느려 2초 넘게 밀리면 버린다
   waiting++;work=work.then(()=>look(chunk)).catch(error=>console.warn(error)).finally(()=>{waiting--;});
  }
  return work;
 }};
}
export async function openWake(onCall){
 const [ort,{default:wasm}]=await Promise.all([import('onnxruntime-web/wasm'),import('onnxruntime-web/ort-wasm-simd-threaded.wasm?url')]);
 ort.env.wasm.numThreads=1;ort.env.wasm.wasmPaths={wasm};
 const models=Object.fromEntries(await Promise.all(['melspectrogram','embedding_model','hey_fitmate'].map(async name=>[name,await ort.InferenceSession.create(`/wake/${name}.onnx`)])));
 return listener(async(name,data,shape)=>{const model=models[name],out=await model.run({[model.inputNames[0]]:new ort.Tensor('float32',data,shape)});return out[model.outputNames[0]].data;},onCall);
}
