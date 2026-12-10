// @vitest-environment node
import {expect,test,vi} from 'vitest';
import {gate,opened,ours} from '../gate';

function visit(url,cookie){
 const res={writeHead:vi.fn(),end:vi.fn()},next=vi.fn();
 gate('secret')({url,headers:{cookie}},res,next);
 return {status:next.mock.calls.length?200:res.writeHead.mock.calls[0][0],headers:res.writeHead.mock.calls[0]?.[1]};
}
test('nothing opens without the key, and the key leaves the address',()=>{
 for(const url of ['/','/api/clothes','/assets/a.js','/?key=','/?key=wrong'])expect(visit(url).status,url).toBe(403);
 expect(visit('/','voice=wrong').status).toBe(403);
 const open=visit('/?key=secret');
 expect([open.status,open.headers.Location]).toEqual([302,'/']);
 expect(open.headers['Set-Cookie']).not.toContain('secret');
 expect(visit('/api/clothes',open.headers['Set-Cookie'].split(';')[0]).status).toBe(200);
 expect(opened({headers:{cookie:open.headers['Set-Cookie'].split(';')[0]}},'secret')).toBe(true);
 for(const cookie of [undefined,'voice=','voice=wrong'])expect(opened({headers:{cookie}},'secret')).toBe(false);
 expect(opened({headers:{}},undefined)).toBe(false);
 expect(()=>gate('')).toThrow('VOICE_KEY');
});
test('a request from our own page is recognized over HTTP/1.1 and HTTP/2',()=>{
 const origin='https://192.0.2.10:8000',host='192.0.2.10:8000';
 expect(ours({headers:{origin,host}})).toBe(true);
 expect(ours({headers:{origin,':authority':host}})).toBe(true);
 expect(ours({headers:{origin:'https://evil.example',':authority':host}})).toBe(false);
 expect(ours({headers:{origin:'https://undefined'}})).toBe(false);
});
