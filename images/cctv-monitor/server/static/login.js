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
