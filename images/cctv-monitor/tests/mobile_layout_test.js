"use strict";
const assert=require("node:assert/strict");
const {gridPlan,clampPage,visible,layouts}=require("../server/static/mobile-layout.js");
assert.equal(gridPlan(12,1920,1080).cols,4);
assert.equal(gridPlan(10,1440,900).mosaic,true);
assert.equal(gridPlan(128,1280,720).cols,16);
let checks=0;
for (const [w,h] of [[320,568],[360,640],[390,844],[430,932],[600,960],[768,1024],[667,375],[844,390],[900,500]]) {
  for (const n of layouts) {
    const p=gridPlan(n,w,h);
    assert.equal(p.mobile,true);
    assert.equal(p.mosaic,false);
    assert(p.cols>=1 && p.cols<=4);
    assert(p.cols<=n);
    assert(w/p.cols>=150);
    if (n===1) assert.equal(p.cols,1);
    if (w<600&&h>w&&n>=4) assert.equal(p.cols,2);
    if(h<=540&&w>h) assert.equal(p.compactLandscape,true);
    checks++;
  }
}
assert.equal(gridPlan(12,390,844).cols,2);
assert.equal(gridPlan(12,844,390).cols,4);
assert.equal(gridPlan(2,390,844).cols,1);
assert.equal(gridPlan(12,768,1024).cols,3);
assert.equal(clampPage(100,35,12),2);
assert.equal(clampPage(-1,35,12),0);
assert.equal(clampPage(9,0,12),0);
const clip={left:0,top:100,right:390,bottom:750};
assert(visible({left:5,right:185,top:100,bottom:240,width:180,height:140},clip));
assert(!visible({left:5,right:185,top:800,bottom:940,width:180,height:140},clip,32));
assert(visible({left:5,right:185,top:770,bottom:900,width:180,height:130},clip,32));
assert(!visible({left:0,right:0,top:0,bottom:0,width:0,height:0},clip));
console.log("PASS:",checks,"mobile layout/viewport combinations, desktop grid regression, paging and viewport clipping.");
