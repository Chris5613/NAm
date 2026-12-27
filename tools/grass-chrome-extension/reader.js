function parsePoints(s) {
  const t=String(s||"").trim().replace(/,/g,"");
  return /^\d+(?:\.\d+)?$/.test(t) && Number.isFinite(Number(t)) ? Number(t) : null;
}
function parseDuration(s) {
  const t=String(s||"");
  const parts=[...t.matchAll(/(\d+)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b/gi)];
  if(!parts.length)return null;
  return parts.reduce((a,m)=>a+Number(m[1])*(/^d/i.test(m[2])?86400:/^h/i.test(m[2])?3600:/^m/i.test(m[2])?60:1),0);
}
function scrapeGrass(doc) {
  const body=doc.body?.innerText||"";
  if(/hello,\s*guest|sign up to save your progress/i.test(body)) throw Error("Sign in to Grass first");
  const cards=[...doc.querySelectorAll(".chakra-card")];
  const card=(label)=>cards.find(c=>c.innerText.includes(label));
  const up=card("Total Uptime Points:"), net=card("Total Network Points:");
  if(!up||!net)throw Error("Grass earnings cards not detected");
  const get=(el,label)=>parsePoints(el.innerText.match(new RegExp(label+"\\s*([\\d,.]+)"))?.[1]);
  const uptimeSeconds=parseDuration(up.innerText.split(/Uptime:/i)[1]);
  const uptimePoints=get(up,"Total Uptime Points:"), networkPoints=get(net,"Total Network Points:");
  if([uptimeSeconds,uptimePoints,networkPoints].some(x=>x===null))throw Error("Grass uptime or points not detected");
  const networks=[];
  for(const table of doc.querySelectorAll("table")) {
    const headers=[...table.querySelectorAll("tr:first-child th,tr:first-child td")].map(e=>e.innerText.replace(/\s+/g," ").trim().toLowerCase());
    const idx=label=>headers.findIndex(h=>h.includes(label));
    const nm=idx("network name"), tm=idx("time connected"), sc=idx("network score");
    if(nm<0||tm<0)continue;
    for(const row of [...table.querySelectorAll("tr")].slice(1)){
      const cells=[...row.querySelectorAll("td")]; if(cells.length<=Math.max(nm,tm))continue;
      const name=cells[nm].innerText.trim().split("\n")[0].slice(0,120);
      const cues=[row.innerText,...[...row.querySelectorAll("[title],[aria-label],img[alt]")].map(e=>[e.title,e.getAttribute("aria-label"),e.alt].filter(Boolean).join(" "))].join(" ");
      const status=/\b(disconnected|offline|not connected)\b/i.test(cues)?"Offline":/\b(connected|online)\b/i.test(cues)?"Online":"";
      networks.push({name,status,uptimeSeconds:parseDuration(cells[tm].innerText),score:sc>=0?cells[sc]?.innerText.trim()||"":"",});
    }
    break;
  }
  return {uptimeSeconds,uptimePoints,networkPoints,networks};
}
if(typeof module!=="undefined")module.exports={parseDuration,parsePoints,scrapeGrass};
if(typeof chrome!=="undefined"&&chrome.runtime?.onMessage)chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(msg.type!=="READ_REWARD")return;
  try{reply({ok:true,data:scrapeGrass(document)});}catch(e){reply({ok:false,error:e.message});}
});
