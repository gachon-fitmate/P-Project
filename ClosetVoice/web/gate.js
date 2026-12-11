import {createHash,createHmac,timingSafeEqual} from 'node:crypto';

const digest=text=>createHash('sha256').update(text).digest(),same=(a,b)=>timingSafeEqual(digest(a),digest(b));
const sign=(key,text)=>createHmac('sha256',key).update(text).digest('hex');
const main=key=>digest(digest(`fitmate-voice:${key}`)).toString('hex');
/** 태블릿 앱(android/)에 들어가는 열쇠. 새 옷장을 만들 수만 있고 원래 옷장은 열지 못한다 */
export const joinKey=key=>sign(key,'join');
const cookie=(req,name)=>new RegExp(`(?:^|;\\s*)${name}=([^;]*)`).exec(req.headers.cookie||'')?.[1]||'';
/** 누구의 옷장인가. null: 못 들어온다, '': .env 의 원래 옷장, 그 밖: 앱이 만든 옷장의 사용자 id */
function owner(req,key){
 if(!key)return null;
 if(same(cookie(req,'voice'),main(key)))return '';
 const [id,proof='']=cookie(req,'closet').split('.');
 return id&&same(proof,sign(key,`closet:${id}`))?id:null;
}
/** 들어올 수 있으면 true. 뒤의 서버들은 여기서 적은 x-closet 만 믿으므로, 밖에서 보낸 것은 반드시 지운다.
 *  실시간 연결(웹소켓)은 gate 를 거치지 않으므로 vite.config.js 가 따로 부른다 */
export function admit(req,key){
 const id=owner(req,key);delete req.headers['x-closet'];
 if(id)req.headers['x-closet']=id;
 return id!==null;
}
/** 이 사이트의 화면이 보낸 요청인지. 브라우저는 https 에서 HTTP/2 로 붙어 주소가 host 가 아니라 :authority 에 온다 */
export function ours(req){
 const host=req.headers[':authority']||req.headers.host;
 return Boolean(host)&&[`http://${host}`,`https://${host}`].includes(req.headers.origin);
}
/** 주소의 ?key= 가 맞으면 원래 옷장의 쿠키를, ?join= 이 맞으면 새 옷장(makeCloset)을 만들어 그 쿠키를 심고 주소에서 지운다.
 *  쿠키가 없으면 화면도 /api 도 열리지 않는다. */
export function gate(key,makeCloset){
 if(!key)throw new Error('VOICE_KEY 를 정해 주세요. 같은 네트워크(포트를 열었다면 인터넷)에서 열리는 화면이라 key 없이는 띄우지 않습니다.');
 const set=(name,value,age)=>`${name}=${value}; Path=/; Max-Age=${age}; HttpOnly; Secure; SameSite=Lax`;
 return async(req,res,next)=>{
  const ask=new URL(req.url,'http://x').searchParams,say=(status,text)=>{res.writeHead(status,{'Content-Type':'text/plain; charset=utf-8'});res.end(text);};
  const enter=cookies=>{res.writeHead(302,{Location:'/','Set-Cookie':cookies,'Referrer-Policy':'no-referrer'});res.end();};
  if(ask.has('key')&&same(ask.get('key'),key))return enter([set('voice',main(key),2592000),set('closet','',0)]);
  const open=admit(req,key);
  if(ask.has('join')&&same(ask.get('join'),joinKey(key))){
   let id=req.headers['x-closet'];
   if(open&&!id)return enter([]);
   try{id??=await makeCloset();}catch(error){console.error('옷장 만들기 실패:',error.message);return say(503,'새 옷장을 만들지 못했습니다.');}
   return enter([set('closet',`${id}.${sign(key,`closet:${id}`)}`,34560000)]); // 400일(브라우저가 받는 최대). 앱을 열 때마다 다시 늘어난다
  }
  return open?next():say(403,'주소 뒤에 ?key= 를 붙여 열어 주세요.');
 };
}
