"use strict";
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)], enc=encodeURIComponent;
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let cameras=[], users=[], currentUserId="", maxLive=32, role="viewer", page=0, layout=4, view="live", signature="", storageData=null, playback=null, currentSegment=-1, dragId=null;
let activeCameraMenu=null, focusedCameraId=null, savedWallScroll=0;
const mobileQuery=matchMedia("(max-width:900px)");
const cameraIcon='<svg viewBox="0 0 24 24" fill="none" stroke-width="1.5"><rect x="3" y="6" width="14" height="12" rx="2"/><path d="m17 10 4-3v10l-4-3"/></svg>';
async function api(path,method="GET",data){
 const opt={method,headers:{}};if(method!=="GET"){opt.headers["X-CCTV-Request"]="1";if(data!==undefined){opt.headers["Content-Type"]="application/json";opt.body=JSON.stringify(data)}}
 const r=await fetch("/api"+path,opt);if(r.status===401){location.replace("/login");throw Error("Sesi berakhir");}const j=await r.json();if(!r.ok)throw Error(typeof j.detail==="string"?j.detail:JSON.stringify(j.detail||j));return j;
}
let toastTimer;function toast(message){const t=$("#toast");t.textContent=message;t.style.display="block";clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.style.display="none",4500)}
function status(message){$("#dialog-status").textContent=message}
function modal(title,body){$("#dialog-title").textContent=title;$("#dialog-body").innerHTML=body;status("");if(!$("#dialog").open)$("#dialog").showModal()}
$("#dialog-close").onclick=()=>$("#dialog").close();
$("#dialog").addEventListener("close",()=>{if(!$("#dialog").open)$("#dialog-body").replaceChildren()});
function bind(selector,fn){const el=$(selector);if(el)el.onclick=fn}
function action(fn){return async e=>{const b=e?.currentTarget;if(b)b.disabled=true;try{await fn(e)}catch(err){if($("#dialog").open)status(err.message);else toast(err.message)}finally{if(b)b.disabled=false}}}
function formData(f){return Object.fromEntries(new FormData(f))}
const layouts=CCTVResponsive.layouts;
$("#layout").innerHTML=layouts.map(n=>'<option value="'+n+'">'+n+' View</option>').join("");$("#layout").value=layout;
$("#layout").onchange=e=>{exitFocus(false);layout=Number(e.target.value);page=0;renderWall(true)};
$("#prev").onclick=()=>{exitFocus(false);page=Math.max(0,page-1);renderWall(true)};
$("#next").onclick=()=>{exitFocus(false);page=Math.min(Math.max(0,Math.ceil(cameras.length/layout)-1),page+1);renderWall(true)};
function setImmersive(on){
 document.body.classList.toggle("app-immersive",on);
 const b=$("#full");b.setAttribute("aria-pressed",String(on||!!document.fullscreenElement));
 b.title=on?"Keluar layar luas":"Fullscreen";b.setAttribute("aria-label",b.title);
 closeCameraMenu();applyWallLayout();
}
$("#full").onclick=async()=>{
 if(document.fullscreenElement){await document.exitFullscreen().catch(e=>toast(e.message));return}
 if(document.body.classList.contains("app-immersive")){setImmersive(false);return}
 try{if(document.documentElement.requestFullscreen){await document.documentElement.requestFullscreen();return}}catch(e){/* iOS/embedded browsers may reject native fullscreen */}
 setImmersive(true);
};
function setToolsHidden(hidden){
 const controls=$("#live-controls"),button=$("#hide-tools");
 controls.classList.toggle("actions-hidden",hidden);
 button.setAttribute("aria-expanded",String(!hidden));
 button.setAttribute("aria-label",hidden?"Tampilkan menu kamera":"Sembunyikan menu kamera");
 button.title=hidden?"Tampilkan menu kamera":"Sembunyikan menu kamera";
}
setToolsHidden(mobileQuery.matches);
$("#hide-tools").onclick=()=>{setToolsHidden(!$("#live-controls").classList.contains("actions-hidden"));closeCameraMenu();closeAccountMenu()};
document.addEventListener("click",e=>{
 if(mobileQuery.matches&&!e.target.closest("#live-actions")&&!e.target.closest("#hide-tools"))setToolsHidden(true);
});
function exitFocus(restoreScroll=true){
 if(!focusedCameraId)return;
 focusedCameraId=null;
 const wall=$("#wall");
 wall.classList.remove("camera-focused");wall.querySelectorAll(".focused-tile").forEach(t=>t.classList.remove("focused-tile"));
 $("#focus-exit").classList.add("hidden");document.body.classList.remove("focus-active");
 applyWallLayout();if(restoreScroll)wall.scrollTop=savedWallScroll;
}
function focusCamera(cid,scroll=null){
 const wall=$("#wall"),tile=$(".tile[data-id='"+CSS.escape(cid)+"']");
 if(!tile)return;
 if(tile.classList.contains("limited")){if(focusedCameraId)exitFocus(false);toast("Live limit — pilih layout lebih kecil atau halaman lain.");return}
 closeCameraMenu();setToolsHidden(true);
 if(!focusedCameraId)savedWallScroll=scroll??wall.scrollTop;
 focusedCameraId=cid;wall.classList.add("camera-focused");document.body.classList.add("focus-active");
 wall.querySelectorAll(".tile").forEach(t=>t.classList.toggle("focused-tile",t===tile));
 $("#focus-exit").classList.remove("hidden");wall.scrollTop=0;applyWallLayout();
}
$("#focus-exit").onclick=()=>exitFocus();
function applyWallLayout(){
 const wall=$("#wall"),plan=CCTVResponsive.gridPlan(layout,document.documentElement.clientWidth,window.innerHeight);
 wall.classList.toggle("mobile-grid",plan.mobile);wall.classList.toggle("compact-landscape",plan.compactLandscape);
 wall.classList.toggle("mosaic",plan.mosaic&&!focusedCameraId);
 wall.dataset.layout=String(layout);wall.dataset.columns=String(focusedCameraId?1:plan.cols);
 wall.style.gridTemplateColumns="repeat("+(focusedCameraId?1:plan.cols)+",minmax(0,1fr))";
 wall.style.gridAutoRows=focusedCameraId?"minmax(0,1fr)":plan.rows;
}
function clearWall(){closeCameraMenu();for(const img of $$("#wall img"))if(img.dataset.objectUrl)URL.revokeObjectURL(img.dataset.objectUrl);$("#wall").replaceChildren()}
let resizeTimer;
function syncViewport(){
 const vv=window.visualViewport;
 document.documentElement.style.setProperty("--vv-height",(vv?.height||window.innerHeight)+"px");
 document.documentElement.style.setProperty("--vv-top",(vv?.offsetTop||0)+"px");
}
function viewportChanged(){syncViewport();clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{applyWallLayout();positionCameraMenu()},80)}
window.addEventListener("resize",viewportChanged);
window.visualViewport?.addEventListener("resize",viewportChanged);
window.visualViewport?.addEventListener("scroll",syncViewport);
mobileQuery.addEventListener?.("change",()=>{setToolsHidden(mobileQuery.matches);closeCameraMenu();applyWallLayout()});
syncViewport();
function switchView(name){if((name==="devices"||name==="users")&&role!=="admin")return;if(name!=="live"){exitFocus(false);if(document.body.classList.contains("app-immersive"))setImmersive(false)}view=name;document.body.classList.toggle("live-active",name==="live");$("#live-controls").classList.toggle("hidden",name!=="live");$("#summary").classList.toggle("hidden",name!=="live");$$(".view").forEach(v=>v.classList.toggle("hidden",v.id!==name));$$("nav button").forEach(b=>{const selected=b.dataset.view===name;b.classList.toggle("active",selected);if(selected)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current")});if(name!=="live")clearWall();else renderWall();if(name!=="playback"){const p=$("#player");p.pause();p.removeAttribute("src");p.load()}if(name==="playback")loadPlaybackCameras();if(name==="storage")refreshStorage();if(name==="devices")renderDevices();if(name==="users")refreshUsers()}
$$("nav button").forEach(b=>b.onclick=()=>switchView(b.dataset.view));
function updateTile(c){
 const tile=$(".tile[data-id='"+CSS.escape(c.id)+"']");if(!tile)return;const st=tile.querySelector(".status");st.textContent=c.recording==="REC"?"● REC":c.recording==="Storage offline"?"HDD offline":c.recording==="Queued"?"REC queued":c.live;st.className="status "+(c.recording==="REC"?"rec":c.live==="Online"?"online":"");const o=tile.querySelector(".offline-tag");o.hidden=c.live==="Online"&&!tile.classList.contains("limited");o.textContent=tile.classList.contains("limited")?"Live limit — gunakan layout lebih kecil":c.live==="Online"?"":c.live;
}
function renderWall(resetScroll=false){
 const wall=$("#wall"),previousFocus=focusedCameraId,previousScroll=savedWallScroll,scrollTop=resetScroll?0:wall.scrollTop;clearWall();page=CCTVResponsive.clampPage(page,cameras.length,layout);$("#page").textContent=(page+1)+"/"+Math.max(1,Math.ceil(cameras.length/layout));$("#prev").disabled=page===0;$("#next").disabled=page>=Math.max(0,Math.ceil(cameras.length/layout)-1);
 applyWallLayout();
 for(let i=0;i<layout;i++){const c=cameras[page*layout+i];const tile=document.createElement("article");tile.className="tile";tile.style.padding="0";tile.style.borderRadius="0";if(!c){tile.innerHTML='<div class="tile-head"><span class="ch">'+(page*layout+i+1)+'</span><strong>Empty channel</strong></div><div class="feed"><div class="placeholder">'+cameraIcon+'<span>Slot kosong</span></div></div>';if(role==="admin")tile.ondblclick=()=>cameraDialog();wall.append(tile);continue}
 tile.dataset.id=c.id;tile.draggable=role==="admin"&&!matchMedia("(pointer:coarse)").matches;
 tile.innerHTML='<div class="tile-head"><span class="ch">'+String(c.position).padStart(2,"0")+'</span><strong title="'+esc(c.name)+'">'+esc(c.name)+'</strong><span class="status"></span><button class="camera-menu-toggle" type="button" title="Camera actions" aria-label="Camera actions" aria-haspopup="menu" aria-expanded="false">⋮</button></div><div class="feed"><div class="placeholder">'+cameraIcon+'<span>Connecting...</span></div><img alt="" draggable="false"><span class="offline-tag">Connecting</span><button class="camera-expand" type="button" title="Perbesar kamera" aria-label="Perbesar kamera"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5"/></svg></button></div>';
 const img=tile.querySelector("img");if(i<maxLive)img.dataset.camera=c.id;else tile.classList.add("limited");wall.append(tile);updateTile(c);
 tile.querySelector(".camera-menu-toggle").onclick=e=>{e.stopPropagation();tileMenu(tile,c.id)};tile.querySelector(".camera-expand").onclick=e=>{e.stopPropagation();if(focusedCameraId===c.id)exitFocus();else focusCamera(c.id)};tile.oncontextmenu=e=>{e.preventDefault();tileMenu(tile,c.id)};tile.ondblclick=async e=>{if(e.target.closest("button"))return;if(focusedCameraId===c.id){exitFocus();return}if(mobileQuery.matches){focusCamera(c.id);return}if(document.fullscreenElement){await document.exitFullscreen().catch(()=>{});return}try{if(tile.requestFullscreen){await tile.requestFullscreen();return}}catch(e){/* fallback */}focusCamera(c.id)};
 tile.ondragstart=e=>{dragId=c.id;e.dataTransfer.setData("text/plain",c.id)};tile.ondragover=e=>{if(role==="admin"){e.preventDefault();tile.classList.add("dragover")}};tile.ondragleave=()=>tile.classList.remove("dragover");tile.ondrop=action(async e=>{e.preventDefault();tile.classList.remove("dragover");if(!dragId||dragId===c.id)return;const ids=cameras.map(x=>x.id),a=ids.indexOf(dragId),b=ids.indexOf(c.id);if(a<0||b<0)return;[ids[a],ids[b]]=[ids[b],ids[a]];await api("/reorder","POST",{ids});await refresh()});
 }
 if(previousFocus&&$(".tile[data-id='"+CSS.escape(previousFocus)+"']"))focusCamera(previousFocus,previousScroll);else if(previousFocus)exitFocus(false);else wall.scrollTop=scrollTop;
}
// Render context menus in a viewport overlay, not inside overflow:hidden camera tiles.
function closeCameraMenu(restoreFocus=false){
 if(!activeCameraMenu)return;
 const {menu,anchor}=activeCameraMenu;activeCameraMenu=null;
 menu.remove();anchor.setAttribute("aria-expanded","false");
 if(restoreFocus&&anchor.isConnected)anchor.focus({preventScroll:true});
}
function positionCameraMenu(){
 if(!activeCameraMenu)return;
 const {menu,anchor}=activeCameraMenu;
 if(!anchor.isConnected){closeCameraMenu();return}
 const viewport={width:document.documentElement.clientWidth,height:document.documentElement.clientHeight};
 const bottomSheet=mobileQuery.matches&&viewport.height>viewport.width;
 menu.classList.toggle("mobile-sheet",bottomSheet);
 const rect=anchor.getBoundingClientRect();
 if(rect.bottom<0||rect.top>viewport.height||rect.right<0||rect.left>viewport.width){closeCameraMenu();return}
 if(bottomSheet){
  const nav=$("#nav"),navHeight=getComputedStyle(nav).display==="none"||document.body.classList.contains("app-immersive")?0:nav.getBoundingClientRect().height;
  menu.style.left=Math.max(8,(viewport.width-Math.min(560,viewport.width-16))/2)+"px";menu.style.top="auto";menu.style.bottom=(navHeight+8)+"px";
  menu.style.maxHeight=Math.max(80,viewport.height-navHeight-20)+"px";
  menu.style.maxWidth=Math.max(1,viewport.width-16)+"px";return;
 }
 menu.style.bottom="auto";
 menu.style.maxHeight=Math.max(1,viewport.height-16)+"px";
 menu.style.maxWidth=Math.max(1,viewport.width-16)+"px";
 const measured=menu.getBoundingClientRect();
 const p=CCTVMenuPlacement.place(rect,{width:measured.width,height:measured.height},viewport);
 menu.style.left=p.left+"px";menu.style.top=p.top+"px";
}
function tileMenu(tile,cid){
 const anchor=tile.querySelector(".camera-menu-toggle");if(!anchor)return;
 const same=activeCameraMenu?.anchor===anchor;closeCameraMenu();closeAccountMenu();if(same)return;
 const c=cameras.find(x=>x.id===cid);if(!c)return;
 const menu=document.createElement("div");menu.className="tile-menu";menu.setAttribute("role","menu");menu.setAttribute("aria-label",c.name+" camera actions");
 const heading=document.createElement("div");heading.className="camera-menu-heading";const headingText=document.createElement("span");headingText.textContent=String(c.position).padStart(2,"0")+" · "+c.name;heading.append(headingText);
 const dismiss=document.createElement("button");dismiss.type="button";dismiss.className="menu-dismiss";dismiss.textContent="×";dismiss.setAttribute("aria-label","Tutup menu kamera");dismiss.onclick=()=>closeCameraMenu(true);heading.append(dismiss);menu.append(heading);
 const icons={
  edit:'<path d="m4 16 12-12 4 4L8 20H4zM14 6l4 4"/>',
  snapshot:'<rect x="3" y="6" width="18" height="14" rx="2"/><circle cx="12" cy="13" r="4"/><path d="m7 6 2-3h6l2 3"/>',
  playback:'<circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/>',
  record:'<circle cx="12" cy="12" r="7"/>',
  stop:'<rect x="6" y="6" width="12" height="12" rx="1"/>',
  schedule:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/>',
  ptz:'<path d="M12 3v18M3 12h18m-12-6 3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3m12-6 3 3-3 3"/>',
  reconnect:'<path d="M20 11a8 8 0 1 0-2 6M20 4v7h-7"/>'
 };
 const actions=[];
 // Editing is the first action for admins, so it is always directly accessible.
 if(role==="admin")actions.push(["edit","Edit camera",()=>cameraDialog(cid)]);
 actions.push(["snapshot","Snapshot",async()=>{
  const r=await fetch("/api/snapshot/"+enc(cid));if(!r.ok)throw Error("Snapshot belum tersedia");
  const u=URL.createObjectURL(await r.blob()),a=document.createElement("a");a.href=u;a.download="cctv-snapshot.jpg";a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)
 }],["playback","Playback",async()=>{switchView("playback");await loadPlaybackCameras(cid)}]);
 if(role==="admin")actions.push(
  [c.recording==="Stopped"?"record":"stop",c.recording==="Stopped"?"Start recording":"Stop recording",async()=>{await api("/record/"+enc(cid),"POST",{action:c.recording==="Stopped"?"start":"stop"});toast(c.recording==="Stopped"?"Perintah recording disimpan. Jika HDD offline, recording menunggu pemulihan.":"Recording dihentikan; permintaan otomatis dibatalkan.");await refresh()}],
  ["schedule","Recording schedule",()=>scheduleDialog(cid)],
  ["ptz","PTZ / Presets",()=>ptzDialog(cid)],
  ["reconnect","Reconnect",async()=>{await api("/reconnect/"+enc(cid),"POST",{});renderWall()}]
 );
 const buttons=[];
 for(const [icon,label,fn] of actions){
  const b=document.createElement("button");b.type="button";b.setAttribute("role","menuitem");
  b.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[icon]+'</svg><span></span>';
  b.querySelector("span").textContent=label;
  b.onclick=action(async()=>{closeCameraMenu(true);await fn()});menu.append(b);buttons.push(b);
 }
 // An element in fullscreen creates the top layer; mount there if applicable.
 const fs=document.fullscreenElement,host=fs&&fs!==document.documentElement&&fs.contains(anchor)?fs:document.body;
 host.append(menu);activeCameraMenu={menu,anchor};anchor.setAttribute("aria-expanded","true");
 positionCameraMenu();buttons[0]?.focus({preventScroll:true});
 menu.addEventListener("keydown",e=>{
  const i=buttons.indexOf(document.activeElement);let next;
  if(e.key==="ArrowDown")next=(i+1)%buttons.length;
  else if(e.key==="ArrowUp")next=(i+buttons.length-1)%buttons.length;
  else if(e.key==="Home")next=0;else if(e.key==="End")next=buttons.length-1;
  else if(e.key==="Escape"){e.preventDefault();e.stopPropagation();closeCameraMenu(true);return}
  else if(e.key==="Tab"){closeCameraMenu(true);return}
  else return;
  e.preventDefault();buttons[next].focus();
 });
}
document.addEventListener("click",e=>{if(!e.target.closest(".tile-menu")&&!e.target.closest(".camera-menu-toggle"))closeCameraMenu()});
document.addEventListener("keydown",e=>{if(e.key==="Escape")closeCameraMenu(true)});
window.addEventListener("resize",positionCameraMenu);
document.addEventListener("scroll",e=>{if(activeCameraMenu&&!activeCameraMenu.menu.contains(e.target))positionCameraMenu()},true);
document.addEventListener("fullscreenchange",()=>{closeCameraMenu();const b=$("#full");b.setAttribute("aria-pressed",String(!!document.fullscreenElement));b.title=document.fullscreenElement?"Keluar fullscreen":"Fullscreen";b.setAttribute("aria-label",b.title)});
function renderDevices(){$("#devices-list").innerHTML=cameras.map(c=>'<tr><td data-label="Channel">'+c.position+'</td><td data-label="Camera">'+esc(c.name)+'</td><td data-label="Live">'+esc(c.live)+'</td><td data-label="Recording">'+esc(c.recording)+(c.record_error?'<div class="warn">'+esc(c.record_error)+'</div>':'')+'</td><td data-label="Schedule">'+(c.schedule?"Active":"Off")+'</td><td data-label="Action" class="device-actions"><button data-act="edit" data-id="'+esc(c.id)+'">Edit</button><button data-act="schedule" data-id="'+esc(c.id)+'">Schedule</button><button data-act="ptz" data-id="'+esc(c.id)+'">PTZ</button><button data-act="remove" class="danger" data-id="'+esc(c.id)+'">Delete</button></td></tr>').join("")||'<tr><td colspan="6" class="muted">Belum ada kamera. Klik Add Camera atau ONVIF Scan.</td></tr>';$$("#devices-list button").forEach(b=>b.onclick=action(async()=>{const id=b.dataset.id;switch(b.dataset.act){case"edit":return cameraDialog(id);case"schedule":return scheduleDialog(id);case"ptz":return ptzDialog(id);case"remove":if(confirm("Hapus kamera dari konfigurasi? Rekaman lama tetap disimpan.")){await api("/cameras/"+enc(id),"DELETE");await refresh()}}}))}
function input(name,label,c={},type="text"){return '<label>'+esc(label)+'<input name="'+name+'" type="'+type+'" value="'+esc(c[name]||"")+'" '+(type==="password"?'autocomplete="new-password"':'')+'></label>'}
async function cameraDialog(cid=null,seed={}){const c=cid?await api("/cameras/"+enc(cid)):seed;
 modal(cid?"Edit camera":"Add network camera",'<form id="camera-form">'+input("name","Camera name",c)+
 '<div class="pair">'+input("username","Username",c)+input("password","Password",c,"password")+'</div>'+input("url","Live URL (RTSP / HTTP)",c)+input("record_url","Record URL (kosong = gunakan Live URL)",c)+
 '<div class="tools"><button type="button" id="copy-live">Copy live</button><button type="button" id="test-live">Test live</button><button type="button" id="test-record">Test record</button></div>'+
 '<details '+(seed.onvif_url?"open":"")+'><summary>ONVIF / Advanced</summary>'+input("onvif_url","ONVIF URL",c)+'<div class="pair">'+input("onvif_host","ONVIF host",c)+input("onvif_port","ONVIF port (kosong = auto)",c)+'</div><div class="pair">'+input("onvif_username","ONVIF username",c)+input("onvif_password","ONVIF password",c,"password")+'</div><div class="tools"><button type="button" id="onvif-test">Test ONVIF</button><button type="button" id="onvif-live">Get Live URL</button><button type="button" id="onvif-record">Get Record URL</button></div></details><div class="dialog-actions"><button type="submit" class="primary">Save Camera</button></div></form>');
 const f=$("#camera-form");bind("#copy-live",()=>f.elements.record_url.value=f.elements.url.value);
 for(const [id,record] of [["#test-live",false],["#test-record",true]])bind(id,action(async()=>{status("Testing connection...");const r=await api("/test","POST",{...formData(f),record});status(r.detail)}));
 for(const [id,a] of [["#onvif-test","test"],["#onvif-live","live"],["#onvif-record","record"]])bind(id,action(async()=>{status("Connecting ONVIF...");const r=await api("/onvif","POST",{...formData(f),action:a});if(r.url){f.elements[a==="live"?"url":"record_url"].value=r.url;status("Stream URL retrieved")}else status([r.manufacturer,r.model,"Firmware "+r.firmware,r.profiles+" profiles",r.ptz+" PTZ profiles"].join(" · "))}));
 f.onsubmit=async e=>{e.preventDefault();try{await api("/cameras"+(cid?"/"+enc(cid):""),cid?"PUT":"POST",formData(f));$("#dialog").close();await refresh();toast("Camera saved")}catch(err){status(err.message)}}
}
async function scanDialog(){modal("ONVIF Auto Discovery","<p>Scanning LAN, tunggu beberapa detik...</p>");const rows=await api("/discover","POST",{});$("#dialog-body").innerHTML=rows.length?rows.map((r,i)=>'<div class="scan-row"><div><strong>'+esc(r.host)+'</strong><div class="muted">'+esc(r.url)+'</div></div><button data-i="'+i+'" '+(!r.new?"disabled":"")+'>'+(r.new?"Add camera":"Registered")+'</button></div>').join(""):"<p>Tidak ada perangkat ditemukan. Pastikan kamera mendukung ONVIF dan berada pada jaringan yang sama. Kamera tetap dapat ditambah manual.</p>";$$(".scan-row button").forEach(b=>b.onclick=()=>{const r=rows[Number(b.dataset.i)];cameraDialog(null,{name:r.host,onvif_url:r.url,onvif_host:r.host})})}
async function scheduleDialog(id){const s=await api("/schedule/"+enc(id));modal("Recording Schedule",'<form id="schedule-form"><div class="pair">'+input("start","Start",s,"time")+input("end","End",s,"time")+'</div><p class="muted">Start = End berarti 24 jam. Jadwal lintas tengah malam didukung.</p>'+input("folder","Storage folder",s)+'<label class="check"><input type="checkbox" name="enabled" '+(s.enabled?"checked":"")+'> Enable daily schedule</label><button type="submit" class="primary">Save schedule</button></form>');$("#schedule-form").onsubmit=async e=>{e.preventDefault();const f=e.target;try{await api("/schedule/"+enc(id),"PUT",{...formData(f),enabled:f.elements.enabled.checked});$("#dialog").close();await refresh();toast("Jadwal tersimpan")}catch(err){status(err.message)}}}
async function ptzDialog(id){modal("PTZ Control",'<div class="ptz"><span></span><button data-m="0,.3,0">↑</button><span></span><button data-m="-.3,0,0">←</button><button id="ptz-stop">■</button><button data-m=".3,0,0">→</button><span></span><button data-m="0,-.3,0">↓</button><span></span></div><div class="tools"><button data-m="0,0,.3">Zoom +</button><button data-m="0,0,-.3">Zoom −</button><button id="preset-refresh">Connect / Refresh presets</button></div><label>Preset<select id="presets"><option>Connect first</option></select></label><div class="tools"><button id="preset-goto">Go to preset</button><input id="preset-name" placeholder="Preset name"><button id="preset-save">Save preset</button></div>');
 const send=async data=>{status("Working...");const r=await api("/ptz/"+enc(id),"POST",data);status("OK");return r};
 const list=async()=>{const r=await send({action:"presets"});$("#presets").innerHTML=r.map(p=>'<option value="'+esc(p.token)+'">'+esc(p.name)+'</option>').join("")||'<option value="">No presets</option>'};$$("[data-m]").forEach(b=>b.onclick=action(async()=>{const [x,y,z]=b.dataset.m.split(",").map(Number);await send({action:"move",x,y,z})}));bind("#ptz-stop",action(()=>send({action:"stop"})));bind("#preset-refresh",action(list));bind("#preset-goto",action(()=>send({action:"goto",token:$("#presets").value})));bind("#preset-save",action(async()=>{if(!$("#preset-name").value.trim())throw Error("Masukkan nama preset");await send({action:"save",name:$("#preset-name").value});await list()}));
}
for(const id of ["#add","#dev-add"])bind(id,action(()=>{if(mobileQuery.matches)setToolsHidden(true);return cameraDialog()}));for(const id of ["#scan","#dev-scan"])bind(id,action(()=>{if(mobileQuery.matches)setToolsHidden(true);return scanDialog()}));
bind("#reconnect",action(async()=>{if(mobileQuery.matches)setToolsHidden(true);await Promise.all(cameras.slice(page*layout,(page+1)*layout).map(c=>api("/reconnect/"+enc(c.id),"POST",{})));renderWall()}));
function localDate(){const d=new Date();return d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0")}
$("#pb-date").value=localDate();
async function loadPlaybackCameras(cid){try{const rows=await api("/playback-cameras");const select=$("#pb-camera");const old=cid||select.value;select.innerHTML=rows.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join("");if(rows.some(c=>c.id===old))select.value=old;await searchPlayback()}catch(e){toast(e.message)}}
function hhmm(t){return new Date(t*1000).toLocaleTimeString("id-ID",{hour:"2-digit",minute:"2-digit",second:"2-digit"})}
async function searchPlayback(){const cid=$("#pb-camera").value;if(!cid)return;const d=$("#pb-date").value;if(!d)return;
 const p=$("#player");p.pause();p.removeAttribute("src");p.load();playback=await api("/segments?cid="+enc(cid)+"&date="+enc(d));currentSegment=-1;renderTimeline()}
function renderTimeline(){const rows=playback.rows,total=playback.end-playback.start;$("#pb-info").textContent=rows.length+" segmen";$("#timeline").innerHTML=rows.map((r,i)=>'<button class="segment-bar '+(r.available?"":"missing")+'" style="left:'+Math.max(0,(r.start-playback.start)/total*100)+'%;width:'+Math.max(0,(Math.min(playback.end,r.end)-Math.max(playback.start,r.start))/total*100)+'%" data-i="'+i+'" title="'+esc(hhmm(r.start)+"–"+hhmm(r.end))+'"></button>').join("");
 $("#segments").innerHTML=rows.map((r,i)=>'<div class="segment-row"><span>'+hhmm(r.start)+" – "+hhmm(r.end)+'</span><span class="filename">'+esc(r.name)+'</span><span>'+esc(r.mode)+'</span><button data-play="'+i+'" '+(!r.available?"disabled":"")+'>'+(r.available?"Play":"Missing")+'</button>'+(r.available?'<a href="/api/download/'+r.id+'">Download</a>':"")+'</div>').join("")||'<p class="muted">Tidak ada rekaman pada tanggal ini.</p>';
 $$("#segments [data-play]").forEach(b=>b.onclick=()=>playSegment(Number(b.dataset.play)));$("#timeline").onclick=e=>{const rect=e.currentTarget.getBoundingClientRect();const t=playback.start+(e.clientX-rect.left)/rect.width*total;const i=rows.findIndex(r=>r.available&&r.start<=t&&t<r.end);if(i>=0)playSegment(i,t-rows[i].start);else toast("Tidak ada rekaman pada waktu ini")};
}
function playSegment(i,offset=0){const r=playback.rows[i];if(!r?.available)return;currentSegment=i;const p=$("#player");p.src="/api/play/"+r.id+"?offset="+Math.max(0,offset);p.play().catch(()=>{});$("#pb-info").textContent=hhmm(r.start+offset)+" · "+r.name;$$(".segment-bar").forEach((b,j)=>b.classList.toggle("active",j===i))}
$("#player").onended=()=>{if($("#auto-next").checked&&playback){const i=playback.rows.findIndex((r,j)=>j>currentSegment&&r.available);if(i>=0)playSegment(i)}};
$("#player").onerror=()=>{if($("#player").getAttribute("src"))toast("Playback gagal. Coba segmen lain atau Download file asli.")};
bind("#pb-search",action(searchPlayback));$("#pb-camera").onchange=action(searchPlayback);$("#pb-date").onchange=action(searchPlayback);
const fmt=n=>n>=1e12?(n/1e12).toFixed(2)+" TB":(n/1e9).toFixed(2)+" GB";
function estimate(){if(!storageData)return;const f=$("#storage-form");const n=Number(f.elements.channels.value),b=Number(f.elements.bitrate.value),t=Number(f.elements.threshold.value);const days=storageData.total*t/100/(n*b*1000/8*86400);$("#estimate").textContent=f.elements.codec.value==="copy"?"Bitrate sumber":Number.isFinite(days)&&days>0?days.toFixed(1)+" hari":"—";$("#estimate-note").textContent=n+" kamera 24/7 · "+b+" kbps/kamera · sebelum threshold "+t+"%. Estimasi teoretis, belum termasuk overhead dan penggunaan disk lainnya."}
async function refreshStorage(keepForm=false){try{
 storageData=await api("/storage");const s=storageData,f=$("#storage-form");
 $("#capacity").textContent=s.total?fmt(s.total):"—";
 $("#used").textContent=s.total?fmt(s.used):"—";
 $("#free").textContent=s.total?fmt(s.free):"—";
 $("#seg-count").textContent=s.segments;
 $("#mount-state").textContent=s.ready?"READY · Read/write OK":s.probe_stale?"PROBE TIMEOUT":s.mounted?"TERDETEKSI · Tidak siap":"BELUM TERVERIFIKASI";
 $("#mount-state").className=s.ready?"storage-ok":"storage-bad";
 $("#mount-path").textContent=s.mountpoint||"/recordings";
 $("#mount-filesystem").textContent=s.filesystem?[s.filesystem,s.source||s.device].filter(Boolean).join(" · "):"—";
 $("#mount-mode").textContent=s.mode==="auto-mounted"?"Auto detected":s.mode==="legacy-marker"?"Provisioned / marker":"—";
 const pct=s.total?s.used/s.total*100:0;
 $("#usage").style.width=pct+"%";$("#usage").style.background=pct>=s.config.threshold?"var(--amber)":"var(--cyan)";
 $("#usage-label").textContent=s.total?pct.toFixed(1)+"% digunakan":"Kapasitas belum terverifikasi";
 $("#storage-alert").textContent=[s.error,s.cleanup_warning].filter(Boolean).join(" · ");
 const fmtTime=t=>t?new Date(t*1000).toLocaleString("id-ID"):"—";
 $("#storage-watch-summary").textContent="Storage monitor 15 detik · Terakhir cek: "+fmtTime(s.checked_at)+" · Terakhir siap: "+fmtTime(s.last_ready)+" · Pemulihan sesi: "+(s.recoveries||0)+(s.outage_since?" · Gangguan sejak "+fmtTime(s.outage_since):"");
 $("#deleted-count").textContent="Segmen terhapus sesi ini: "+s.deleted;
 if(keepForm!==true)for(const [k,v] of Object.entries(s.config))if(f.elements[k]){if(k==="enabled")f.elements[k].checked=!!v;else f.elements[k].value=v}
 f.querySelectorAll("input,select").forEach(e=>e.disabled=role!=="admin");estimate()
 }catch(e){toast(e.message)}}
$("#storage-form").oninput=estimate;bind("#storage-refresh",refreshStorage);bind("#storage-test",action(async()=>{const r=await api("/storage/test","POST",{folder:$("#storage-form").elements.folder.value});toast(r.detail);await refreshStorage()}));$("#storage-form").onsubmit=async e=>{e.preventDefault();const f=e.target;try{if(f.elements.enabled.checked&&!confirm("Aktifkan overwrite otomatis? Rekaman tertua yang terindeks dapat dihapus permanen."))return;await api("/storage","PUT",{...formData(f),enabled:f.elements.enabled.checked});toast("Storage policy saved");await refreshStorage()}catch(err){toast(err.message)}};
async function refresh(){try{const s=await api("/status");role=s.role;maxLive=s.max_live;document.body.classList.toggle("viewer",role!=="admin");$("#role").textContent=role;$("#current-user").textContent=s.username;currentUserId=s.user_id;$("#clock").textContent=s.time.replace("T"," ");$("#server-status").textContent="Server online · "+s.cameras.length+"/128 channel";$("#summary").textContent=s.cameras.length+" configured · "+s.cameras.filter(c=>c.live==="Online").length+" online · "+s.cameras.filter(c=>c.recording==="REC").length+" recording · Live limit "+s.max_live;$("#warning").textContent=s.storage_warning||"";cameras=s.cameras;const sig=cameras.map(c=>c.id+":"+c.name).join("|")+"|"+role+"|"+maxLive;if(view==="live"){if(sig!==signature||!$("#wall").children.length){signature=sig;renderWall()}else cameras.forEach(updateTile)}if(view==="devices")renderDevices()}catch(e){$("#server-status").textContent="Connection lost";$("#warning").textContent=e.message}}
// User management and account settings.
function closeAccountMenu(){
 $("#account-menu").classList.add("hidden");$("#account-toggle").setAttribute("aria-expanded","false")
}
$("#account-toggle").onclick=e=>{
 e.stopPropagation();closeCameraMenu();const menu=$("#account-menu");const open=menu.classList.toggle("hidden")===false;
 $("#account-toggle").setAttribute("aria-expanded",String(open))
};
document.addEventListener("click",e=>{if(!e.target.closest(".account-wrap"))closeAccountMenu()});
document.addEventListener("keydown",e=>{if(e.key==="Escape")closeAccountMenu()});
function passFields(current=false){
 return (current?'<label>Password lama<input name="current_password" type="password" autocomplete="current-password" required maxlength="1024"></label>':"")+
 '<label>Password baru<input name="password" type="password" autocomplete="new-password" minlength="12" maxlength="128" required placeholder="Minimal 12 karakter"></label>'+
 '<label>Konfirmasi password<input name="confirm_password" type="password" autocomplete="new-password" minlength="12" maxlength="128" required></label>'+
 '<label class="check"><input id="show-passwords" type="checkbox"> Tampilkan password</label>';
}
function passwordVisibility(f){
 f.querySelector("#show-passwords").onchange=e=>{
  for(const field of ["current_password","password","confirm_password"]){if(f.elements[field])f.elements[field].type=e.target.checked?"text":"password"}
 };
}
function roleField(value="viewer"){
 return '<label>Role<select name="role"><option value="viewer" '+(value==="viewer"?"selected":"")+'>Viewer</option><option value="admin" '+(value==="admin"?"selected":"")+'>Administrator</option></select></label>';
}
function submitUserForm(f,handler){
 f.onsubmit=async e=>{
  e.preventDefault();const button=f.querySelector('button[type="submit"]');button.disabled=true;status("Menyimpan...");
  try{const d=formData(f);if("password" in d&&d.password!==d.confirm_password)throw Error("Konfirmasi password tidak sama.");await handler(d)}
  catch(err){status(err.message)}finally{button.disabled=false}
 }
}
function changePassword(){
 closeAccountMenu();
 modal("Change Password",'<form id="password-form"><p class="muted">Akun Anda: '+esc($("#current-user").textContent)+'</p>'+passFields(true)+'<p class="muted">Setelah tersimpan, login kembali menggunakan password baru. Sesi lain akun ini juga dihentikan.</p><div class="dialog-actions"><button type="submit" class="primary">Save Password</button></div></form>');
 const f=$("#password-form");passwordVisibility(f);
 submitUserForm(f,async d=>{await api("/password","POST",d);location.replace("/login?changed=1")})
}
bind("#change-password",changePassword);
bind("#logout",action(async()=>{await api("/logout","POST",{});location.replace("/login")}));
function userRow(u){
 const own=u.id===currentUserId;
 const tag=u.role==="admin"?"Administrator":"Viewer";
 const date=u.updated_at?new Date(u.updated_at).toLocaleString("id-ID"):"—";
 return '<tr><td data-label="Username"><strong>'+esc(u.username)+'</strong>'+(own?' <span class="muted">(Anda)</span>':'')+'</td><td data-label="Role"><span class="pill '+(u.role==="viewer"?"viewer-pill":"")+'">'+tag+'</span></td><td data-label="Status"><span class="account-state '+(u.enabled?"enabled":"disabled")+'"><i></i>'+(u.enabled?"Active":"Disabled")+'</span></td><td data-label="Updated">'+esc(date)+'</td><td data-label="Action" class="user-actions">'+
 (own?'<button data-act="own">Change Password</button>':'<button data-act="edit">Edit</button><button data-act="reset">Reset Password</button><button data-act="delete" class="danger">Delete</button>')+'</td></tr>';
}
async function refreshUsers(){
 try{
  users=await api("/users");
  if(view!=="users")return;
  $("#users-total").textContent=users.length;
  $("#users-admins").textContent=users.filter(u=>u.enabled&&u.role==="admin").length;
  $("#users-viewers").textContent=users.filter(u=>u.enabled&&u.role==="viewer").length;
  $("#users-disabled").textContent=users.filter(u=>!u.enabled).length;
  $("#users-list").innerHTML=users.map(userRow).join("")||'<tr><td colspan="5">Tidak ada akun.</td></tr>';
  $$("#users-list tr").forEach((row,i)=>row.querySelectorAll("button").forEach(b=>b.onclick=action(async()=>{
   const u=users[i];if(!u)return;
   if(b.dataset.act==="own")return changePassword();
   if(b.dataset.act==="edit")return editUser(u);
   if(b.dataset.act==="reset")return resetUser(u);
   if(b.dataset.act==="delete"&&confirm('Hapus akun "'+u.username+'"? Kamera dan rekaman tidak akan dihapus.')){
    await api("/users/"+enc(u.id),"DELETE");toast("User dihapus");await refreshUsers();
   }
  })));
 }catch(err){toast(err.message)}
}
function addUser(){
 modal("Add User",'<form id="user-form"><label>Username<input name="username" autocomplete="off" minlength="3" maxlength="32" required placeholder="Contoh: operator01"></label>'+roleField()+passFields()+'<div class="dialog-actions"><button type="submit" class="primary">Create User</button></div></form>');
 const f=$("#user-form");passwordVisibility(f);
 submitUserForm(f,async d=>{await api("/users","POST",d);$("#dialog").close();toast("User berhasil ditambahkan");await refreshUsers()});
}
function editUser(u){
 modal("Edit User",'<form id="user-form"><p class="user-name">'+esc(u.username)+'</p>'+roleField(u.role)+'<label class="check"><input type="checkbox" name="enabled" '+(u.enabled?"checked":"")+'> Akun aktif</label><p class="muted">Menonaktifkan akun atau mengubah role akan menghentikan sesi akun tersebut.</p><div class="dialog-actions"><button type="submit" class="primary">Save Changes</button></div></form>');
 const f=$("#user-form");submitUserForm(f,async d=>{await api("/users/"+enc(u.id),"PUT",{role:d.role,enabled:f.elements.enabled.checked});$("#dialog").close();toast("User diperbarui");await refreshUsers()});
}
function resetUser(u){
 modal("Reset Password",'<form id="user-form"><p class="muted">Username: '+esc(u.username)+'</p>'+passFields()+'<p class="muted">Sesi aktif pengguna akan dihentikan setelah password direset.</p><div class="dialog-actions"><button type="submit" class="primary">Reset Password</button></div></form>');
 const f=$("#user-form");passwordVisibility(f);submitUserForm(f,async d=>{await api("/users/"+enc(u.id)+"/password","POST",d);$("#dialog").close();toast("Password user direset");await refreshUsers()});
}
bind("#users-refresh",action(refreshUsers));bind("#add-user",addUser);
// Short HTTP frame requests avoid the browser's per-origin MJPEG connection limit.
async function frameLoop(){
 if(view==="live"&&!document.hidden){
  const wall=$("#wall"),mobile=mobileQuery.matches;
  const clip=wall.getBoundingClientRect();
  const isVisible=img=>!mobile&&!focusedCameraId&&!document.fullscreenElement||CCTVResponsive.visible(img.getBoundingClientRect(),clip,mobile?32:0);
  const imgs=$$("#wall img[data-camera]").filter(img=>{
   if(focusedCameraId&&img.dataset.camera!==focusedCameraId)return false;
   if(document.fullscreenElement&&document.fullscreenElement!==document.documentElement&&!document.fullscreenElement.contains(img))return false;
   return isVisible(img);
  });
  let cursor=0;
  async function worker(){while(cursor<imgs.length){const img=imgs[cursor++];if(!img.isConnected||view!=="live"||document.hidden)continue;
   try{const r=await fetch("/api/frame/"+enc(img.dataset.camera)+"?since="+enc(img.dataset.stamp||"0"));if(r.status===401){location.replace("/login");return}if(r.status!==200)continue;
   const blob=await r.blob();if(!img.isConnected||view!=="live"||document.hidden)continue;const u=URL.createObjectURL(blob);if(img.dataset.objectUrl)URL.revokeObjectURL(img.dataset.objectUrl);img.dataset.objectUrl=u;img.dataset.stamp=r.headers.get("X-Frame-Stamp")||"0";img.src=u;
   }catch(e){/* next polling round reconnects */}}}
  await Promise.all(Array.from({length:Math.min(mobile?2:4,imgs.length)},worker));
 }
 setTimeout(frameLoop,document.hidden?1500:mobileQuery.matches?500:350);
}
refresh();setInterval(refresh,4000);setInterval(()=>{if(view==="storage"&&!document.hidden)refreshStorage(true)},15000);frameLoop();
