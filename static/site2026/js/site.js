const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)],H=document.documentElement;
// motion rests when the visitor's system asks for it, until they press play
let wantMotion=false;
const still=()=>H.classList.contains('still')||(!wantMotion&&matchMedia('(prefers-reduced-motion:reduce)').matches);

/* menu */
const burger=$('.burger'),menu=o=>{document.body.classList.toggle('open',o);burger.setAttribute('aria-expanded',o)};
burger.onclick=()=>menu(!document.body.classList.contains('open'));
addEventListener('keydown',e=>{if(e.key==='Escape')menu(false)});

/* videos play only while visible */
const hero=$('.hero video'),pauseB=$('.pause');let heroStop=false;
// the banner film starts by itself; it rests only on its own button or the accessibility menu
const rests=v=>v===hero?heroStop||H.classList.contains('still'):still();
const vis=new Set(),play=v=>{(vis.has(v)&&!rests(v))?v.play().catch(()=>{}):v.pause()};
const vo=new IntersectionObserver(es=>es.forEach(e=>{e.isIntersecting?vis.add(e.target):vis.delete(e.target);play(e.target)}),{threshold:.15});
const vids=[hero,...$$('[data-v]')].filter(Boolean);if(hero){vis.add(hero);play(hero)}vids.forEach(v=>vo.observe(v));
const face=()=>{if(!pauseB)return;const off=rests(hero);pauseB.setAttribute('aria-label',off?'הפעלת הסרטון':'עצירת הסרטון');pauseB.firstElementChild.innerHTML=off?'<path d="M4 2l12 7-12 7z"/>':'<path d="M3 2h4v14H3zM11 2h4v14h-4z"/>'};
if(pauseB)pauseB.onclick=()=>{if(rests(hero)){heroStop=false;wantMotion=true;H.classList.remove('still')}else heroStop=true;vis.add(hero);vids.forEach(play);face()};face();

/* the ruler follows the product strip */
const tape=$('.tape');
if(tape)$('.track').addEventListener('scroll',e=>{tape.style.backgroundPositionX=`calc(100% + ${-e.target.scrollLeft}px)`},{passive:true});

/* service tiles: the film of the category plays under the pointer; its first frame is the still picture */
$$('.floor .tile').forEach(t=>{const v=$('video',t);let end;
 const go=()=>{clearTimeout(end);if(H.classList.contains('still'))return;v.play().catch(()=>{})};
 const rest=()=>{clearTimeout(end);end=setTimeout(()=>{v.pause();v.classList.remove('on');setTimeout(()=>{if(v.paused)v.currentTime=0},500)},750)};
 v.addEventListener('playing',()=>v.classList.add('on'));
 t._go=go;t._rest=rest;
 t.addEventListener('mouseenter',go);t.addEventListener('mouseleave',rest);
 t.addEventListener('focus',()=>t.matches(':focus-visible')&&go());t.addEventListener('blur',()=>{if(!t.matches(':hover'))rest()})});
if(matchMedia('(hover:hover)').matches&&$('.tiles')){const o=new IntersectionObserver(e=>{if(e[0].isIntersecting){o.disconnect();$$('.tile video').forEach(v=>v.preload='auto')}},{rootMargin:'200px'});o.observe($('.tiles'))}

// phones have no pointer: the row in the middle of the screen gets its colour and its film
if(matchMedia('(hover:none),(max-width:820px)').matches){const mid=new IntersectionObserver(es=>es.forEach(({target:t,isIntersecting:on})=>{t.classList.toggle('live',on);on?t._go():t._rest()}),{rootMargin:'-50% 0px -49.8% 0px'});$$('.floor .tile').forEach(t=>mid.observe(t))}

/* service tiles: print pass. The carriage travels the way the pointer travels, from one tile into the next */
$$('.floor .tile').forEach(t=>{const p=document.createElement('i');p.className='pass';p.setAttribute('aria-hidden','true');t.append(p);
 const side=e=>{const r=t.getBoundingClientRect(),x=(e.clientX-r.left)/r.width-.5,y=(e.clientY-r.top)/r.height-.5;return Math.abs(x)>Math.abs(y)?[Math.sign(x),0]:[0,Math.sign(y)]};
 const to=(x,y)=>p.style.transform=x||y?`translate(calc(${x*100}% + ${x*7}px),calc(${y*100}% + ${y*7}px))`:'translate(0,0)';
 const jump=(x,y)=>{p.style.transition='none';to(x,y);p.offsetWidth;p.style.transition=''};
 const open=([x,y])=>to(-x,-y);
 const close=([x,y])=>{if(!p.getAnimations().length)jump(-x,-y);to(0,0)};
 t.addEventListener('mouseenter',e=>open(side(e)));t.addEventListener('mouseleave',e=>close(side(e)));
 t.addEventListener('focus',()=>t.matches(':focus-visible')&&open([1,0]));t.addEventListener('blur',()=>{if(!t.matches(':hover'))close([-1,0])})});

/* moving product strip */
const track=$('.track');
if(track){const own=[...track.children];own.forEach(b=>{const c=b.cloneNode(true);c.tabIndex=-1;c.setAttribute('aria-hidden','true');track.append(c)});
  let pos=0,hold=0,seen=false,over=false,last=0;
  const loop=()=>own.length?Math.abs(track.children[own.length].offsetLeft-own[0].offsetLeft):1;
  // already moving when it comes into view, with its pictures loaded well ahead
  new IntersectionObserver(e=>seen=e[0].isIntersecting,{rootMargin:'300px 0px'}).observe(track);
  const near=new IntersectionObserver(e=>{if(e[0].isIntersecting){near.disconnect();$$('img',track).forEach(i=>i.loading='eager')}},{rootMargin:'2000px 0px'});near.observe(track);
  // a real pointer move rests it; the page scrolling under a resting pointer does not
  track.onmousemove=e=>{if(e.movementX||e.movementY)over=true};track.onmouseleave=()=>over=false;
  track.addEventListener('pointerdown',()=>hold=performance.now()+600);track.addEventListener('wheel',e=>{if(Math.abs(e.deltaX)>Math.abs(e.deltaY))hold=performance.now()+1500;else over=false},{passive:true});
  (function f(t){const dt=Math.min(50,t-last);last=t;
    if(Math.abs(track.scrollLeft-pos)>3)hold=Math.max(hold,t+1200); // the visitor is moving it
    if(seen&&!over&&!H.classList.contains('still')&&t>hold&&!$(':focus-visible',track)){pos-=dt*.045;track.scrollLeft=pos}else pos=track.scrollLeft;
    if(-pos>=loop()){pos+=loop();track.scrollLeft=pos}
    requestAnimationFrame(f)})(0);
  $$('.arrows button').forEach(b=>b.onclick=()=>{hold=performance.now()+3500;const d=b.dataset.d==='next'?-1:1,s=own[0].offsetWidth+14;if(d>0&&-track.scrollLeft<s*2)track.scrollLeft-=loop();track.scrollBy({left:d*s*2,behavior:still()?'auto':'smooth'})})}

/* picture viewer */
const box=$('#box');
if(box){let set=[],at=0;const show=i=>{at=(i+set.length)%set.length;const s=$('img',set[at]);$('img',box).src=s.src;$('img',box).alt=$('figcaption',box).textContent=s.alt};
  $$('.pics,.track').forEach(g=>g.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;set=$$('button',g);if(g===track)set=set.slice(0,set.length/2);show([...b.parentNode.children].indexOf(b)%set.length);box.showModal()}));
  $('.x',box).onclick=()=>box.close();$('.pv',box).onclick=()=>show(at-1);$('.nx',box).onclick=()=>show(at+1);
  box.onclick=e=>{if(e.target===box)box.close()};
  box.onkeydown=e=>{if(e.key==='ArrowRight')show(at-1);if(e.key==='ArrowLeft')show(at+1)}}

/* contact: opens a ready WhatsApp message. The second button opens a mail, and on the server (data-server) it sends the form itself, which needs an email address */
if($('.sent'))addEventListener('load',()=>$('#contact').scrollIntoView());
/* the notice over the form: opens on the click itself, and says "sent" only once the server has confirmed it */
const note=$('#form')&&document.createElement('div');
if(note){note.className='note';note.setAttribute('role','status');$('#form').append(note)}
const say=(k,html)=>{note.dataset.k=k;note.innerHTML=html};
async function sendMail(f,d){if(f.classList.contains('noted'))return;
  say('wait','<svg viewBox="0 0 80 80" aria-hidden="true"><circle cx="40" cy="40" r="35"/></svg><strong>שולחים את ההודעה</strong>');f.classList.add('noted');
  const rest=[...f.children].filter(x=>x!==note);rest.forEach(x=>x.inert=true);
  const back=()=>{f.classList.remove('noted');rest.forEach(x=>x.inert=false)};
  const stop=new AbortController,t=setTimeout(()=>stop.abort(),25000);let ok=false,bad='';
  try{const [r]=await Promise.all([fetch(location.pathname,{method:'POST',body:d,signal:stop.signal}),new Promise(r=>setTimeout(r,900))]);
    const h=new DOMParser().parseFromString(await r.text(),'text/html');ok=r.ok&&!!h.querySelector('.sent');bad=h.querySelector('.err')?.textContent.trim()||''}catch{}
  clearTimeout(t);
  if(!ok){back();$('.err').textContent=bad||'לא קיבלנו אישור שההודעה נשלחה. אפשר לנסות שוב, לשלוח בוואטסאפ או להתקשר: 052\u2060-\u20608086466.';return $('.big-btn',f).focus()}
  f.reset();$('.sent')?.remove();
  say('done','<svg viewBox="0 0 80 80" aria-hidden="true"><circle cx="40" cy="40" r="35"/><path pathLength="1" d="M25 41l11 11 20-23"/></svg><strong tabindex="-1">ההודעה נשלחה</strong><p>תודה שפניתם אלינו, נחזור אליכם בהקדם.</p><button type="button" class="other">שליחת הודעה נוספת</button>');
  $('strong',note).focus({preventScroll:true});$('button',note).onclick=()=>{back();f.elements.full_name.focus({preventScroll:true})}}
if($('#form'))$('#form').onsubmit=e=>{const f=e.target,srv='server' in f.dataset,mail=e.submitter?.value==='mail',NM=srv?'full_name':'name',MS=srv?'message':'msg',v=k=>f.elements[k].value.trim(),bad=[];e.preventDefault();
  for(const k of [NM,'email','phone']){const el=f.elements[k],ok=el.checkValidity()&&(k==='email'?!(srv&&mail)||v(k):v(k));el.setAttribute('aria-invalid',!ok);if(!ok)bad.push(el)}
  $('.err').textContent=bad.length?(bad[0].name==='email'?(v('email')?'כתובת האימייל לא תקינה.':'צריך למלא אימייל כדי לשלוח במייל.'):'צריך למלא שם מלא וטלפון כדי שנוכל לחזור אליכם.'):'';
  if(bad.length)return bad[0].focus();
  const topics=$$('[name=topic]:checked',f).map(x=>x.value).join(', ');
  if(srv&&mail){const d=new FormData(f);if(topics)d.set(MS,`נושא: ${topics}\n${v(MS)}`.trim());return sendMail(f,d)}
  const t=[`שלום, הגעתי מהאתר.`,`שם: ${v(NM)}`,`טלפון: ${v('phone')}`,v('company')&&`חברה: ${v('company')}`,v('email')&&`אימייל: ${v('email')}`,topics&&`נושא: ${topics}`,v(MS)&&`\n${v(MS)}`].filter(Boolean).join('\n');
  mail?location.href=`mailto:Arye.Textile@gmail.com?subject=${encodeURIComponent('פנייה מהאתר: '+v(NM))}&body=${encodeURIComponent(t)}`:open(`https://wa.me/972528086466?text=${encodeURIComponent(t)}`,'_blank','noopener')};

/* accessibility tools */
const ab=$('.a11y>button'),ap=$('.a11y>div');let zoom=100;
ab.onclick=()=>{ap.hidden=!ap.hidden;ab.setAttribute('aria-expanded',!ap.hidden)};
ap.onclick=e=>{const b=e.target.closest('button');if(!b)return;const {a,t}=b.dataset;
  if(t)b.setAttribute('aria-pressed',H.classList.toggle(t));
  else{zoom=a==="up"?Math.min(200,zoom+10):a==='down'?Math.max(90,zoom-10):100;H.style.fontSize=zoom+'%';if(a==='reset'){H.classList.remove('gray','inv','links','plain','still');$$('[aria-pressed]',ap).forEach(x=>x.setAttribute('aria-pressed',false))}}
  vids.forEach(play);face()};
