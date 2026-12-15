class DefaultExtension extends MProvider {
 constructor(){super();this.client=new Client();}
 getHeaders(){return {};}
 getFilterList(){return [];}
 // Dartotsu 1.2.2: use native editable text preferences, not listPreference.
 // Omit summary on non-secret fields so the settings row shows its saved value.
 getSourcePreferences() {
  return [
   {key:"torrentio_rd",editTextPreference:{title:"Real-Debrid manifest URL",summary:"Private URL (do not share)",value:""}},
   {key:"torrentio_tb",editTextPreference:{title:"TorBox manifest URL",summary:"Private URL (do not share)",value:""}},
   {key:"torrentio_compat_priority",editTextPreference:{title:"Provider priority",dialogMessage:"Enter rd for Real-Debrid first or tb for TorBox first.",value:"rd"}},
   {key:"torrentio_compat_resolution",editTextPreference:{title:"Preferred resolution",dialogMessage:"Enter any, 2160, 1080, 720, or 480. Preferred results are sorted first.",value:"any"}},
   {key:"torrentio_compat_audio",editTextPreference:{title:"Audio preference",dialogMessage:"Enter any, sub, dub, or dual. Matching labels are sorted first.",value:"any"}},
   {key:"torrentio_compat_cache",editTextPreference:{title:"Cache filter",dialogMessage:"Enter all or cached. Cached filtering relies on provider labels.",value:"all"}}
  ];
 }
 pref(key,fallback){
  try {
   const raw=new SharedPreferences().get("torrentio_compat_"+key);
   const value=typeof raw==="string"?raw.trim().toLowerCase():"";
   const aliases={priority:{"real-debrid":"rd","real debrid":"rd","torbox":"tb"},resolution:{"4k":"2160","2160p":"2160","1080p":"1080","720p":"720","480p":"480"},audio:{subbed:"sub",dubbed:"dub","dual audio":"dual"},cache:{"cached only":"cached","all https streams":"all"}};
   const normalized=(aliases[key]||{})[value]||value;
   const allowed={priority:["rd","tb"],resolution:["any","2160","1080","720","480"],audio:["any","sub","dub","dual"],cache:["all","cached"]};
   return (allowed[key]||[]).includes(normalized)?normalized:fallback;
  } catch(e){return fallback;}
 }
 async getPopular(){return {list:[],hasNextPage:false};}
 async getLatestUpdates(){return {list:[],hasNextPage:false};}
 async kitsu(path){const res=await this.client.get("https://kitsu.io/api/edge/"+path);return JSON.parse(res.body);}
 async search(query,page){const p=Math.max(1,Number(page)||1);const data=await this.kitsu("anime?filter%5Btext%5D="+encodeURIComponent(query)+"&page%5Blimit%5D=20&page%5Boffset%5D="+((p-1)*20));return {list:(data.data||[]).map(x=>({name:x.attributes.canonicalTitle,link:x.id,imageUrl:(x.attributes.posterImage||{}).medium||""})),hasNextPage:!!(data.links&&data.links.next)};}
 async getDetail(id){if(!/^\d+$/.test(id))throw new Error("Invalid Kitsu ID");const d=(await this.kitsu("anime/"+id)).data.attributes;const chapters=[];const count=Number(d.episodeCount)||0;for(let n=count;n>=1;n--)chapters.push({name:"Episode "+n,url:"kitsu:"+id+":"+n,dateUpload:"0"});return {name:d.canonicalTitle,description:d.synopsis||"",imageUrl:(d.posterImage||{}).medium||"",chapters};}
 async getVideoList(id){if(!/^kitsu:\d+:\d+$/.test(id))return [];const out=[];const seen={};for(const k of (this.pref("priority","rd")==="tb"?["tb","rd"]:["rd","tb"])){try{const raw=new SharedPreferences().get("torrentio_"+k);if(typeof raw!=="string"||!/^https:\/\/[^\s?#]+\/manifest\.json$/.test(raw))continue;const endpoint=raw.replace(/manifest\.json$/,"stream/"+"series"+"/"+id+".json");const res=await this.client.get(endpoint);const data=JSON.parse(res.body);for(const s of data.streams||[]){if(typeof s.url!=="string"||!s.url.startsWith("https://")||seen[s.url])continue;const label=(s.name||"")+" "+(s.title||"")+" "+(s.description||"");const cached=/\b(?:RD|TB)\s*\+|\bcached\b/i.test(label)&&!/uncached|not cached|download to/i.test(label);if(this.pref("cache","all")==="cached"&&!cached)continue;seen[s.url]=true;const q=/\b(?:2160|1080|720|480)p?\b/i.exec(label);const resolution=q?q[0].replace(/p$/i,""):/\b4k\b/i.test(label)?"2160":"";const audio=/dual[ ._-]*audio/i.test(label)?"dual":/\bdub(?:bed)?\b/i.test(label)?"dub":/\bsub(?:bed)?\b/i.test(label)?"sub":"";const score=(this.pref("resolution","any")===resolution?2:0)+(this.pref("audio","any")===audio?1:0);out.push({url:s.url,originalUrl:s.url,quality:(k==="rd"?"RD":"TB")+" "+label.trim().replace(/\s+/g," "),score,providerRank:k===this.pref("priority","rd")?0:1});}}catch(e){}}return out.sort((a,b)=>a.providerRank-b.providerRank||b.score-a.score).map(x=>({url:x.url,originalUrl:x.originalUrl,quality:x.quality}));}
}
