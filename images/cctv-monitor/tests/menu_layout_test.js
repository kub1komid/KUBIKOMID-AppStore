"use strict";
const assert=require("node:assert/strict");
const {place}=require("../server/static/menu-layout.js");
let iterations=0;
function validate(a, size, viewport){
 const p=place(a,size,viewport);
 assert(Number.isFinite(p.left)&&Number.isFinite(p.top));
 assert(p.left>=0&&p.top>=0);
 assert(p.left+p.width<=viewport.width+1e-8);
 assert(p.top+p.height<=viewport.height+1e-8);
 assert(p.height<=p.maxHeight);
 iterations++;
 return p;
}
const size={width:224,height:326};
assert.equal(validate({left:120,right:145,top:72,bottom:102},size,{width:1920,height:1080}).top,108);
assert.equal(validate({left:1830,right:1855,top:980,bottom:1012},size,{width:1920,height:1080}).top,980-6-326);
for(const viewport of [{width:1920,height:1080},{width:1440,height:900},{width:1280,height:720},{width:768,height:1024},{width:390,height:844},{width:320,height:300},{width:260,height:160}]){
 for(const cols of [1,2,3,4,5,6,8,9,10,16]){
  for(const rows of [1,2,3,4,6,8,10]){
   const tileWidth=viewport.width/cols, tileHeight=(viewport.height-80)/rows;
   for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
    const right=(x+1)*tileWidth-3, top=50+y*tileHeight;
    validate({left:right-24,right,top,bottom:top+30},size,viewport);
   }
  }
 }
}
const small=validate({left:10,right:30,top:45,bottom:70},{width:224,height:600},{width:200,height:180});
assert.equal(small.maxHeight,164);
assert.equal(small.width,184);
console.log("PASS:",iterations,"menu positions, including 12-channel grid, bottom/right edges and short/narrow viewport.");
