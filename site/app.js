'use strict';
const $=s=>document.querySelector(s);
const all=s=>[...document.querySelectorAll(s)];
const zh=document.documentElement.lang==='zh-CN';
function move(){
  const x=Number($('#value').value);
  $('#num').textContent=String(x);
  for(const [key,ok]of [['before',x<=80],['after',x<=120]]){
    const node=$('#'+key);
    node.className=ok?'yes':'no';
    node.textContent=ok?(zh?'通过':'Pass'):(zh?'拒绝':'Fail');
  }
  $('#outcome').textContent=x<=80?(zh?'两条断言都接受这个值。':'Both checks accept this value.'):
    x>120?(zh?'两条断言都拒绝这个值。':'Both checks reject this value.'):
    (zh?'旧测试拒绝，新测试接受。请核实上限是否有意调整。':'Only the new test accepts it. Was this change intended?');
}
$('#value').addEventListener('input',move);move();
function searchRules(){
  const input=$('#query').value.toLowerCase().trim();
  const kind=$('#kind').value;
  let n=0;
  for(const r of all('#catalog details')){
    r.hidden=!(r.textContent.toLowerCase().includes(input)&&(!kind||r.dataset.severity===kind));
    if(!r.hidden)n++;
  }
  $('#found').textContent=zh?'匹配 '+n+' 条规则':n+' matching rules';
}
$('#query').addEventListener('input',searchRules);
$('#kind').addEventListener('input',searchRules);
searchRules();
function menu(show){$('aside').classList.toggle('show',show);$('#menu').setAttribute('aria-expanded',String(show))}
$('#menu').onclick=()=>menu(!$('aside').classList.contains('show'));
all('aside a').forEach(a=>a.addEventListener('click',()=>menu(false)));
document.addEventListener('keydown',event=>{
  if(event.key==='Escape')menu(false);
  if(event.key==='/'&&!['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName)&&!event.ctrlKey&&!event.metaKey){
    event.preventDefault();menu(false);location.hash='rules';$('#query').focus({preventScroll:true})
  }
});
function highlight(){
  const active=all('main section').filter(x=>x.getBoundingClientRect().top<156).at(-1)||$('main section');
  for(const link of all('aside nav a')){
    const match=link.hash==='#'+active.id;
    link.classList.toggle('current',match);
    if(match)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current')
  }
}
window.addEventListener('scroll',highlight,{passive:true});highlight();
for(const tab of all('[data-panel]')){
  tab.addEventListener('click',()=>{
    const key=tab.dataset.panel;
    all('[data-panel]').forEach(t=>t.setAttribute('aria-pressed',String(t===tab)));
    all('[data-content]').forEach(p=>p.hidden=p.dataset.content!==key);
  });
}
for(const btn of all('.copywrap button')){
  const label=btn.textContent;
  btn.addEventListener('click',async()=>{
    const code=btn.parentElement.querySelector('pre');
    const range=document.createRange();
    range.selectNodeContents(code);
    const selection=window.getSelection();
    let ok=false;
    try{await navigator.clipboard.writeText(code.textContent);ok=true}
    catch{
      selection.removeAllRanges();selection.addRange(range);
      try{ok=document.execCommand('copy')}catch{}
      if(ok)selection.removeAllRanges()
    }
    btn.textContent=ok?(zh?'已复制':'Copied'):(zh?'已选中，请手动复制':'Selected, copy manually');
    setTimeout(()=>btn.textContent=label,2000)
  })
}

const examples={
 exact:[['weather'],'All three accept the expected list.','仅有预期表时，三种检查都通过。'],
 extra:[['weather','archive'],'Only exact equality rejects a legitimate second table.','如果允许其他表存在，原断言会拒绝合法结果。'],
 twice:[['weather','weather'],'Membership misses the duplicate. Counting catches it while allowing other names.','成员检查会放过重复值。计数能发现它，同时允许其他表存在。'],
 absent:[[],'All three reject a missing table.','缺少目标表时，三种检查都失败。']
};
function replay(key){
 const [values,en,cn]=examples[key];
 $('#tables').textContent='tables = '+JSON.stringify(values).replaceAll(',',', ');
 const count=values.filter(s=>s==='weather').length;
 for(const [selector,ok]of [['#exact',count===1&&values.length===1],['#contains',count>0],['#once',count===1]]){
   $(selector).textContent=zh?(ok?'通过':'拒绝'):(ok?'Pass':'Fail');
   $(selector).className=ok?'yes':'no';
 }
 $('#insight').textContent=zh?cn:en;
 all('[data-value]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.value===key)));
}
for (const button of all('[data-value]'))button.onclick=()=>replay(button.dataset.value);
replay('twice');
