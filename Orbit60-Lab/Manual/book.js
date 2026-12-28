"use strict";
const $=id=>document.getElementById(id),q=$('query'),d=$('finder'),r=$('results'),nav=$('toc');
const here=nav.querySelector('[aria-current]');nav.scrollTop=Math.max(0,here.offsetTop-nav.clientHeight/2);
const showMenu=show=>{nav.classList.toggle('open',show);$('shade').hidden=!show;$('nav').setAttribute('aria-expanded',show);if(show)nav.scrollTop=Math.max(0,here.offsetTop-nav.clientHeight/2)};
$('nav').onclick=()=>showMenu(!nav.classList.contains('open'));$('shade').onclick=()=>showMenu(false);
const parts=[...document.querySelectorAll('article h2')],links=[...document.querySelectorAll('aside a:not(.sha)')];
function progress(){
 const n=document.documentElement.scrollHeight-innerHeight;let hit=0;
 $('progress').style.width=(n>0?Math.min(100,scrollY*100/n):100)+'%';
 parts.forEach((p,i)=>{if(p.getBoundingClientRect().y<160)hit=i});
 links.forEach((a,i)=>a.classList.toggle('on',i===hit))
}
addEventListener('scroll',progress,{passive:true});addEventListener('load',progress);
addEventListener('resize',()=>{if(innerWidth>835)showMenu(false);progress()});
progress();
let selected=0;
const norm=s=>s.toLocaleLowerCase('zh-CN');
function update(i){
 const rows=[...r.children];selected=Math.max(0,Math.min(i,rows.length-1));
 rows.forEach((a,j)=>a.classList.toggle('on',j===selected));
 rows[selected]?.scrollIntoView({block:'nearest'})
}
function snippet(v,s){
 const el=document.createElement('p'),iw=norm(v).indexOf(s);
 const start=Math.max(0,iw-31),end=Math.min(v.length,start+119);
 if(start>0)el.append('…');
 if(iw>=0&&s){el.append(v.slice(start,iw));const mark=document.createElement('mark');mark.textContent=v.slice(iw,iw+s.length);el.append(mark,v.slice(iw+s.length,end))}
 else el.append(v.slice(start,end));
 if(end<v.length)el.append('…');
 return el
}
function search(){
 const words=norm(q.value.trim()).split(/\s+/).filter(Boolean);
 const result=library.map(([href,title,topic,text])=>{
   const name=norm(title),h=norm(topic),v=norm(text);
   if(!words.every(t=>name.includes(t)||h.includes(t)||v.includes(t)))return;
   const score=words.reduce((a,t)=>a+(name.includes(t)?5:0)+(h.includes(t)?9:0)+(v.includes(t)?2:0),0);
   return {href,title,topic,text,score}
 }).filter(Boolean).sort((a,b)=>b.score-a.score);
 r.replaceChildren();const chapters=new Set();
 for(const z of result){
   if(!words.length&&chapters.has(z.title))continue;
   chapters.add(z.title);
   const a=document.createElement('a'),k=document.createElement('small'),b=document.createElement('strong');
   a.href=z.href;k.textContent=z.title;b.textContent=z.topic;
   a.append(k,b,snippet(z.text,words.find(t=>norm(z.text).includes(t))||''));r.append(a);
   if(r.children.length===60)break
 }
 $('info').textContent=words.length?(result.length?'匹配 '+result.length+' 个小节'+(result.length>60?'，列出前 60 个':'')+'　·　方向键选择，回车打开':'没有匹配的小节，试试料号、引脚或关键词'):'25 章全文检索　·　试试 U14、R29、焊盘或回环';
 r.scrollTop=0;update(0)
}
function openSearch(){showMenu(false);d.showModal();q.focus();q.select();search()}
$('find').onclick=openSearch;$('x').onclick=()=>d.close();
r.addEventListener('click',e=>{if(e.target.closest('a'))d.close()});
d.addEventListener('click',e=>{if(e.target===d)d.close()});
q.oninput=search;
q.onkeydown=e=>{
 if(e.isComposing)return;
 if(e.key==='ArrowUp'||e.key==='ArrowDown'){update(selected+(e.key==='ArrowUp'?-1:1));e.preventDefault()}
 if(e.key==='Enter'&&r.children[selected])r.children[selected].click()
};
addEventListener('keydown',e=>{
 if(e.key==='Escape')showMenu(false);
 if((e.key==='/'||((e.ctrlKey||e.metaKey)&&norm(e.key)==='k'))&&!d.open&&!e.altKey&&!e.isComposing){e.preventDefault();openSearch()}
});