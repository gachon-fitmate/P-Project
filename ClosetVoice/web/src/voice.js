// "헤이 핏메이트" 호출어와 명령 해석. 화면·마이크와 무관한 순수 함수만 둔다.
// 음성인식은 처음 듣는 이름을 매번 다르게 적으므로 비슷한 표기를 함께 받는다. 화면의 '들은 말'을 보고 늘려 간다.
const HEY='(?:헤이|해이|헤에|헤이이|에이|데이|저희|hey)',FIT='(?:핏|피트|피드|픽|핀|필|빗|빛|힛|팀|휘트|히트|fit|pit)',MATE='(?:메이트|메이드|메잇|매이트|매트|mate)';
const WAKE=new RegExp(`(?:${HEY}[\\s,.!~]*${FIT}[\\s-]*${MATE}|^핏메이트)(?:야|아)?`,'i'); // 받아쓰기가 '헤이'를 빠뜨리기도 한다

/** 호출어가 없으면 null, 있으면 그 뒤에 이어 말한 명령(없으면 ''). */
export function wake(text){
 const found=WAKE.exec(text);
 return found&&text.slice(found.index+found[0].length).replace(/^[\s,.!?~]+/,'').trim();
}

/** 기기가 이미 부르는 말을 들은 문장에서 그 뒤의 명령만. 받아쓰기가 부르는 말을 어떻게 적었든 '메이트' 비슷한 데까지 뗀다 */
export const afterWake=text=>wake(text)??text.replace(/^.{0,12}?(?:메이[트드터크]|메[잇트]|mates?)(?:야|아)?[\s,.!?~]*/i,'').trim();

const VIEWS=[['top',/상의|윗옷|웃옷/],['bottom',/하의|바지|치마/],['outer',/외투|아우터|겉옷/]];
const SHOW='(?:좀)?(?:보여줘|보여주세요|보여줄래|보여|보기|볼래|열어줘|열어|으로가줘|로가줘|넘겨줘|넘겨|으로|로)?(?:요)?';
const CATEGORY=VIEWS.map(([,word])=>word.source).join('|');
// "1번", "두 번째 걸로 할게", "상의 1번 하의 2번". 문장 전체가 고르는 말일 때만 받는다("이번 주말에…"는 아님)
const PICK=new RegExp(`(${CATEGORY})?(?:는|은|도)?(1|일|첫|한|2|이|두|3|삼|세)(?:번째|번|째)(?:옷|것|거|꺼|걸|껄)?(?:으로|로)?(?:할게|할께|할래|고를게|고를래|선택할게|선택|골라줘|바꿔줘|입을게|입을래|해줘|줘|주세요)?(?:요)?(?:하고|이랑|랑|그리고)?`,'g');
const pickNumber=word=>'1일첫한'.includes(word)?1:'2이두'.includes(word)?2:3;
const categoryOf=text=>VIEWS.find(([,word])=>word.test(text))?.[0];
const exact=words=>new RegExp(`^(?:${words})${SHOW}$`);
const NEXT=exact('다음|다음페이지|다음장|다음거|다음옷'),PREV=exact('이전|이전페이지|이전장|이전거|이전옷|앞페이지|뒤로');
const STOP=/^(?:그만|취소|취소해줘|됐어|됐어요|괜찮아|괜찮아요|아니야|종료|그만해|그만할래)$/;

// 보관함의 '이미 등록된 옷인가요?'에 대한 대답. '아니야'는 그만(STOP)이다
const YES=/^(?:응|어|네|예|맞아|그래)(?:맞아|맞아요|요)?$/,NO=/^(?:아니|아니요|아니오|없어|여기없어|여기에없어|새옷|새옷이야|새옷이에요|새로산옷이야)(?:요)?$/;
const KNOWN=/이미등록|원래있던|등록(?:이|은)?된(?:옷|거|건)?(?:이야|이에요|이예요|예요|야|맞아|맞아요)$|등록(?:돼|되어)있(?:어|어요)$/;

/** GPT 에 묻지 않고 바로 할 명령: 짧고 뜻이 하나뿐인 말 */
export const quick=(order,view)=>['next','prev','start','pick'].includes(order.type)||view==='inbox'&&['known','new'].includes(order.type);

/** 말한 문장 → {type:'stop'|'next'|'prev'|'pick'|'where'|'inbox'|'known'|'new'|'closet'|'register'|'start'|'view'|'recommend'|'unknown'} */
export function command(text){
 const short=text.replace(/[\s.,!?~]/g,'');
 if(STOP.test(short))return {type:'stop'};
 if(NEXT.test(short))return {type:'next'};
 if(PREV.test(short))return {type:'prev'};
 if(short&&!short.replace(PICK,''))return {type:'pick',picks:[...short.matchAll(PICK)].map(([,category,word])=>({category:category&&categoryOf(category),number:pickNumber(word)}))};
 const word=/(\d+|일|첫|이|두|삼|세)(?:번째|번)/.exec(short)?.[1],number=word&&{number:Number(word)||pickNumber(word)};
 const not=/등록(?:이|은|도)?안|안등록|(?<!이)미등록/.test(short); // "이미등록된"에도 "미등록"이 들어 있다
 if(not&&!number||/(?:등록|확인)할(?:옷|거|것)|확인필요|확인이필요|보관함|메일함/.test(short))return {type:'inbox'};
 if(YES.test(short)||!not&&KNOWN.test(short))return {type:'known',...number};
 if(NO.test(short))return {type:'new'};
 if(/등록/.test(short))return {type:'register',...number};
 if(/^(?:촬영)?(?:시작|찍어)(?:할게|할래|해줘|해|줘)?(?:요)?$/.test(short))return {type:'start'};
 if(/어디|위치|몇번칸/.test(short))return {type:'where'};
 if(/추천|코디|입을|입지|입고|입으면|입어야|어울리|옷차림|스타일/.test(short))return {type:'recommend',query:text.trim()};
 if(/옷장|칸|현황/.test(short))return {type:'closet'};
 const view=categoryOf(short);
 return view?{type:'view',view}:{type:'unknown'};
}
