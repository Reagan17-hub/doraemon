'use strict';
/* Wait for a painted frame after resize. Retry only a transient Edge renderer capture failure. */
module.exports=async function snap(page,opts) {
  for(let index=0;index<3;index++){
    await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
    try{return await page.screenshot(opts)}
    catch(error){
       if(index===2||!String(error.message).includes('Unable to capture screenshot'))throw error;
       await page.waitForTimeout(180*(index+1));
    }
  }
};
