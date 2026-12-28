'use strict';
const get=id=>document.getElementById(id);
const filters=document.querySelector('.filters');
const items=Array.from(document.querySelectorAll('.finding'));
if(filters&&items.length){
  filters.hidden=false;
  const buttons=Array.from(filters.querySelectorAll('button'));
  buttons.forEach(button=>button.addEventListener('click',()=>{
    const kind=button.dataset.filter;
    buttons.forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
    let shown=0;
    for(const card of items){
      card.hidden=kind!=='all' && card.dataset.level!==kind;
      if(!card.hidden)shown++;
    }
    get('none').hidden=shown!==0;
  }));
}
const query=get('query');
if(query){
  const rows=Array.from(get('inventory').rows).map(row=>[row,
    Array.from(row.cells,cell=>cell.textContent).join(' ').toUpperCase()]);
  function find(){
    const value=query.value.trim().toUpperCase();
    const exact=rows.some(([row])=>row.cells[0].textContent===value);
    let hits=0;
    for(const [row,text] of rows){
      row.hidden=exact?row.cells[0].textContent!==value:!text.includes(value);
      if(!row.hidden)hits++;
    }
    get('matches').textContent=hits+' / '+rows.length;
    get('inventory').closest('.sheet').scrollTo(0,0);
  }
  query.addEventListener('input',find);
  query.closest('.search').hidden=false;
  find();
}
