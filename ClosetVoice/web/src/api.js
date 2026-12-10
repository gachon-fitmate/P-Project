export async function readOutfitResponse(response,onProgress){
 if(!response.headers?.get('Content-Type')?.includes('application/x-ndjson'))return response.json();
 const reader=response.body.getReader(),decoder=new TextDecoder();
 let buffer='',result,finished=false;
 function consume(line){
  if(!line.trim())return;
  const event=JSON.parse(line);
  if(event.type==='progress')onProgress(event);
  else if(event.type==='result'||event.type==='error'){result=event.data;finished=true;}
 }
 try{
  while(!finished){
   const {value,done}=await reader.read();
   buffer+=decoder.decode(value,{stream:!done});
   let newline;
   while((newline=buffer.indexOf('\n'))>=0){consume(buffer.slice(0,newline));buffer=buffer.slice(newline+1);}
   if(done){consume(buffer);break;}
  }
  if(!finished)throw new Error('연결이 끊어졌습니다. 다시 추천을 요청해 주세요.');
  return result;
 }finally{try{await reader.cancel();}finally{reader.releaseLock();}}
}
