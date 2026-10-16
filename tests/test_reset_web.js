// Presentation-state tests only. No server, browser credentials or real network.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('auth_web/reset.js','utf8');
function page(language, hash='#'+'a'.repeat(43), response=200){
 const nodes={}; const requests=[];
 const node=key=>nodes[key]??=( {hidden:false,textContent:'',value:'',dataset:{},handlers:{},
   addEventListener(e,f){this.handlers[e]=f;},setAttribute(){},removeAttribute(){},focus(){},
   reset(){},querySelectorAll(){return [];} });
 const context={navigator:{languages:[language]},location:{hash,pathname:'/auth/email/reset'},
  history:{replaceState(a,b,path){assert.equal(path,'/auth/email/reset');}},
  document:{documentElement:{},querySelector:node,querySelectorAll(){return [];}},
  FormData:class{get(key){return key==='password'?'new-password':key==='confirmation'?context.confirmation:'';}},
  TextEncoder,console:{log(){throw Error('No logging');}},
  fetch:async(path,options)=>{requests.push({path,options});if(response==='network')throw Error('private');return {ok:response===200,status:response};},
  confirmation:'new-password'};
 vm.createContext(context);vm.runInContext(source,context);
 return {nodes,context,requests,submit:()=>node('form').handlers.submit({preventDefault(){}})};
}
for(const lang of ['ru','en','es']){
 test(`${lang}: success clears capability and has no navigation`,async()=>{
  const p=page(lang);await p.submit();assert.equal(p.requests.length,1);
  assert.equal(p.requests[0].path,'/auth/email/reset');
  assert.deepEqual(JSON.parse(p.requests[0].options.body),{token:'a'.repeat(43),password:'new-password',name:''});
  assert.equal(p.nodes['form'].hidden,true);assert.equal(p.nodes['#result'].hidden,false);
  assert.equal(p.nodes['#result-icon'].textContent,'✓');
  assert.equal(vm.runInContext('token',p.context),'');
  assert.equal(p.context.document.documentElement.lang,lang);
  await p.submit();assert.equal(p.requests.length,1);
  if(lang==='ru')assert.equal(p.nodes['#result-text'].textContent,'Пароль успешно изменён. Вернитесь в приложение qinndy и войдите с новым паролем');
 });
 test(`${lang}: missing and used links`,async()=>{
  const missing=page(lang,'');assert.equal(missing.nodes.form.hidden,true);assert.equal(missing.requests.length,0);
  const used=page(lang,undefined,400);await used.submit();assert.equal(used.nodes.form.hidden,true);assert.equal(used.nodes['#result-icon'].textContent,'!');
 });
 test(`${lang}: validation and retryable errors`,async()=>{
  const p=page(lang);p.context.confirmation='different';await p.submit();assert.equal(p.requests.length,0);assert.equal(p.nodes['#status'].hidden,false);
  for(const status of [500,'network']){const e=page(lang,undefined,status);await e.submit();assert.equal(e.nodes['#status'].hidden,false);assert.equal(e.nodes['#submit'].disabled,false);assert.ok(!e.nodes['#status'].textContent.includes('private'));}
 });
}
