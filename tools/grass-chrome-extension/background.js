const PROVIDER="grass";
const PAGE="https://app.grass.io/dashboard*";
const API="https://nam1-dmte.onrender.com/api/project-tracking/reward-tracker/"+PROVIDER+"/observe";
let running=false;
async function sync(){
  if(running)return;running=true;
  try{
    const {bridgeToken}=await chrome.storage.local.get("bridgeToken");
    if(!bridgeToken)throw Error("Pair the extension in NAm first");
    const tabs=await chrome.tabs.query({url:PAGE});
    if(!tabs.length)throw Error("Open the signed-in "+PROVIDER+" dashboard");
    let reading, reason="No readable signed-in tab";
    for(const tab of tabs){
      try{
        const response=await chrome.tabs.sendMessage(tab.id,{type:"READ_REWARD"});
        if(response?.ok){reading=response.data;break;}
        reason=response?.error||reason;
      }catch{}
    }
    if(!reading)throw Error(reason);
    const observedAt=new Date().toISOString();
    const response=await fetch(API,{method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+bridgeToken},body:JSON.stringify({...reading,observedAt})});
    if(!response.ok)throw Error("NAm HTTP "+response.status);
    const result=await response.json();
    if(!result.accepted)throw Error("NAm did not accept the reading");
    await chrome.storage.local.set({lastSync:result.lastSyncedAt,reading,error:""});
  }catch(e){await chrome.storage.local.set({error:e.message});}
  finally{running=false;}
}
chrome.runtime.onInstalled.addListener(()=>chrome.alarms.create("sync",{periodInMinutes:5}));
chrome.runtime.onStartup.addListener(()=>chrome.alarms.create("sync",{periodInMinutes:5}));
chrome.alarms.onAlarm.addListener(a=>{if(a.name==="sync")sync();});
chrome.runtime.onMessage.addListener((m,s,r)=>{if(m.type==="SYNC"){sync().then(()=>r({ok:true}));return true;}});
