/* Reference checks from Sparrow gem component sample.html, run only by Playwright. */
/* ===== BEGIN sparrow-gem integrity checks (run on any page that uses <sparrow-gem>) ===== */
window.__sparrowGemChecks=async function(){
 var out=[],add=function(name,pass,detail){out.push({name:name,pass:!!pass,detail:detail||''})};
 var els=[].slice.call(document.querySelectorAll('sparrow-gem'));
 add('Component is registered',!!customElements.get('sparrow-gem'));
 add('At least one sparrow-gem element is on the page',els.length>0,els.length+' found');
 var bad=els.filter(function(e){return !e.shadowRoot||e.shadowRoot.querySelectorAll('.f').length!==GEM_N});
 add('Every instance renders '+GEM_N+' facets',els.length>0&&!bad.length,bad.length+' instance(s) wrong');
 var unresolved=0;els.forEach(function(e){if(!e.shadowRoot)return;e.shadowRoot.querySelectorAll('polygon[fill^="url("]').forEach(function(p){var id=p.getAttribute('fill').slice(5,-1);if(!e.shadowRoot.getElementById(id))unresolved++})});
 add('Every gradient fill resolves inside its own shadow root',!unresolved,unresolved+' broken reference(s)');
 var leak=els.some(function(e){return !!e.querySelector('style,link,svg')});
 add('No styles or markup leak into the light DOM',!leak);
 var ext=els.some(function(e){return e.shadowRoot&&e.shadowRoot.querySelector('image,img,link,use[href^="http"],foreignObject')});
 add('No external requests (images, links, foreignObject)',!ext);
 var sheet=els[0]&&els[0].shadowRoot&&els[0].shadowRoot.querySelector('style');var rules=sheet&&sheet.sheet?[].slice.call(sheet.sheet.cssRules):[];
 var kfProps=new Set();rules.forEach(function(r){if(r.type===7)[].slice.call(r.cssRules).forEach(function(k){for(var i=0;i<k.style.length;i++)kfProps.add(k.style[i])})});
 var okProps=[].slice.call(kfProps).every(function(p){return p==='transform'||p==='opacity'});
 add('Animations only change transform and opacity',kfProps.size>0&&okProps,[].slice.call(kfProps).join(', '));
 add('prefers-reduced-motion is handled',rules.some(function(r){return r.type===4&&/prefers-reduced-motion/.test(r.conditionText||r.media.mediaText)}));
 var a11yBad=els.filter(function(e){return !(e.getAttribute('aria-hidden')==='true'||(e.getAttribute('role')==='img'&&e.getAttribute('aria-label')))});
 add('Each instance is decorative (aria-hidden) or has role=img with a label',els.length>0&&!a11yBad.length,a11yBad.length+' instance(s) wrong');
 var threw=false;try{els.forEach(function(e){e.nudge()})}catch(x){threw=true}
 add('nudge() runs without errors',!threw&&els.length>0);
 var tmp=document.createElement('sparrow-gem');tmp.setAttribute('pace','2');tmp.style.cssText='position:absolute;left:-9999px';document.body.appendChild(tmp);
 var tv=tmp._svg&&tmp._svg.style.getPropertyValue('--t');tmp.remove();
 add('pace attribute is applied',tv==='2s',tv);
 var before=els.map(function(e){var r=e.getBoundingClientRect();return r.width+'x'+r.height});
 await new Promise(function(r){setTimeout(r,1500)});
 var after=els.map(function(e){var r=e.getBoundingClientRect();return r.width+'x'+r.height});
 add('Layout stays stable while it breathes (no size change in 1.5 s)',els.length>0&&before.join()===after.join());
 add('No console errors since this check started',!window.__gemErr||window.__gemErr.length===0,(window.__gemErr||[]).slice(0,2).join(' | '));
 return out};
var GEM_N=46;window.__gemErr=[];var _ce=console.error;console.error=function(){window.__gemErr.push([].slice.call(arguments).join(' ').slice(0,120));_ce.apply(console,arguments)};
/* ===== END sparrow-gem integrity checks ===== */

/* ===== BEGIN sparrow design audit (read-only; run on ANY page, returns a small JSON object) ===== */
window.__sparrowAudit=function(opts){
 opts=opts||{};var exclude=opts.exclude||[];
 var TARGET=['#1F9A55','#178246','#0F6B3A','#E6F4EC','#C9EACF','#F2FAF5','#072925','#0C3A34','#56F774','#6CC17C','#1D1D1F','#424245','#6E6E73','#86868B','#F5F5F7','#FFFFFF','#E4E4E8','#EDEDF0','#DDF3E5','#B42323','#FDE4E4','#B5470A','#FFE5D0','#7A4B00','#FEF4DE','#7C5CE0','#3A75D1','#E8622C','#1F7A7B'];
 var T=TARGET.map(function(h){return[parseInt(h.slice(1,3),16),parseInt(h.slice(3,5),16),parseInt(h.slice(5,7),16)]});
 var parse=function(s){var m=s&&s.match(/rgba?\(([^)]+)\)/);if(!m)return null;var p=m[1].split(/[ ,\/]+/).filter(Boolean).map(parseFloat);return{r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}};
 var hex=function(c){return'#'+[c.r,c.g,c.b].map(function(v){return Math.round(v).toString(16).padStart(2,'0')}).join('').toUpperCase()};
 var grey=function(c){return Math.max(c.r,c.g,c.b)-Math.min(c.r,c.g,c.b)<=10};
 var near=function(c){var best=1e9;T.forEach(function(t){var d=Math.hypot(c.r-t[0],c.g-t[1],c.b-t[2]);if(d<best)best=d});return best<=28};
 var lum=function(c){var f=function(v){v/=255;return v<=.03928?v/12.92:Math.pow((v+.055)/1.055,2.4)};return .2126*f(c.r)+.7152*f(c.g)+.0722*f(c.b)};
 var ratio=function(a,b){var l1=lum(a),l2=lum(b);return(Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05)};
 var top=function(o,n){return Object.keys(o).map(function(k){return[k,o[k]]}).sort(function(a,b){return b[1]-a[1]}).slice(0,n)};
 var inc=function(o,k){o[k]=(o[k]||0)+1};
 var skip=function(e){return exclude.some(function(s){try{return e.closest(s)}catch(x){return false}})};
 var all=[].slice.call(document.body.querySelectorAll('*')).slice(0,4000).filter(function(e){if(skip(e))return false;var r=e.getBoundingClientRect();if(!r.width||!r.height)return false;var s=getComputedStyle(e);return s.visibility!=='hidden'&&s.display!=='none'&&!/^(SCRIPT|STYLE|SVG|PATH|G|DEFS)$/i.test(e.tagName)});
 var fonts={},sizes={},textC={},bgC={},bdC={},radii={},offC={},cls=function(e){return e.tagName.toLowerCase()+(typeof e.className==='string'&&e.className.trim()?'.'+e.className.trim().split(/\s+/)[0]:'')};
 var tiny=0,lowC=0,lowEx=[],textEls=0,unk=0,effBg=function(e){while(e){var cs=getComputedStyle(e),c=parse(cs.backgroundColor);if(c&&c.a>=.99)return c;if(cs.backgroundImage&&cs.backgroundImage!=='none')return null;e=e.parentElement}return{r:255,g:255,b:255,a:1}};
 all.forEach(function(e){var s=getComputedStyle(e);
  var hasText=[].some.call(e.childNodes,function(n){return n.nodeType===3&&n.textContent.trim()});
  if(hasText){textEls++;inc(fonts,s.fontFamily.split(',')[0].replace(/["']/g,'').trim());var fs=parseFloat(s.fontSize);inc(sizes,Math.round(fs)+'px');if(fs<12)tiny++;
   var tc=parse(s.color);if(tc){if(!grey(tc)){inc(textC,hex(tc));if(!near(tc))inc(offC,hex(tc))}else inc(textC,hex(tc));
    if(textEls<=600){var bg=effBg(e);if(!bg)unk++;else{var r=ratio(tc,bg),big=fs>=24||(fs>=18.66&&+s.fontWeight>=700);if(r<(big?3:4.5)){lowC++;if(lowEx.length<5)lowEx.push(cls(e)+' '+r.toFixed(1)+':1 '+hex(tc)+' on '+hex(bg))}}}}}
  var bc=parse(s.backgroundColor);if(bc&&bc.a>.05){inc(bgC,hex(bc));if(!grey(bc)&&!near(bc))inc(offC,hex(bc))}
  var bw=parseFloat(s.borderTopWidth);if(bw>0){var bo=parse(s.borderTopColor);if(bo&&bo.a>.05)inc(bdC,hex(bo))}
  if((bc&&bc.a>.05)||bw>0){var rd=s.borderTopLeftRadius;inc(radii,rd.indexOf('%')>-1?'round':rd.replace('px',''))}});
 var interactive=all.filter(function(e){return e.matches('button,[role=button],a[href],input:not([type=hidden]),select,textarea,[tabindex]:not([tabindex="-1"]),summary')});
 var nameOf=function(e){return(e.getAttribute('aria-label')||e.getAttribute('aria-labelledby')||(e.innerText||'').trim()||e.getAttribute('title')||e.getAttribute('alt')||(e.labels&&e.labels.length?'x':'')||e.getAttribute('placeholder')||(e.querySelector('img[alt]')?'x':''))};
 var unnamed=interactive.filter(function(e){return !nameOf(e)}), small=interactive.filter(function(e){var r=e.getBoundingClientRect();return r.width<24||r.height<24});
 var imgs=all.filter(function(e){return e.tagName==='IMG'&&!e.hasAttribute('alt')});
 var btnR={},btnH=[];interactive.filter(function(e){return e.matches('button,[role=button]')}).forEach(function(e){var s=getComputedStyle(e);inc(btnR,s.borderTopLeftRadius.replace('px',''));btnH.push(Math.round(e.getBoundingClientRect().height))});btnH.sort(function(a,b){return a-b});
 var rm=false;try{[].slice.call(document.styleSheets).forEach(function(sh){try{[].slice.call(sh.cssRules).forEach(function(r){if(r.type===4&&/prefers-reduced-motion/.test(r.conditionText||r.media.mediaText))rm=true})}catch(x){}})}catch(x){}
 var cv=Object.keys(bgC).length+Object.keys(textC).length;
 return{viewport:[innerWidth,innerHeight],scanned:all.length,textElements:textEls,
  fonts:top(fonts,6),offTargetFonts:Object.keys(fonts).filter(function(f){return!/^(Inter|Poppins|JetBrains Mono|ui-monospace|SFMono-Regular|Menlo|monospace)$/.test(f)}),
  fontSizes:top(sizes,6),textUnder12px:tiny,
  colors:{text:top(textC,6),background:top(bgC,6),border:top(bdC,4),distinct:cv,offPaletteUsages:Object.keys(offC).reduce(function(a,k){return a+offC[k]},0),topOffPalette:top(offC,6)},
  radii:top(radii,6),
  buttons:{count:btnH.length,radii:top(btnR,4),heightMin:btnH[0]||0,heightMedian:btnH[Math.floor(btnH.length/2)]||0},
  accessibility:{interactive:interactive.length,withoutAccessibleName:unnamed.length,unnamedExamples:unnamed.slice(0,4).map(cls),smallerThan24px:small.length,imagesWithoutAlt:imgs.length,lowContrastText:lowC,lowContrastExamples:lowEx,contrastSkippedOverImageOrGradient:unk},
  tooltips:{nativeTitleAttr:all.filter(function(e){return e.hasAttribute('title')}).length,customTooltipAttr:all.filter(function(e){return e.matches('[data-tip],[data-tooltip],[data-tippy-content]')}).length,roleTooltip:document.querySelectorAll('[role=tooltip]').length},
  motion:{runningAnimations:document.getAnimations().length,reducedMotionRuleFound:rm}}};
/* ===== END sparrow design audit ===== */
