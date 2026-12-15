class DefaultExtension extends MProvider {
 constructor(){super();this.client=new Client();}
 getHeaders(){return {};}
 getFilterList(){return [];}
 getSourcePreferences(){return ["rd","tb"].map(k=>({key:"torrentio_"+k,editTextPreference:{title:k==="rd"?"Real-Debrid manifest URL":"TorBox manifest URL",summary:"Private HTTPS Stremio manifest URL; use authorized media only",value:""}}));}
 async getPopular(){return {list:[],hasNextPage:false};}
 async getLatestUpdates(){return {list:[],hasNextPage:false};}
 async search(query){const m=query.trim().match(/^(tt\d+)(?:\s+s(\d+)e(\d+))?$/i);return {list:m?[{name:query,link:m[1]+(m[2]?":"+Number(m[2])+":"+Number(m[3]):""),imageUrl:""}]:[],hasNextPage:false};}
 async getDetail(id){return {name:id,description:"Explicit IMDb identifier",chapters:[{name:"Play",url:id,dateUpload:"0"}]};}
 async getVideoList(id){if(!/^tt\d+(?::\d+:\d+)?$/.test(id))return [];const out=[];const seen={};for(const k of ["rd","tb"]){try{const raw=new SharedPreferences().get("torrentio_"+k);if(typeof raw!=="string"||!/^https:\/\/[^\s?#]+\/manifest\.json$/.test(raw))continue;const endpoint=raw.replace(/manifest\.json$/,"stream/"+(id.includes(":")?"series":"movie")+"/"+id+".json");const res=await this.client.get(endpoint);const data=JSON.parse(res.body);for(const s of data.streams||[]){if(typeof s.url!=="string"||!s.url.startsWith("https://")||seen[s.url])continue;seen[s.url]=true;out.push({url:s.url,originalUrl:s.url,quality:(k==="rd"?"RD":"TB")+" "+(s.name||"")+" "+(s.title||"")});}}catch(e){}}return out;}
}
