<section id="trio300" dir="rtl" hidden>
<style>
#trio300{background:#102e36;color:#edf9fa;border-radius:18px;padding:20px;margin:12px auto 22px;line-height:1.9;font-family:inherit}
#trio300 strong{font-size:18px;color:#fff}#trio300 small{color:#c3dfdf;display:block}
#trio300 .trioGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:10px;margin:14px 0}
#trio300 label{cursor:pointer;border:1px solid #557078;background:#193b43;padding:13px;border-radius:12px;display:block;color:white}
#trio300 input{width:auto;accent-color:#5ce5bd;vertical-align:middle}
#trio300 label:has(input:checked){border-color:#5ce5bd;background:#15534f}
#trio300 label:has(input:disabled){opacity:.5}
#trio300 button{background:#80edd1;color:#12383b;border:0;border-radius:9px;padding:9px 16px;font:inherit;cursor:pointer}
#trio300 output{margin:8px;color:#fff}
</style>
<strong>مکالمهٔ داخلی ۳۰۰</strong>
<small>فقط برای اجرای Trio300 • هر تغییر از تماس بعدی اعمال می‌شود. ذخیره کردن، تلفن را روشن نمی‌کند.</small>
<div class="trioGrid">
<label><input name="triomode" type="radio" value="gpt"> GPT-Live<small>صدا و پردازش فروش با OpenAI</small></label>
<label><input name="triomode" type="radio" value="groq"> Groq Full-Duplex<small>تشخیص گفتار و فروش با Groq، صدای فارسی فعلی</small></label>
<label><input name="triomode" type="radio" value="hybrid"> Hybrid<small>صدای GPT-Live، پردازش فروش با Groq</small></label>
</div>
<button type="button">ذخیره برای تماس بعدی</button><output aria-live="polite"></output>
<small>گزینهٔ کم‌رنگ یعنی کلید لازم ثبت نشده است. تعرفهٔ صوتی OpenAI در حالت ترکیبی هم اعمال می‌شود.</small>
<script>
(()=>{
 const root=document.getElementById('trio300'),btn=root.querySelector('button'),out=root.querySelector('output')
 const inputs=[...root.querySelectorAll('input')],path='/api/v1/phone-engines/trio300'
 const names={gpt:'GPT-Live',groq:'Groq',hybrid:'Hybrid'}
 let rev=0
 async function sync(save){
  btn.disabled=true
  try{
   const token=document.cookie.match(/(?:^|; *)forushyar_csrf=([^;]+)/)?.[1]||''
   const mode=inputs.find(x=>x.checked)?.value
   const response=await fetch(path,save?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify({mode,rev})}:{cache:'no-store'})
   if(!save&&[401,403].includes(response.status))return
   root.hidden=false
   const data=await response.json()
   if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'خطای دسترسی')
   rev=data.rev
   inputs.forEach(i=>{i.disabled=!data.available[i.value];i.checked=i.value===data.mode})
   out.textContent=rev?'حالت ذخیره‌شده • '+names[data.mode]:'برای شروع یک حالت را ذخیره کنید'
  }catch(e){root.hidden=false;out.textContent=e.message}
  finally{btn.disabled=false}
 }
 btn.onclick=()=>sync(true)
 sync(false)
})()
</script>
</section>
