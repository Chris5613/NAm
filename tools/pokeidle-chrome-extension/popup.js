const $=id=>document.getElementById(id);
$("title").textContent=chrome.runtime.getManifest().name;
async function render(){
  const s=await chrome.storage.local.get(["bridgeToken","reading","lastSync","error"]);
  $("key").placeholder=s.bridgeToken?"Paired — enter new key to replace":"NAm bridge key";
  $("status").textContent=s.error|| (s.lastSync?"Last sync: "+new Date(s.lastSync).toLocaleString():"Awaiting sync");
  const r=s.reading;if(!r)return;
  $("data").textContent=r.gems!=null?r.gems.toLocaleString()+" Gems · $"+(r.gems*.009).toFixed(2)+" cashout value\nOpen sales/purchase history to collect Gem rows.":Math.floor(r.uptimeSeconds/86400)+"d "+Math.floor(r.uptimeSeconds%86400/3600)+"h "+Math.floor(r.uptimeSeconds%3600/60)+"m uptime\nUptime points: "+r.uptimePoints.toLocaleString()+"\nNetwork points: "+r.networkPoints.toLocaleString()+"\nNetworks detected: "+r.networks.length;
}
$("save").onclick=async()=>{const t=$("key").value.trim();if(t){await chrome.storage.local.set({bridgeToken:t,error:""});$("key").value="";await render();}};
$("sync").onclick=async()=>{$("sync").disabled=true;$("status").textContent="Syncing…";try{await chrome.runtime.sendMessage({type:"SYNC"});}finally{$("sync").disabled=false;render();}};
render();
