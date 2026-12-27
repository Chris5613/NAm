function whole(s){const t=String(s||"").trim();return /^\d{1,3}(?:[.,]\d{3})+$|^\d+$/.test(t)?Number(t.replace(/[.,]/g,"")):null;}
function marketDate(s){
  const m=String(s).trim().match(/^(\d{1,2})\/(\d{1,2})\/(\d{4}),?\s+(\d{1,2}):(\d{2})\s*(AM|PM)$/i);
  if(!m)return null; const [,mo,d,y,h,min,p]=m;
  const date=new Date(+y,+mo-1,+d,+h%12+(p.toUpperCase()==="PM"?12:0),+min);
  return isNaN(date.getTime())?null:date.toISOString();
}
async function scrapePoke(doc){
  const el=doc.querySelector("#tr-gemas");
  if(!el||!el.getClientRects().length)throw Error("Sign in to PokeIdle first");
  const gems=whole(el.innerText); if(gems===null)throw Error("Gem wallet not detected");
  const marketRows=[], counts=new Map();
  const history=doc.querySelector("#cm-hist-corpo");
  if(history?.getClientRects().length){
    let kind;try{const mode=JSON.parse(history.querySelector(".cm-hist-topo")?.getAttribute("data-assinatura")||"[]")[0];kind=mode==="vendas"?"sale":mode==="compras"?"purchase":null;}catch{}
    if(kind)for(const row of history.querySelectorAll(".cm-hist-linha")){
      const value=row.querySelector(".cm-hist-valor");
      if(!value?.querySelector('img[src*="moeda-gema"]'))continue; // never treat Coins as Gems
      const n=whole(value.innerText), at=marketDate(row.querySelector(".cm-hist-data")?.innerText);
      if(n===null||!at)continue;
      const raw=[kind,at,n,row.querySelector(".cm-hist-item")?.textContent,row.querySelector(".cm-hist-comp")?.textContent].join("|");
      const sequence=(counts.get(raw)||0)+1;counts.set(raw,sequence);
      const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(raw+"|"+sequence));
      marketRows.push({id:[...new Uint8Array(hash)].map(v=>v.toString(16).padStart(2,"0")).join(""),kind,gems:n,at});
    }
  }
  return {gems,marketRows};
}
if(typeof module!=="undefined")module.exports={whole,marketDate,scrapePoke};
if(typeof chrome!=="undefined"&&chrome.runtime?.onMessage)chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(msg.type!=="READ_REWARD")return;
  scrapePoke(document).then(data=>reply({ok:true,data}),e=>reply({ok:false,error:e.message}));return true;
});

// Capture the history when the user opens it, without changing game screens.
if(typeof chrome!=="undefined"&&chrome.runtime?.sendMessage){
  let last="", pending;
  const watch=()=>{
    const panel=document.querySelector("#cm-hist-corpo");
    const current=panel?.getClientRects().length?panel.innerText:"";
    if(!current||current===last)return;
    last=current;clearTimeout(pending);
    pending=setTimeout(()=>chrome.runtime.sendMessage({type:"SYNC"}).catch(()=>{}),800);
  };
  setInterval(watch,1000);
}
