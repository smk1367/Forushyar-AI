const assert=require('assert'),fs=require('fs')
const elements={}
class Elem{
 constructor(){this.children=[];this.dataset={};this.classList={toggle(){}};this.checked=false}
 append(...x){this.children.push(...x)}
 replaceChildren(){this.children=[]}
 querySelectorAll(){return this.children}
 get firstElementChild(){return this.children[0]}
 click(){return this.onclick()}
 setAttribute(k,v){this[k]=v}
}
global.document={cookie:'forushyar_csrf=good',createElement:()=>new Elem(),getElementById:id=>elements[id]??=new Elem()}
const q=x=>document.getElementById('ep'+x)
for(const p of ['000','100','110','111']){let b=new Elem;b.dataset.p=p;q('Modes').append(b)}
for(const t of ['stt','chat','tts']){let b=new Elem;b.dataset.t=t;q('Tests').append(b)}
let data={rev:0,profile:{stt:'groq',chat:'groq',tts:'edge',voice:'coral',speed:1,fallback:false},history:[],openai:true,groq:true,adapter:true}
global.confirm=()=>true
global.fetch=async (url,opt)=>{
 if(opt.method)assert.equal(opt.headers['X-CSRF-Token'],'good')
 if(url.includes('/test/'))return {ok:true,json:async()=>({ms:10,text:'test'})}
 if(opt.body)data={...data,rev:data.rev+1,profile:JSON.parse(opt.body).profile}
 return {ok:true,json:async()=>data}
}
const js=fs.readFileSync('LotusPanel/panel.html','utf8').split('<script>')[1].split('</script>')[0]
eval(js)
setImmediate(async()=>{
 assert(q('Save').disabled)
 q('Modes').children[3].click()
 assert.equal(q('tts').value,'openai');assert(q('Save').disabled)
 q('Accept').checked=true;q('Accept').onchange();assert(!q('Save').disabled)
 await q('Save').click();assert.equal(data.rev,1);assert.equal(data.profile.stt,'openai')
 q('Tests').children[1].click();q('Text').value='فارسی';q('File').files=[]
 await q('Compare').click();assert.equal(q('Results').children.length,2)
 q('Modes').children[0].click();await q('Save').click()
 assert.equal(data.profile.tts,'edge');assert.equal(data.profile.chat,'groq')
 console.log('UI logic PASS')
})
