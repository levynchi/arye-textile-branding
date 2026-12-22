/* print room */
const O={
 item:['מוצר',[['long','בגד גוף ארוך'],['short','בגד גוף קצר'],['tee','חולצת טי'],['bag','תיק קנבס']]],
 mode:['סוג הדפסה',[['all','על כל הבד'],['one','הדפס במרכז']]],
 art:['מה מדפיסים',[['drops','טיפות'],['hearts','לבבות'],['twigs','ענפים'],['bolts','ברקים'],['stars','כוכבים'],['text','כיתוב']]],
 ink:['צבע ההדפס',[['#b4552a','חום אדמה'],['#1a1b1f','שחור'],['#2f55a4','כחול'],['#2f7d5b','ירוק'],['#e0567f','ורוד'],['#f2b632','צהוב'],['#ffffff','לבן']],1],
 cloth:['צבע הבד',[['#ffffff','לבן'],['#f3e3cd','שמנת'],['#c9d9ea','תכלת'],['#f3c4cc','ורוד'],['#8c9a72','זית'],['#c27a56','חמרה'],['#2a2c33','שחור']],1]};
const S={item:'long',mode:'all',art:'drops',ink:'#b4552a',cloth:'#ffffff'};let word='',prog=1,raf=0;
$('#opts').innerHTML=Object.entries(O).map(([k,[t,v,c]])=>`<fieldset><legend>${t}</legend><div class="row">${v.map(([a,b])=>`<label class="op${c?' c':''}"${c?` style="--c:${a}" title="${b}"`:''}><input type="radio" name="${k}" value="${a}"${S[k]===a?' checked':''}${c?` aria-label="${b}"`:''}><span>${c?'':b}</span></label>`).join('')}</div></fieldset>`+
 (k==='art'?'<div class="extra" id="xt" hidden><input id="word" maxlength="16" placeholder="כתבו שם או מילה" aria-label="הכיתוב להדפסה"></div>':'')).join('');
const cv=$('#cv'),cx=cv.getContext('2d'),off=document.createElement('canvas'),ox=off.getContext('2d');
const HERE=document.currentScript.src,W={};for(const k of ['long','short','tee','bag']){W[k]=new Image();W[k].onload=()=>k===S.item&&paint();W[k].src=new URL(`../img/wear-${k}.webp`,HERE)}
const CH={long:[.5,.4,.21],short:[.5,.4,.34],tee:[.5,.42,.3],bag:[.5,.63,.56]};
const P={
 hearts:'M0 .42C-.7 -.05-.42-.5-.14-.42-.02-.4 0-.27 0-.22 0-.27.02-.4.14-.42.42-.5.7-.05 0 .42Z',
 bolts:'M.12-.5L-.28.08H-.02L-.12.5 .28-.1H.03Z',
 twigs:'M-.03-.5H.03V.5H-.03ZM0-.1L.3-.34 .33-.28 0 .02ZM0-.1L-.3-.34-.33-.28 0 .02ZM0 .2L.27-.02 .3.04 0 .32ZM0 .2L-.27-.02-.3.04 0 .32Z',
 stars:'M0-.5L.13-.16 .48-.15 .2.07 .3.42 0 .22-.3.42-.2.07-.48-.15-.13-.16Z',
 drops:'M0-.46C.2-.42.24-.1.2.14 .17.4-.02.5-.14.4-.28.28-.2-.02-.16-.2-.13-.36-.1-.46 0-.46Z'};
for(const k in P)P[k]=new Path2D(P[k]);
const rnd=n=>{const x=Math.sin(n*127.1+11.7)*43758.5453;return x-Math.floor(x)};
function motif(c,x,y,s,rot){
  c.save();c.translate(x,y);c.rotate(rot);c.fillStyle=S.ink;
  if(S.art==='text'){const t=word||'השם שלכם';c.direction='rtl';c.textAlign='center';c.textBaseline='middle';c.font='800 100px Assistant';const f=Math.min(s*1.25/c.measureText(t).width,s*.8/100);c.font=`800 ${100*f}px Assistant`;c.fillText(t,0,0)}
  else{c.scale(s,s);c.fill(P[S.art])}
  c.restore();
}
function paint(){
  const g=W[S.item],b=cv.getBoundingClientRect(),d=Math.min(devicePixelRatio||1,2),w=Math.round(b.width*d),h=Math.round(b.height*d);
  if(!g.complete||!g.naturalWidth||!w)return;
  if(cv.width!==w||cv.height!==h){cv.width=off.width=w;cv.height=off.height=h}
  const k=Math.min(w*.97/g.width,h*.94/g.height),gw=g.width*k,gh=g.height*k,gx=(w-gw)/2,gy=(h-gh)/2,py=gy+gh*prog;
  ox.globalCompositeOperation='source-over';ox.fillStyle=S.cloth;ox.fillRect(0,0,w,h);
  ox.save();ox.beginPath();const y0=S.item==='bag'?gy+gh*.302:0;/* the bag's handles stay plain */ox.rect(0,y0,w,Math.max(0,py-y0));ox.clip();
  if(S.mode==='one'){const c=CH[S.item];motif(ox,gx+gw*c[0],gy+gh*c[1],gw*c[2],0)}
  else{const big=S.art==='text',sp=w*(big?.125:S.art==='drops'?.047:.07),sz=sp*(big?.72:S.art==='drops'?.62:.56);let n=0;
    for(let r=0,y=gy-sp;y<gy+gh+sp;y+=sp*.86,r++)for(let x=gx-sp+(r%2?sp/2:0);x<gx+gw+sp;x+=sp){n++;const j=S.art==='drops'?.3:0;
      motif(ox,x+(rnd(n)-.5)*sp*j,y+(rnd(n+999)-.5)*sp*j,sz*(j?.8+rnd(n+5)*.45:1),j?(rnd(n+77)-.5)*1.7:big?0:(n%2?.22:-.22))}}
  ox.restore();
  ox.globalCompositeOperation='destination-in';ox.drawImage(g,gx,gy,gw,gh);
  cx.globalCompositeOperation='source-over';cx.clearRect(0,0,w,h);cx.drawImage(off,0,0);
  cx.globalCompositeOperation='multiply';cx.drawImage(g,gx,gy,gw,gh);if(S.item==='long'||S.item==='short')cx.drawImage(g,gx,gy,gw,gh);
  cx.globalCompositeOperation='source-over';
  if(prog<1){const t=h*.018,s=w*.13,sx=gx+(gw-s)*(.5-.5*Math.cos(prog*Math.PI*7));
    cx.fillStyle='#1a1b1f';cx.fillRect(gx-w*.01,py-t/2,gw+w*.02,t);cx.fillStyle='#3d5078';cx.fillRect(sx,py-t*1.9,s,t*3.8);cx.fillStyle='#fff';for(let i=0;i<4;i++)cx.fillRect(sx+s*(.14+i*.2),py-t*.9,s*.1,t*.5)}
}
function print(){cancelAnimationFrame(raf);if(still()){prog=1;return paint()}
  const t0=performance.now();(function f(t){prog=Math.min(1,Math.max(0,(t-t0)/1500));paint();if(prog<1)raf=requestAnimationFrame(f)})(t0)}
$('#opts').addEventListener('change',e=>{const n=e.target.name;if(!(n in S))return;S[n]=e.target.value;
  if(n==='art'){$('#xt').hidden=S.art!=='text'}
  n==='cloth'?(cancelAnimationFrame(raf),prog=1,paint()):print()});
$('#word').oninput=e=>{word=e.target.value.trim();cancelAnimationFrame(raf);prog=1;paint()};
new ResizeObserver(paint).observe(cv);document.fonts.load('800 40px Assistant','אבג').then(paint);
const lo=new IntersectionObserver(es=>{if(es[0].isIntersecting){lo.disconnect();print()}},{threshold:.45});lo.observe(cv);

