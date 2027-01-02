/* A viewport-relative menu position independent of the camera tile height. */
(function(root,factory){
  if(typeof module==="object"&&module.exports)module.exports=factory();
  else root.CCTVMenuPlacement=factory();
})(typeof globalThis!=="undefined"?globalThis:this,function(){
  "use strict";
  function place(anchor,size,viewport,gap=6,margin=8){
    const vw=Math.max(1,viewport.width),vh=Math.max(1,viewport.height);
    const mx=Math.min(margin,Math.max(0,(vw-1)/2)),my=Math.min(margin,Math.max(0,(vh-1)/2));
    const width=Math.min(Math.max(1,size.width),vw-2*mx);
    const height=Math.min(Math.max(1,size.height),vh-2*my);
    const clamp=(n,lo,hi)=>Math.max(lo,Math.min(n,hi));
    const left=clamp(anchor.right-width,mx,vw-mx-width);
    const below=anchor.bottom+gap;
    const above=anchor.top-gap-height;
    // Prefer below; flip above if it fits. If neither fits, use the available viewport.
    const top=below+height<=vh-my?Math.max(my,below):
      above>=my?Math.min(above,vh-my-height):
      clamp(vh-my-anchor.bottom>=anchor.top-my?below:above,my,vh-my-height);
    return {left,top,width,height,maxHeight:vh-2*my};
  }
  return {place};
});
