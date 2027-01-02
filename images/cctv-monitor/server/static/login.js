"use strict";
const form=document.querySelector("#login-form"),button=document.querySelector("#login-submit"),message=document.querySelector("#login-message");
document.querySelector("#login-show").onchange=e=>form.elements.password.type=e.target.checked?"text":"password";
if(new URLSearchParams(location.search).get("changed")==="1"){
 message.textContent="Password berhasil diubah. Silakan login kembali.";message.className="success";
}
form.onsubmit=async e=>{
 e.preventDefault();button.disabled=true;message.className="";message.textContent="Memeriksa akun...";
 try{
  const r=await fetch("/api/login",{method:"POST",headers:{"Content-Type":"application/json","X-CCTV-Request":"1"},body:JSON.stringify(Object.fromEntries(new FormData(form)))});
  const result=await r.json();if(!r.ok)throw Error(typeof result.detail==="string"?result.detail:"Login gagal.");
  location.replace("/");
 }catch(err){message.className="error";message.textContent=err.message;button.disabled=false}
};

const setupForm=document.querySelector("#setup-form"),setupButton=document.querySelector("#setup-submit");
function showSetup(required){
 form.hidden=required;setupForm.hidden=!required;
 document.querySelector("#login-title").textContent=required?"Setup Administrator":"Sign in";
 document.querySelector("#login-description").textContent=required?"Aktifkan aplikasi dengan kode sekali pakai dari server.":"Masukkan akun Anda untuk mengakses monitoring.";
}
fetch("/api/setup/status",{cache:"no-store"}).then(r=>r.ok?r.json():Promise.reject(Error("Status setup tidak tersedia."))).then(s=>showSetup(s.required===true)).catch(err=>{message.className="error";message.textContent=err.message});
setupForm.onsubmit=async e=>{
 e.preventDefault();setupButton.disabled=true;message.className="";message.textContent="Menyiapkan Administrator...";
 try{
  const r=await fetch("/api/setup",{method:"POST",headers:{"Content-Type":"application/json","X-CCTV-Request":"1"},body:JSON.stringify(Object.fromEntries(new FormData(setupForm)))});
  const result=await r.json();if(!r.ok)throw Error(typeof result.detail==="string"?result.detail:"Setup gagal.");
  setupForm.reset();showSetup(false);form.elements.username.value="admin";
  message.className="success";message.textContent="Administrator siap. Login dengan password baru.";
  form.elements.password.focus();
 }catch(err){message.className="error";message.textContent=err.message;setupButton.disabled=false}
};
