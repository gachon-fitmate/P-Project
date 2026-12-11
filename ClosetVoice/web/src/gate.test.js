// @vitest-environment node
import {expect,test,vi} from 'vitest';
import {ALL,EACH,admit,gate,joinKey,ours} from '../gate';

const uuid='11111111-1111-1111-1111-111111111111';
async function visit(url,cookie,makeCloset=async()=>uuid,more={}){
 const res={writeHead:vi.fn(),end:vi.fn()},next=vi.fn(),req={url,headers:{cookie,...more}};
 await gate('secret',makeCloset)(req,res,next);
 const [status,headers]=next.mock.calls.length?[200]:res.writeHead.mock.calls[0];
 return {status,headers,closet:req.headers['x-closet'],cookie:headers?.['Set-Cookie']?.[0]?.split(';')[0]};
}
test('nothing opens without the key, and the key leaves the address',async()=>{
 for(const url of ['/','/api/clothes','/assets/a.js','/?key=','/?key=wrong','/?join=','/?join=secret',`/?key=${joinKey('secret')}`])expect((await visit(url)).status,url).toBe(403);
 expect((await visit('/','voice=wrong')).status).toBe(403);
 const open=await visit('/?key=secret');
 expect([open.status,open.headers.Location]).toEqual([302,'/']);
 expect(open.headers['Set-Cookie'].join()).not.toContain('secret');
 expect(await visit('/api/clothes',open.cookie)).toMatchObject({status:200,closet:undefined});
 for(const cookie of [undefined,'voice=','voice=wrong','closet=','closet='+uuid,`closet=${uuid}.`,`closet=${uuid}.wrong`,`closet=.${joinKey('secret')}`])expect(admit({headers:{cookie}},'secret'),cookie).toBe(false);
 expect(admit({headers:{}},undefined)).toBe(false);
 expect(()=>gate('')).toThrow('VOICE_KEY');
});
test('the app gets its own closet once, and cannot name another one',async()=>{
 const make=vi.fn(async()=>uuid),join='/?join='+joinKey('secret'),first=await visit(join,undefined,make);
 expect([first.status,first.headers.Location]).toEqual([302,'/']);
 expect(await visit('/api/clothes',first.cookie)).toMatchObject({status:200,closet:uuid});
 expect((await visit(join,first.cookie,make)).cookie).toBe(first.cookie);expect(make).toHaveBeenCalledTimes(1); // 다시 열면 같은 옷장
 const other='22222222-2222-2222-2222-222222222222';
 expect((await visit('/api/clothes',first.cookie.replace(uuid,other))).status).toBe(403);
 expect((await visit('/api/clothes',first.cookie,make,{'x-closet':other})).closet).toBe(uuid);
 const main=(await visit('/?key=secret')).cookie;
 expect((await visit('/api/clothes',main,make,{'x-closet':other})).closet).toBeUndefined();
 await visit(join,main,make);expect(make).toHaveBeenCalledTimes(1); // 원래 옷장을 쓰던 기기는 그대로
 vi.spyOn(console,'error').mockImplementation(()=>{});
 expect(await visit(join,undefined,async()=>{throw new Error('끊김');})).toMatchObject({status:503,cookie:undefined});
});
test('a device with its own closet can link the real one and come back',async()=>{
 const own=(await visit('/?join='+joinKey('secret'))).cookie,linked=await visit('/?key=secret',own);
 expect(linked.headers['Set-Cookie']).toHaveLength(1); // 자기 옷장의 쿠키는 그대로 남는다
 const both=`${own}; ${linked.cookie}`;
 expect((await visit('/hub/led',both)).closet).toBeUndefined();           // 이제 실제 옷장
 expect((await visit('/?join='+joinKey('secret'),both)).headers['Set-Cookie']).toEqual([]); // 앱을 다시 열어도 그대로
 expect((await visit('/?leave',both)).cookie).toBe('voice=');
 expect((await visit('/hub/led',own)).closet).toBe(uuid);
 expect((await visit('/?leave',linked.cookie)).status).toBe(200);         // 돌아갈 옷장이 없으면 아무 일도 없다
 expect((await visit('/?key=wrong',own)).closet).toBe(uuid);
});
test('closets made by the app have a daily limit on paid requests; the main closet does not',async()=>{
 const other='22222222-2222-2222-2222-222222222222',pass=gate('secret',async()=>uuid);
 const ask=async(url,cookie)=>{const res={writeHead:vi.fn(),end:vi.fn()},next=vi.fn();await pass({url,headers:{cookie}},res,next);return next.mock.calls.length?200:res.writeHead.mock.calls[0][0];};
 const join='/?join='+joinKey('secret'),one=(await visit(join)).cookie,two=(await visit(join,undefined,async()=>other)).cookie,main=(await visit('/?key=secret')).cookie;
 for(let i=0;i<EACH;i++)expect(await ask('/api/assistant',one)).toBe(200);
 for(const url of ['/api/assistant','/api/picks?x','/hub/live','/hub/%6cive','/api/assistant#x','/hub/%','/hub/transcribe'])expect(await ask(url,one),url).toBe(429);
 expect(await ask('/api/clothes',one)).toBe(200);expect(await ask('/hub/live',two)).toBe(200);
 for(let i=0;i<=ALL;i++)await ask('/api/assistant',main);
 expect(await ask('/api/assistant',main)).toBe(200);
});
test('a request from our own page is recognized over HTTP/1.1 and HTTP/2',()=>{
 const origin='https://192.0.2.10:8000',host='192.0.2.10:8000';
 expect(ours({headers:{origin,host}})).toBe(true);
 expect(ours({headers:{origin,':authority':host}})).toBe(true);
 expect(ours({headers:{origin:'https://evil.example',':authority':host}})).toBe(false);
 expect(ours({headers:{origin:'https://undefined'}})).toBe(false);
});
