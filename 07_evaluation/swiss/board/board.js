const $=x=>document.getElementById(x),G=D.games,C=D.cards;
const N={'dh-v6-refit-fixed':'V6 固定','dh-v6-refit-adaptive':'V6 动态','dh-v3-selective':'V3 节制','old-dh-90b8bd5b6ab8':'PPO B 10,016','pure-benchmark-dh':'纯 PPO 20,032'};
const K=[8,49,76,38,11,47,66,67],tips=['二费抢场，还是先挂咒符？','凯恩和巨怪的两条路线','正好 13 点斩杀','3 血对 28 血，靠吸血翻盘','两只随从，先解哪只？','只剩 1 血，却撞向巨怪','5 点伤害如何打满？','险胜发生在回合交接'];
const ed=['虫蛀缠蟒先打脸，再下异教低阶牧师。','留意第六回合固定版先出哪张牌。','巨怪、缠蟒、子嗣和英雄合计 13 点。','第 38 步选凝视，第 39 步吸血。','注意格里什毒刺虫的目标。','最后一步是原策略的选择。','两张毒刺虫加上英雄攻击。','观察第八回合结束时的血量变化。'];
const icons={play:'M7 4 20 12 7 20Z',pause:'M7 5V19M17 5V19',prev:'M6 5V19M19 5 9 12 19 19Z',next:'M18 5V19M5 5 15 12 5 19Z',backTurn:'M12 6 5 12 12 18M20 6 13 12 20 18',nextTurn:'M4 6 11 12 4 18M12 6 19 12 12 18',flip:'M5 19V5L2 8M5 5 8 8M19 5V19L16 16M19 19 22 16M10 12H14',full:'M3 9V3H9M15 3H21V9M21 15V21H15M9 21H3V15',more:'M6 9 12 15 18 9',logo:'M3 10 12 2 21 10 12 22Z M3 10H21 M8 10 12 2 16 10 12 22Z'};
function icon(n,size=20){return '<svg width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="'+(['play','prev','next'].includes(n)?'currentColor':'none')+'" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="'+(n==='pause'?4:1.7)+'"><path d="'+icons[n]+'"/></svg>'}
const esc=x=>String(x??'').replace(/[&<>"]/g,v=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[v]));
const name=id=>esc(C[id]?.[0]||id),ink=(seat,str)=>'<span class="ink'+seat+'">'+str+'</span>';
const badge=(seat)=>art(seat===0?'South':'North');
function texture(){
 let rays='',stars='',rings='';
 for(let j=0;j<120;j++)rays+='<path d="M0 -380V-'+(j%10===0?354:j%5===0?363:372)+'" stroke="'+(j%5===0?'#cfa865':'#8bb7c7')+'" transform="rotate('+j*3+')" stroke-width="'+(j%10===0?3:1)+'"/>';
 for(let r of [118,136,207,258,348,361,392,494,510])rings+='<circle fill="none" stroke="#819cb3" stroke-width="1.3" r="'+r+'" '+([136,348,494].includes(r)?'stroke-dasharray="3 11"':'')+'/>';
 for(let j=1;j<184;j++)stars+='<circle cx="'+(j*j*517%1591)+'" cy="'+(j*937%890)+'" r="'+((j*7%21)/11+.6)+'" fill="'+(j%3===0?'#7fd1d0':'#f8d7a3')+'" opacity="'+(j%6/15+.10)+'"/>';
 let petals='';for(let j=0;j<8;j++)petals+='<path d="M0 -332Q58 -128 0 -42Q-58 -128 0 -332ZM0 -182 63 -45 0 -78 -63 -45Z" transform="rotate('+j*45+')" fill="none" stroke="#c5b18a" stroke-width="1.4"/>';
 $('texture').innerHTML='<svg viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice"><defs><g id="corner" stroke="#8aa2b5" opacity=".42" fill="none"><path d="M0 196Q195 196 195 0M0 212Q211 212 211 0M0 162Q133 159 138 0M0 107 70 73 110 0"/><path d="M90 90 150 105 166 166 109 152Z M126 123 150 147" stroke="#e3bf78" stroke-width="3"/><circle cx="0" cy="0" r="256" stroke-dasharray="3 9"/></g></defs>'+stars+'<g transform="translate(800 450)" opacity=".28">'+rings+rays+petals+'</g><g opacity=".6"><use href="#corner"/><use href="#corner" transform="translate(1600 0) scale(-1 1)"/><use href="#corner" transform="translate(0 900) scale(1 -1)"/><use href="#corner" transform="translate(1600 900) scale(-1 -1)"/></g></svg>'
}
document.body.insertAdjacentHTML('beforeend',sprites());texture();
for(let id of ['logo','full','flip','play','next','prev','nextTurn','backTurn'])$(id).innerHTML=icon(id,id==='logo'?32:20);
$('logo').className='gold';
let idx=3,route=0,step=37,swapped=false,post=false,playing=false,tasks=[],segment=0,advancing=false;
const main=()=>G[idx],game=()=>route?main().ctrl[route-1]:main(),row=()=>game().steps[step],nextPS=()=>game().steps[step+1]?.ps||game().end;
const nm=(s,g=game())=>N[g.order[s]],q=(s)=>s===0?'South':'North';
const pct=(n,len)=>Math.max(0,n/(len-1)*100)+'%';
const flags={taunt:'嘲讽',shield:'圣盾',dormant:'休眠',frozen:'冻结',rush:'突袭',charge:'冲锋',lifesteal:'吸血',poisonous:'剧毒',reborn:'复生',silenced:'沉默',windfury:'风怒',prepared:'已准备',preparing:'准备中'};
function ref(c){if(!c)return '';return c[1]==='hero'?(c[2]==='opponent'?'对方英雄':'己方英雄'):name(c[0])}
function words(a){
 const [k,s,t,sel]=a;
 if(k==='end_turn')return ['结束回合',''];
 if(k==='hero_power')return ['使用英雄技能',ref(s)];
 if(k==='mulligan')return [sel.length?'换掉 '+sel.length+' 张牌':'全部保留',sel.map(ref).join('、')];
 if(k==='choose'){let p=sel[0];return [p[1]==='field'?'指定目标':p[1]==='hand'?'选中手牌':'选择',sel.map(c=>ref(c)).join('、')]}
 return [(k==='play'?'打出 ':'')+ref(s),t?'→ '+ref(t):'']
}
const verb=a=>words(a).filter(Boolean).join(' ');
function pic(z){return z.a[1]?.[0]||z.a[3][0]?.[0]||q(z.i)}
const cid=(c)=>'data-card="'+c[0]+'" data-stats="'+esc([c[1],c[2],c[3],c[5],(c[6]||[]).map(x=>flags[x]).filter(Boolean).join(' · ')].join('|'))+'"';
function stats(c){return (c[2]?'<span class="power">'+c[2]+'</span>':'')+'<span class="life">'+Math.max(0,c[3])+'</span>'+(c[4]?'<span class="armor">'+c[4]+'</span>':'')}
function status(z,id){return post?'':id===z.to?' target':id===z.from?' source':''}
function token(c,z){
 const ks=c[6],id=c[7];const labels=['dormant','taunt','shield','frozen','lifesteal','reborn','poisonous'].filter(k=>ks.includes(k)).map(k=>'<span class="'+(k==='lifesteal'?'vamp':k==='dormant'?'asleep':k==='frozen'?'block':'')+'">'+({lifesteal:'吸',taunt:'嘲',dormant:'休眠',shield:'盾',frozen:'冻',reborn:'复',poisonous:'毒'}[k])+'</span>').join('');
 return '<button data-unit="'+id+'" '+cid(c)+' class="fieldSlot'+status(z,id)+(ks.includes('taunt')?' wall':'')+(ks.includes('dormant')?' sleeping':'')+'" title="'+name(c[0])+' · '+c[2]+'/'+c[3]+'"><span class="portrait">'+art(c[0])+'</span>'+stats(c)+'<span class="marks">'+labels+'</span><span class="label">'+name(c[0])+'</span></button>'
}
function side(s,top,ps,z){
 const p=ps[s],c=p.h,id=c[7],w=p.w,isActive=z.i===s;
 let mana='<span class="crystals">'+Array.from({length:Math.min(10,Math.max(p.m,p.cap))},(_,j)=>'<i class="'+(j>=p.m?'dark':'')+'"></i>').join('')+'</span>';
 return '<div class="half tone'+s+' '+(top?'north':'south')+(isActive?' active':'')+'"><div class="seat"><div class="labels"><div class="ident"><b>'+nm(s)+'</b><span>'+(isActive?(post?'已行动':'行动中'):(game().first===s?'先手':'后手'))+'</span></div><div class="detail"><span>手牌 '+p.n+'</span><span>牌库 '+p.d+'</span></div></div><div data-unit="'+id+'" id="hero'+s+'" class="hero'+status(z,id)+'"><div class="face">'+badge(s)+'</div>'+stats(c)+'</div><div class="meter"><div class="detail"><span class="mana">'+p.m+' / '+p.cap+'</span> 法力</div>'+mana+'</div>'+(w?'<button data-unit="'+w[7]+'" class="weapon" '+cid(w)+'>'+art(w[0])+'<span>'+name(w[0])+'<br><strong>'+w[2]+' / '+w[5]+'</strong></span></button>':'')+'</div><div class="pool '+(p.f.length>5?'crowded':'')+'">'+(p.f.map(c=>token(c,z)).join('')||'<span class="empty">空场</span>')+'</div></div>'
}
function hand(z){
 let sel=new Set(z.a[3].map(x=>x[3]));if(z.a[1])sel.add(z.a[1][3]);
 let choice=z.phase==='choice',m=z.phase==='mulligan',cards=choice?z.choice:z.hands;
 let list=cards.map(c=>{let ok=sel.has(c[7]),tag=m?'换掉':choice?'选中':'打出';
 return '<button '+cid(c)+' class="mini '+(ok?'chosen':'')+'" title="'+name(c[0])+'">'+art(c[0])+'<span class="manaCost">'+(c[1]??'·')+'</span>'+(c[2]!=null&&(c[3]!=null||c[5]!=null)?'<span class="ms">'+c[2]+'/'+(c[3]??c[5])+'</span>':'')+(ok?'<span class="tick">'+tag+'</span>':'')+'<span class="title">'+name(c[0])+'</span></button>'}).join('');
 $('rack').innerHTML='<div class="rackline"><b>'+ink(z.i,nm(z.i))+'</b> · '+(m?'换牌':choice?(z.to?'选择目标':'可选项'):(post?'行动前手牌':'手牌'))+' × '+cards.length+'<span>'+(choice?'金色为实选':'点牌查看详情')+'</span></div><div class="hand">'+(list||'<span class="empty">没有手牌</span>')+'</div>';
 const chosen=$('rack').querySelector('.chosen');if(chosen){let box=chosen.parentElement;box.scrollLeft=chosen.offsetLeft-(box.clientWidth-chosen.clientWidth)/2}
}
function delta(z){
 const ans=[];
 z.changes.forEach(ch=>{
 if(ch.kind==='update'&&ch.values.health){
  let [a,b]=ch.values.health;let s=z.ps.findIndex(p=>p.h[7]===ch.id);
  if(s!==-1&&a!==b)ans.push('<span class="'+(b<a?'neg':'pos')+'">'+(s===z.i?'己方':'对方')+' '+a+' → '+Math.max(0,b)+'</span>');
 }else if(ch.kind==='leave'||ch.kind==='enter')ans.push('<span>'+name(ch.card)+(ch.kind==='leave'?'离场':ch.zone==='w'?'装备':'入场')+'</span>')
 });return ans.join('')
}
function actionView(z){
 let [what,to]=words(z.a),card=pic(z);
 const message=z.base?('原选 · '+verb(z.base)):(z.num===1?'唯一合法操作':(z.why==='proof'||z.why==='proof_next'?'斩杀路线':z.phase==='choice'?z.num+' 个选项':'沿用模型首选'));
 $('action').innerHTML='<div class="rtitle">'+ink(z.i,nm(z.i))+'<small>第 '+(step+1)+' 步</small></div><div class="desc"><button '+(C[card]?'data-card="'+card+'"':'disabled')+'>'+art(card)+'</button><div>'+what+(to?'<em>'+to+'</em>':'')+'</div></div><div class="rsub '+(z.base?'changed':'')+'">'+message+'</div><div class="net">'+delta(z)+'</div>'
}
function history(){
 let list=game().steps;
 $('scroll').innerHTML=list.map((z,i)=>'<button class="listrow tone'+z.i+'" data-step="'+i+'"><span class="seq">'+(i+1)+'</span><span class="dot"></span>'+art(pic(z))+'<span>'+verb(z.a)+'</span>'+(z.base?'<span class="ico" title="搜索改选">◆</span>':'')+'</button>').join('');
 $('ticks').innerHTML=list.map((z,i)=>i&&z.t!==list[i-1].t?'<i style="left:'+pct(i,list.length)+'"></i>':'').join('')+'<i class="pin" style="left:'+pct((route?game().div:K[idx])-1,list.length)+'"></i>'
}
function hud(){
 const g=game(),z=row(),size=g.steps.length;
 $('turn').textContent=z.phase==='mulligan'?'起手换牌':('第 '+Math.ceil(z.t/2)+' 回合');
 $('pos').textContent=(step+1)+' 手';$('total').textContent=size+' 手';$('seek').max=size;$('seek').value=step+1;
 $('seek').style.setProperty('--p',pct(step,size));$('prev').disabled=step===0;$('next').disabled=step===size-1&&post;
 $('state').textContent=post?'看行动前':'看结算后';
 $('backTurn').disabled=!step;$('nextTurn').disabled=step===size-1&&post;
 let list=$('scroll');for(let [j,b] of Array.from(list.children).entries()){b.classList.toggle('fresh',j===step);b.classList.toggle('upcoming',j>step)}
 const now=list.children[step];if(now)list.scrollTop=now.offsetTop-list.clientHeight*.51;
 const done=post&&step===size-1;
 $('finish').hidden=!done;$('finish').textContent=nm(g.winner)+' 获胜';
}
function units(){
 let data={},a=$('arena').getBoundingClientRect();
 $('sides').querySelectorAll('[data-unit]').forEach(e=>{const r=e.getBoundingClientRect();data[e.dataset.unit]={el:e,x:r.left-a.left+r.width/2,y:r.top-a.top+r.height*.45,w:r.width,h:r.height}});
 return data
}
function point(u,z){return [z.from?u[z.from]:u[z.ps[z.i].h[7]],u[z.to]]}
function arrow(z){
 if(post||!z.to)return;
 let pcs=units(),[a,b]=point(pcs,z);if(!a||!b)return;
 const A=$('arena'),H=A.clientHeight,W=A.clientWidth;
 const dx=b.x-a.x,dy=b.y-a.y,dist=Math.hypot(dx,dy)||1,ux=dx/dist,uy=dy/dist;
 let k=Math.min(53,Math.max(14,dist*.15))*(dx>=0?-1:1),mx=(a.x+b.x)*.5-uy*k,my=(a.y+b.y)*.5+ux*k;
 const cut=(p,ratio)=>{let l=Math.hypot(p.x-mx,p.y-my)||1;return [p.x+(mx-p.x)/l*p.w*ratio,p.y+(my-p.y)/l*p.w*ratio]};
 let st,en,best=1e9,chosen;
 const obstruct=Object.values(pcs).filter(el=>el!==a&&el!==b);
 for(const amp of [-1,1,-2,2,-.55,.55,-3,3,0,-4,4,-5,5,-6,6,-7,7,-8,8]){
   const bend=amp*Math.min(54,W*.052,dist*.25);
   let x=(a.x+b.x)/2-uy*bend,y=(a.y+b.y)/2+ux*bend;
   mx=x;my=y;let l=cut(a,.25),r=cut(b,.32);
   let cost=Math.abs(amp)*2+(amp===0?5:0);
   for(let m=1;m<=26;m++){
    const t=m/27,v=1-t,px=l[0]*v*v+2*t*v*x+r[0]*t*t,py=l[1]*v*v+2*t*v*y+r[1]*t*t;
    if(px<12||px>W-12||py<8||py>H-8)cost+=100;
    if(Math.abs(py-H*.5)<13&&Math.abs(px-W*.5)<48)cost+=5;
    for(const o of obstruct){
      const dd=Math.hypot((px-o.x)/(o.w*.53+2),(py-o.y)/(o.h*.53+2));
      if(dd<1.05)cost+=(1.05-dd)*20
    }
   }
   if(cost<best){best=cost;chosen=[x,y,l,r]}
 }
 [mx,my,st,en]=chosen;
 let d='M'+st.join(' ')+' Q'+mx+' '+my+' '+en.join(' '),col=z.from?'#ff8a73':'#f6cd7a';
 $('fx').innerHTML='<svg width="100%" height="100%" viewBox="0 0 '+W+' '+H+'"><defs><marker id="head" markerWidth="5" markerHeight="5" refX="4.5" refY="2.5" orient="auto"><path d="M0 0 5 2.5 0 5 1 2.5Z" fill="'+col+'"/></marker></defs><path d="'+d+'" fill="none" stroke="#090d19d9" stroke-width="8" stroke-linecap="round"/><path d="'+d+'" class="fxline" fill="none" stroke="'+col+'" stroke-width="4" stroke-linecap="round" marker-end="url(#head)"/></svg>';
}
const reduce=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function anim(e,keys,ms,opt={}){if(!reduce&&e?.animate)return e.animate(keys,{duration:Math.max(50,ms),easing:'cubic-bezier(.2,.65,.32,1)',...opt})}
function pop(p,label,cls='',ms=1200,offset=0){
 if(!p)return;
 let el=document.createElement('div');el.className='pop '+cls;el.textContent=label;
 el.style.left=Math.min($('arena').clientWidth-35,Math.max(35,p.x+(p.w/2+14)*(p.x>=$('arena').clientWidth*.55?-1:1)))+'px';
 el.style.top=Math.max(31,Math.min($('arena').clientHeight-24,p.y+offset))+'px';
 $('fx').append(el);anim(el,[{opacity:0,transform:'translate(-50%,-15%) scale(.6)'},{offset:.17,opacity:1,transform:'translate(-50%,-55%) scale(1.08)'},{offset:.68,opacity:1,transform:'translate(-50%,-60%) scale(1)'},{opacity:0,transform:'translate(-50%,-100%)'}],ms,{fill:'forwards'})
}
function board(){
 let z=row(),ps=post?nextPS():z.ps;
 $('fx').replaceChildren();$('sides').innerHTML=side(swapped?0:1,true,ps,z)+side(swapped?1:0,false,ps,z);
 hud();arrow(z);
}
function strike(ms){
 let z=row(),u=units(),[a,b]=point(u,z);
 if(!a)return;
 if(z.from&&b){
  let dx=b.x-a.x,dy=b.y-a.y,dist=Math.hypot(dx,dy)||1,amt=Math.max(.32,1-(a.w+b.w)*.38/dist);
  a.el.style.zIndex=8;
  anim(a.el,[{transform:'translate(0) scale(1)'},{offset:.32,transform:'translate('+(-14*dx/dist)+'px,'+(-14*dy/dist)+'px) scale(1.08)'},{offset:.74,transform:'translate('+(dx*amt)+'px,'+(dy*amt)+'px) scale(1.05)'},{transform:'translate(0)'}],ms);
 }else if(z.a[0]==='play'||z.a[0]==='choose'||z.a[0]==='hero_power'){
  if(z.a[0]==='choose'&&!b)return;
  const change=z.changes.find(c=>c.kind==='enter'&&c.seat===z.i);
  let to=b||{x:$('arena').clientWidth*.5,y:$('arena').clientHeight*((swapped?1:0)===z.i?.62:.38)};
  if(change&&change.zone==='f'){
   const n=nextPS()[z.i].f.length,space=Math.min(175,$('arena').clientWidth*.13,$('arena').clientHeight*.228);
   to.x+=(change.slot-(n-1)/2)*space
  }
  const e=document.createElement('div');e.className='fly';e.innerHTML=art(z.to&&z.phase==='choice'&&step>0?pic(game().steps[step-1]):pic(z));
  e.style.left=a.x+'px';e.style.top=a.y+'px';$('fx').append(e);
  anim(e,[{transform:'translate(-50%,-50%) scale(.32)',opacity:0},{opacity:1,offset:.3},{transform:'translate(calc(-50% + '+(to.x-a.x)+'px),calc(-50% + '+(to.y-a.y)+'px)) scale(1.14)',opacity:.74}],ms,{fill:'forwards'});
 }
}
function resolve(ms=1000){
 const before=units(),z=row();post=true;board();const after=units();
 for(let [id,u] of Object.entries(after)){
  const old=before[id];
  if(!old)anim(u.el,[{opacity:.15,transform:'scale(.6)',filter:'brightness(3)'},{offset:.72,opacity:1,transform:'scale(1.05)'},{transform:'scale(1)'}],ms*.49);
  else if(Math.abs(u.x-old.x)>1)anim(u.el,[{transform:'translateX('+(old.x-u.x)+'px)'},{transform:'translateX(0)'}],ms*.34);
 }
 for(let c of z.changes){
  const id=c.id,u=after[id]||before[id];if(!u)continue;
  if(c.kind==='leave'&&before[id]){
    let ghost=before[id].el.cloneNode(true);
    ghost.style.cssText='position:absolute;pointer-events:none;left:'+(u.x-u.w/2)+'px;top:'+(u.y-u.h*.45)+'px;width:'+u.w+'px;height:'+u.h+'px';
    if(!reduce){$('fx').append(ghost);anim(ghost,[{opacity:1,filter:'brightness(1.6)'},{opacity:0,transform:'scale(.6) translateY(20px)',filter:'grayscale(1) blur(3px)'}],ms*.44,{fill:'forwards'})}
    if(z.changes.length<7)pop(u,'离场','exit',ms*.7);
  }else if(c.kind==='update'){
   let h=c.values.health,a=c.values.atk;
   if(h){let diff=h[1]-h[0];pop(u,(diff>0?'+':'−')+Math.abs(diff),diff>0?'heal':'',ms);
     if(diff<0)anim(u.el,[{transform:'translateX(-4px)',filter:'brightness(2)'},{transform:'translateX(4px)'},{transform:'translateX(-2px)'},{transform:'translateX(0)'}],ms*.35)}
   if(a&&a[1]>a[0]&&c.id!==z.ps[0].h[7]&&c.id!==z.ps[1].h[7])pop(u,'+'+(a[1]-a[0])+' 攻','exit gain',ms,h?33:0)
  }
 }
}
function clear(){advancing=false;tasks.forEach(id=>clearTimeout(id));tasks=[];segment++}
function later(fn,t){const s=segment;tasks.push(setTimeout(()=>{if(s===segment)fn()},t))}
function reflect(){
 $('play').innerHTML=icon(playing?'pause':'play',23);
 $('play').setAttribute('aria-label',playing?'暂停':'播放');
}
function stop(){playing=false;clear();reflect();$('sides').getAnimations({subtree:true}).forEach(x=>x.cancel());$('fx').replaceChildren();arrow(row())}
function run(){
 clear();reflect();
 let duration=(row().phase==='choice'||row().phase==='mulligan'?2980:row().a[0]==='end_turn'?1450:2260)/Number($('speed').value);
 if(!post){
  later(()=>strike(duration*.23),duration*.28);later(()=>resolve(duration*.5),duration*.52)
 }
 later(()=>{
   if(step===game().steps.length-1){playing=false;reflect();return}
   step++;post=false;frame();run()
 },post?420/Number($('speed').value):duration)
}
function toggle(){if(playing)return stop();if(post&&step===game().steps.length-1){step=0;post=false;frame()}playing=true;run()}
function frame(){board();hand(row());actionView(row())}
function seek(n,after=false){
 stop();step=Math.max(0,Math.min(n,game().steps.length-1));post=after;frame()
}
function advance(){
 if(advancing||playing||post){seek(step+1,step+1>=game().steps.length);return}
 stop();
 const end=step+1===game().steps.length;
 advancing=true;strike(235);later(()=>resolve(740),245);
 if(!end)later(()=>seek(step+1),825)
}
function phase(){stop();if(post){post=false;board()}else{strike(360);later(()=>resolve(1370),375)}}
function load(n,r,k,after=false){
 stop();idx=n;route=r;step=k;post=after;
 let g=main();
 $('open').innerHTML='<small>R'+g.rnd+' · '+(n%2?'换座':'首局')+'</small>'+ink(0,nm(0,g))+' <span style="color:#8295ae;font-size:11px">vs</span> '+ink(1,nm(1,g))+icon('more',16);
 $('route').innerHTML='<option value="0">瑞士轮正赛</option>'+g.ctrl.map((x,j)=>'<option value="'+(j+1)+'">关闭 '+nm(x.swap,g)+' 搜索</option>').join('');$('route').value=r;
 $('reason').textContent=r?'第 '+game().div+' 步首次分歧 · '+(game().flip?'胜负翻转':'胜者相同'):ed[idx];
 $('jump').textContent=r?'回到分歧':'回到看点';
 history();frame()
}
function turn(dir){
 let list=game().steps,k=step;
 const t=x=>x.phase==='mulligan'?0:x.t;
 if(dir>0){while(k<list.length&&t(list[k])===t(row()))k++;seek(k,k>=list.length)}
 else{if(k)k--;while(k&&t(list[k-1])===t(list[k]))k--;seek(k)}
}
function cardInfo(id,stats){
 stop();const card=C[id];if(!card)return;
 const [cost,atk,hp,dura,kw]=(stats||'').split('|');
 const tags=[cost?'当前 '+cost+' 费':card[2]!=null?'基础 '+card[2]+' 费':'',hp||dura?atk+' / '+(hp||dura):'',kw].filter(Boolean).join('　');
 $('details').innerHTML=art(id)+'<b>'+esc(card[0])+'</b><div class="gold">'+esc(tags)+'</div><p>'+esc((card[1]||'没有额外说明。').replaceAll('@','　/　强化后 '))+'</p><small>基础卡文 · 费用与身材以棋盘为准</small>';
 $('info').showModal()
}
function picker(){
 stop();$('group').innerHTML=G.map((g,j)=>'<button data-game="'+j+'" class="'+(j===idx?'selected':'')+'"><small>第 '+g.rnd+' 轮 · '+(j%2?'换座':'首局')+' · '+g.steps.length+' 步</small><b>'+ink(0,nm(0,g))+' × '+ink(1,nm(1,g))+'</b><em>'+tips[j]+'</em></button>').join('');$('games').showModal()
}
$('open').onclick=picker;
$('open').title='切换对局或直达精彩回合';
$('featured').onclick=e=>{
 const button=e.target.closest('[data-highlight]');
 if(!button)return;
 const j=Number(button.dataset.highlight);
 $('games').close();
 load(j,0,K[j]-1);
};
$('group').onclick=e=>{let el=e.target.closest('[data-game]');if(!el)return;let j=+el.dataset.game;$('games').close();load(j,0,0)};
$('switch').onclick=()=>load(idx^1,0,0);
$('flip').onclick=()=>{stop();swapped=!swapped;frame()};
$('how').onclick=()=>{stop();$('help').showModal()};
$('full').onclick=async()=>{try{if(!document.fullscreenElement)await document.documentElement.requestFullscreen();else await document.exitFullscreen()}catch{document.body.classList.toggle('theater')}};
$('route').onchange=e=>{let r=+e.target.value,div=r?main().ctrl[r-1].div:game().div;load(idx,r,div-1)};
$('scroll').onclick=e=>{let el=e.target.closest('[data-step]');if(el)seek(+el.dataset.step)};
$('jump').onclick=$('key').onclick=()=>seek((route?game().div:K[idx])-1);
$('play').onclick=toggle;$('state').onclick=phase;
$('next').onclick=advance;$('prev').onclick=()=>seek(step-1);
$('nextTurn').onclick=()=>turn(1);$('backTurn').onclick=()=>turn(-1);
$('start').onclick=()=>seek(0);$('end').onclick=()=>seek(game().steps.length-1,true);
$('speed').onchange=()=>{if(playing){stop();playing=true;run()}};
$('seek').oninput=e=>seek(+e.target.value-1);
document.addEventListener('click',e=>{
 let el=e.target.closest('[data-card]');if(el)cardInfo(el.dataset.card,el.dataset.stats);
 if(e.target.closest('[data-close]'))e.target.closest('dialog').close();
 if(e.target.tagName==='DIALOG'&&(e.clientY<e.target.getBoundingClientRect().top||e.clientX<e.target.getBoundingClientRect().left||e.clientY>e.target.getBoundingClientRect().bottom||e.clientX>e.target.getBoundingClientRect().right))e.target.close()
});
window.onkeydown=e=>{if(document.querySelector('dialog[open]')||e.ctrlKey||e.metaKey||e.altKey)return;
 if(e.target.tagName==='SELECT'&&e.key!==' ')return;
 const keys={' ':'play',ArrowLeft:e.shiftKey?'backTurn':'prev',ArrowRight:e.shiftKey?'nextTurn':'next',f:'full',F:'full',Home:'start',End:'end'};
 if(keys[e.key]){e.preventDefault();$(keys[e.key]).click()}
};
new ResizeObserver(()=>{if(!post&&!playing){$('fx').replaceChildren();arrow(row())}}).observe($('arena'));
const url=new URLSearchParams(location.hash.slice(1)),startGame=Number(url.get('game'))-1,initial=Number.isInteger(startGame)&&G[startGame]?startGame:3;
const at=Number(url.get('step'))-1;
load(initial,0,Number.isInteger(at)&&G[initial].steps[at]?at:(K[initial]-1));
