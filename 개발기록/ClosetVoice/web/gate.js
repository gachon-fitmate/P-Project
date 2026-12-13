import {createHash,timingSafeEqual} from 'node:crypto';

const digest=text=>createHash('sha256').update(text).digest();
/** 실시간 연결(웹소켓)은 gate 를 거치지 않으므로 따로 확인한다. gate 가 심은 쿠키가 있으면 true */
export function opened(req,key){
 const sent=/(?:^|;\s*)voice=([^;]*)/.exec(req.headers.cookie||'')?.[1]||'';
 return Boolean(key)&&timingSafeEqual(digest(sent),digest(digest(`fitmate-voice:${key}`).toString('hex')));
}
/** 이 사이트의 화면이 보낸 요청인지. 브라우저는 https 에서 HTTP/2 로 붙어 주소가 host 가 아니라 :authority 에 온다 */
export function ours(req){
 const host=req.headers[':authority']||req.headers.host;
 return Boolean(host)&&[`http://${host}`,`https://${host}`].includes(req.headers.origin);
}
/** 주소의 ?key= 가 맞으면 쿠키를 심고 key 를 주소에서 지운다. 쿠키가 없으면 화면도 /api 도 열리지 않는다. */
export function gate(key){
 if(!key)throw new Error('VOICE_KEY 를 정해 주세요. 같은 네트워크(포트를 열었다면 인터넷)에서 열리는 화면이라 key 없이는 띄우지 않습니다.');
 const token=digest(`fitmate-voice:${key}`),cookie=token.toString('hex');
 return (req,res,next)=>{
  const url=new URL(req.url,'http://x'),given=url.searchParams.get('key');
  if(given!==null&&timingSafeEqual(digest(`fitmate-voice:${given}`),token)){
   res.writeHead(302,{Location:'/','Set-Cookie':`voice=${cookie}; Path=/; Max-Age=2592000; HttpOnly; Secure; SameSite=Lax`,'Referrer-Policy':'no-referrer'});res.end();return;
  }
  if(opened(req,key))return next();
  res.writeHead(403,{'Content-Type':'text/plain; charset=utf-8'});res.end('주소 뒤에 ?key= 를 붙여 열어 주세요.');
 };
}
