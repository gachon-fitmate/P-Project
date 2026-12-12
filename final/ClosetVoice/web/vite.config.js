import basicSsl from '@vitejs/plugin-basic-ssl';
import {defineConfig} from 'vite';
import {admit,gate,ours} from './gate.js';

const API='http://127.0.0.1:8501'; // ../api.py
const HUB='http://127.0.0.1:8502'; // ../hub.py: 등록 화면, LED, 미등록 옷
/** 새 옷장 하나 → 그 사용자 id. 바깥에는 이어 주지 않는 주소다 */
async function makeCloset(){
 const answer=await fetch(`${API}/closets`,{method:'POST'});
 if(!answer.ok)throw new Error(`API ${answer.status}`);
 return (await answer.json()).id;
}
// tablet 모드: 빌드한 화면을 https 로 바깥에 연다(브라우저는 https 에서만 마이크·카메라를 허용한다). key 가 있어야 열린다
export default defineConfig(({mode})=>{
 const open=mode==='tablet',key=process.env.VOICE_KEY;
 // /ws/led 는 쿠키가 없는 파이가 붙는 곳이라 hub.py 가 주소의 key 를 직접 확인한다
 const bypass=req=>!open||req.url.startsWith('/ws/led?')||admit(req,key)?undefined:false;
 return {plugins:open?[basicSsl({ttlDays:3650}),{name:'key',configurePreviewServer(server){server.middlewares.use(gate(key,makeCloset));}}]:[],
  preview:{port:5173,strictPort:true},
  server:{port:5173,strictPort:true,proxy:{
   '/api':{target:API,changeOrigin:true,
    configure(proxy){proxy.on('proxyReq',(proxyReq,req)=>{
     if(ours(req))proxyReq.setHeader('Origin',API);
    });}},
   '^/ws(/led|/closet)?(\\?|$)':{target:HUB,ws:true,bypass}, // /ws/closet: 옷장이 바뀌면 화면에 알림(hub.py)
   '/hub':{target:HUB},
   '^/register$':{target:HUB,rewrite:()=>'/'},
  }},test:{environment:'jsdom'}};
});
