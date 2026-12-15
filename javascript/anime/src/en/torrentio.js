class DefaultExtension extends MProvider {
 constructor(){super();this.client=new Client();}
 getHeaders(){return {};}
 getFilterList(){return [];}
 getSourcePreferences(){return ["rd","tb"].map(k=>({key:"torrentio_"+k,editTextPreference:{title:k==="rd"?"Real-Debrid manifest URL":"TorBox manifest URL",summary:"Private HTTPS Stremio manifest URL; use authorized media only",value:""}}));}
 async getPopular(){return {list:[],hasNextPage:false};}
 async getLatestUpdates(){return {list:[],hasNextPage:false};}
 async kitsu(path){const res=await this.client.get("https://kitsu.io/api/edge/"+path);return JSON.parse(res.body);}
 async search(query,page){const p=Math.max(1,Number(page)||1);const data=await this.kitsu("anime?filter%5Btext%5D="+encodeURIComponent(query)+"&page%5Blimit%5D=20&page%5Boffset%5D="+((p-1)*20));return {list:(data.data||[]).map(x=>({name:x.attributes.canonicalTitle,link:x.id,imageUrl:(x.attributes.posterImage||{}).medium||""})),hasNextPage:!!(data.links&&data.links.next)};}
 async getDetail(id){if(!/^\d+$/.test(id))throw new Error("Invalid Kitsu ID");const d=(await this.kitsu("anime/"+id)).data.attributes;const chapters=[];const count=Number(d.episodeCount)||0;for(let n=count;n>=1;n--)chapters.push({name:"Episode "+n,url:"kitsu:"+id+":"+n,dateUpload:"0"});return {name:d.canonicalTitle,description:d.synopsis||"",imageUrl:(d.posterImage||{}).medium||"",chapters};}
 async getVideoList(id){if(!/^kitsu:\d+:\d+$/.test(id))return [];const out=[];const seen={};for(const k of ["rd","tb"]){try{const raw=new SharedPreferences().get("torrentio_"+k);if(typeof raw!=="string"||!/^https:\/\/[^\s?#]+\/manifest\.json$/.test(raw))continue;const endpoint=raw.replace(/manifest\.json$/,"stream/"+"series"+"/"+id+".json");const res=await this.client.get(endpoint);const data=JSON.parse(res.body);for(const s of data.streams||[]){if(typeof s.url!=="string"||!s.url.startsWith("https://")||seen[s.url])continue;seen[s.url]=true;out.push({url:s.url,originalUrl:s.url,quality:(k==="rd"?"RD":"TB")+" "+(s.name||"")+" "+(s.title||"")});}}catch(e){}}return out;}
}
