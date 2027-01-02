/* Shared desktop/mobile layout decisions; intentionally independent of DOM for tests. */
(function(root,factory){
 if(typeof module==="object"&&module.exports)module.exports=factory();
 else root.CCTVResponsive=factory();
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const columns={1:1,2:2,4:2,6:3,9:3,10:5,12:4,16:4,20:5,25:5,32:8,36:6,48:8,64:8,81:9,100:10,128:16};
 const layouts=Object.keys(columns).map(Number);
 function gridPlan(count,width,height){
  if(!layouts.includes(count))count=4;
  const mobile=width<=900;
  const compactLandscape=mobile&&width>height&&height<=540;
  let cols=columns[count],rows="minmax("+(count>25?68:count>12?90:110)+"px,1fr)",mosaic=count===10;
  if(mobile){
   mosaic=false;
   if(compactLandscape){
    cols=count===1?1:count<=4?2:count<=9?3:4;
    rows="minmax(96px,1fr)";
   }else{
    cols=count===1||count===2&&width<600?1:width<600?2:count<=4?2:3;
    rows=count===1?"minmax(0,1fr)":"auto";
   }
  }
  return {cols,rows,mobile,compactLandscape,mosaic};
 }
 function visible(rect,clip,margin=0){
  return rect.width>0&&rect.height>0&&rect.right>clip.left-margin&&rect.left<clip.right+margin&&rect.bottom>clip.top-margin&&rect.top<clip.bottom+margin;
 }
 function clampPage(page,count,layout){
  return Math.max(0,Math.min(Math.trunc(page)||0,Math.max(0,Math.ceil(count/layout)-1)));
 }
 return {gridPlan,visible,clampPage,layouts};
});
