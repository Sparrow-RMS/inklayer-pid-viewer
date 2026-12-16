/* ===== BEGIN sparrow touch / iPad audit (read-only; run on ANY page, returns a small JSON object) =====
   Usage:  JSON.stringify(window.__sparrowTouchAudit({
             exclude:['.sidebar','.topbar'],                    // optional: parts to leave out
             surface:'.drawing-stage',                          // optional: the pan/zoom drawing surface
             panels:{sidebar:'.sidebar',drawing:'.stage',chat:'.dock'}  // optional: main layout columns
           }))
   Reads the page only. Sends nothing anywhere. Output stays under about 3 KB. */
window.__sparrowTouchAudit=function(opts){
 opts=opts||{};var exclude=opts.exclude||[];
 var cls=function(e){return e.tagName.toLowerCase()+(typeof e.className==='string'&&e.className.trim()?'.'+e.className.trim().split(/\s+/)[0]:'')};
 var skip=function(e){return exclude.some(function(s){try{return e.closest(s)}catch(x){return false}})};
 var vis=function(e){var r=e.getBoundingClientRect();if(!r.width||!r.height)return false;var s=getComputedStyle(e);return s.visibility!=='hidden'&&s.display!=='none'&&+s.opacity!==0};
 var all=[].slice.call(document.body.querySelectorAll('*')).slice(0,4000).filter(function(e){return !skip(e)&&!/^(SCRIPT|STYLE|PATH|G|DEFS|LINE|CIRCLE|RECT|POLYGON)$/i.test(e.tagName)&&vis(e)});
 var W=innerWidth,H=innerHeight,top=function(a,n){return a.slice(0,n)};
 /* 1. Environment */
 var mm=function(q){try{return matchMedia(q).matches}catch(x){return null}};
 var meta=document.querySelector('meta[name=viewport]');var mc=meta?meta.getAttribute('content'):'';
 var env={viewport:[W,H],dpr:devicePixelRatio,orientation:W>=H?'landscape':'portrait',pointerCoarse:mm('(pointer:coarse)'),hoverNone:mm('(hover:none)'),touchPoints:navigator.maxTouchPoints||0,
  viewportMeta:mc||'MISSING',metaBlocksZoom:/user-scalable\s*=\s*(no|0)|maximum-scale\s*=\s*1(\.0)?\b/.test(mc)};
 /* 2. Horizontal overflow and off-screen */
 var scrollsX=function(e){while(e&&e!==document.body){var s=getComputedStyle(e);if(/(auto|scroll|hidden)/.test(s.overflowX)&&e!==document.documentElement)return true;e=e.parentElement}return false};
 var over=all.filter(function(e){var r=e.getBoundingClientRect();return r.right>W+1&&!scrollsX(e.parentElement)}).map(function(e){return cls(e)+' right='+Math.round(e.getBoundingClientRect().right)});
 var clipped=all.filter(function(e){var p=e.parentElement,r=e.getBoundingClientRect();while(p&&p!==document.body){var s=getComputedStyle(p);if(/(hidden|clip)/.test(s.overflowX)){var q=p.getBoundingClientRect();return r.right>q.right+2||r.left<q.left-2}if(/(auto|scroll)/.test(s.overflowX))return false;p=p.parentElement}return false}).map(function(e){return cls(e)+' '+e.textContent.trim().slice(0,18)});
 var overflow={pageScrollsHorizontally:document.documentElement.scrollWidth>W+1,pageScrollWidth:document.documentElement.scrollWidth,elementsPastRightEdge:over.length,examples:top(over,5),cutOffByOverflowHidden:clipped.length,cutOffExamples:top(clipped,5)};
 /* 3. Touch targets (Apple guideline: at least 44 x 44 pt) */
 var inter=all.filter(function(e){return e.matches('button,[role=button],[role=tab],[role=menuitem],a[href],input:not([type=hidden]),select,textarea,summary,[tabindex]:not([tabindex="-1"]),[onclick]')});
 var sz=function(e){var r=e.getBoundingClientRect();return[Math.round(r.width),Math.round(r.height)]};
 var u44=inter.filter(function(e){var s=sz(e);return s[0]<44||s[1]<44}),u32=inter.filter(function(e){var s=sz(e);return s[0]<32||s[1]<32});
 var tight=0,tightEx=[];var small=inter.filter(function(e){var s=sz(e);return s[0]<44||s[1]<44}).slice(0,250);
 for(var i=0;i<small.length;i++)for(var j=i+1;j<small.length;j++){var a=small[i].getBoundingClientRect(),b=small[j].getBoundingClientRect();
  var gx=Math.max(b.left-a.right,a.left-b.right),gy=Math.max(b.top-a.bottom,a.top-b.bottom);if(Math.max(gx,gy)<8&&Math.max(gx,gy)>-1){tight++;if(tightEx.length<3)tightEx.push(cls(small[i])+' / '+cls(small[j]))}}
 var targets={interactive:inter.length,under44:u44.length,under32:u32.length,smallestFew:top(u44.map(function(e){return[cls(e),sz(e).join('x')]}).sort(function(a,b){return parseInt(a[1])*parseInt(a[1].split('x')[1])-parseInt(b[1])*parseInt(b[1].split('x')[1])}),6),
  smallTargetsLessThan8pxApart:tight,tightExamples:tightEx};
 /* 4. Hover dependence */
 var hoverRules=0,guarded=0,reveal=0,revealEx=[],vhRules=0,dvhUse=0,safeArea=0,touchActionRules=0,hoverMediaRules=0,pointerMediaRules=0;
 var walk=function(rules,inGuard){[].slice.call(rules).forEach(function(r){
   if(r.type===4){var c=r.conditionText||r.media.mediaText||'';if(/hover:\s*hover/.test(c))hoverMediaRules++;if(/pointer:\s*(coarse|fine)|hover:\s*none/.test(c))pointerMediaRules++;walk(r.cssRules,inGuard||/hover:\s*hover/.test(c))}
   else if(r.cssRules&&r.type!==7)walk(r.cssRules,inGuard);
   else if(r.type===1){var t=r.cssText;
     if(/:hover/.test(r.selectorText||'')){hoverRules++;if(inGuard)guarded++;else if(/(display|visibility|opacity|transform|pointer-events|max-height|height)\s*:/.test(r.style.cssText)&&/(display|visibility|opacity|transform|max-height)/.test(r.style.cssText)){reveal++;if(revealEx.length<4)revealEx.push(r.selectorText.slice(0,50))}}
     if(/100vh/.test(t))vhRules++;if(/\b\d+(\.\d+)?(dvh|svh|lvh)/.test(t))dvhUse++;if(/env\(\s*safe-area-inset/.test(t))safeArea++;if(/touch-action/.test(t))touchActionRules++}})};
 [].slice.call(document.styleSheets).forEach(function(sh){try{walk(sh.cssRules,false)}catch(x){}});
 var tips={dataTip:all.filter(function(e){return e.matches('[data-tip],[data-tooltip],[data-tippy-content]')}).length,nativeTitle:all.filter(function(e){return e.hasAttribute('title')}).length};
 var hover={cssHoverRules:hoverRules,insideHoverMediaGuard:guarded,hoverMediaQueries:hoverMediaRules,pointerMediaQueries:pointerMediaRules,hoverRulesThatShowOrHideThings:reveal,revealExamples:revealEx,hoverOnlyTooltipsCandidates:tips};
 /* 5. Inputs (iOS Safari zooms the page when a focused field is under 16px) */
 var fields=all.filter(function(e){return e.matches('input:not([type=hidden]):not([type=checkbox]):not([type=radio]),textarea,select,[contenteditable=true]')});
 var smallF=fields.filter(function(e){return parseFloat(getComputedStyle(e).fontSize)<16});
 var inputs={fields:fields.length,fontUnder16px:smallF.length,examples:top(smallF.map(function(e){return cls(e)+' '+getComputedStyle(e).fontSize}),4)};
 /* 6. Viewport units, fixed and sticky, safe area */
 var fx=all.filter(function(e){var p=getComputedStyle(e).position;return p==='fixed'||p==='sticky'});
 var fxBottom=fx.filter(function(e){var r=e.getBoundingClientRect();return r.bottom>H-4&&getComputedStyle(e).position==='fixed'});
 var vp={rulesUsing100vh:vhRules,rulesUsingDvhSvh:dvhUse,rulesUsingSafeAreaInset:safeArea,fixedOrStickyElements:fx.length,fixedTouchingBottomEdge:top(fxBottom.map(cls),4),
  bodyHeightVsViewport:Math.round(document.body.getBoundingClientRect().height)+' vs '+H};
 /* 7. Drawing surface gestures */
 var surf=null;if(opts.surface){var se=document.querySelector(opts.surface);if(se){var chain=[],n=se;while(n&&chain.length<4){chain.push(getComputedStyle(n).touchAction);n=n.parentElement}
   surf={selector:opts.surface,touchActionChain:chain,hasTouchActionNone:chain[0]==='none',userSelect:getComputedStyle(se).userSelect,overscroll:getComputedStyle(se).overscrollBehavior,size:sz(se).join('x')}}else surf='not found'}
 /* 8. Scrolling */
 var sc=all.filter(function(e){var s=getComputedStyle(e);return /(auto|scroll)/.test(s.overflowY+s.overflowX)&&(e.scrollHeight>e.clientHeight+2||e.scrollWidth>e.clientWidth+2)});
 var depth=function(e){var d=0;while(e&&e!==document.body){var s=getComputedStyle(e);if(/(auto|scroll)/.test(s.overflowY+s.overflowX))d++;e=e.parentElement}return d};
 var maxD=sc.reduce(function(m,e){return Math.max(m,depth(e))},0);
 var scroll={scrollableRegions:sc.length,deepestNesting:maxD,examples:top(sc.map(function(e){return cls(e)+' '+e.clientWidth+'x'+e.clientHeight}),4),webkitOverflowScrollingNote:'iOS 13+ ignores it; momentum scrolling is automatic'};
 /* 9. Text size */
 var tx=all.filter(function(e){return [].some.call(e.childNodes,function(n){return n.nodeType===3&&n.textContent.trim()})});
 var fs=tx.map(function(e){return parseFloat(getComputedStyle(e).fontSize)});
 var text={textElements:tx.length,under12px:fs.filter(function(v){return v<12}).length,under14px:fs.filter(function(v){return v<14}).length,smallest:fs.length?Math.min.apply(null,fs):0};
 /* 10. Panel widths (layout budget) */
 var panels=null;if(opts.panels){panels={};Object.keys(opts.panels).forEach(function(k){var e=document.querySelector(opts.panels[k]);if(!e){panels[k]='not found';return}var r=e.getBoundingClientRect(),cs=getComputedStyle(e);panels[k]={w:Math.round(r.width),h:Math.round(r.height),pctOfWidth:Math.round(r.width/W*100),visible:cs.display!=='none'&&r.width>0}});
   var d=panels.drawing;if(d&&d.w!==undefined)panels.drawingWidthOk=d.w>=480}
 /* 11. Things that need a mouse */
 var mouse={contextMenuHandlersAttr:all.filter(function(e){return e.hasAttribute('oncontextmenu')}).length,draggableAttr:all.filter(function(e){return e.getAttribute('draggable')==='true'}).length,clickableNonSemanticElements:all.filter(function(e){return getComputedStyle(e).cursor==='pointer'&&!e.matches('button,a,[role=button],input,select,summary,label,[tabindex]')}).length};
 return {env:env,overflow:overflow,targets:targets,hover:hover,inputs:inputs,viewportUnits:vp,surface:surf,scrolling:scroll,text:text,panels:panels,mouseOnly:mouse};
};
/* ===== END sparrow touch / iPad audit ===== */
