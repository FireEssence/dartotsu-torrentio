// Nyaa Manga (Real-Debrid) — requires the private local companion.
class DefaultExtension extends MProvider {
  constructor() { super(); this.client = new Client(); }
  getHeaders() { return {}; }
  getFilterList() { return []; }
  getSourcePreferences() {
    return [
      {key:'nyaa_rd_bridge_url',editTextPreference:{title:'Companion address',dialogMessage:'Run the companion on this device. Default: http://127.0.0.1:8765. Use the loopback address printed by the companion.',value:'http://127.0.0.1:8765'}},
      {key:'nyaa_rd_bridge_key',editTextPreference:{title:'Companion access key',summary:'Private key printed by your companion. Do not share.',value:''}},
      {key:'nyaa_rd_sort',editTextPreference:{title:'Search order',dialogMessage:'Enter seeds or latest.',value:'seeds'}},
      {key:'nyaa_rd_aliases',editTextPreference:{title:'Kitsu title fallback',dialogMessage:'Enter yes to try alternate manga titles when no direct release matches, or no.',value:'yes'}}
    ];
  }
  pref(key, fallback) {
    try { const v = new SharedPreferences().get('nyaa_rd_' + key); return typeof v === 'string' && v.trim() ? v.trim() : fallback; }
    catch(e) { return fallback; }
  }
  base() {
    const url = this.pref('bridge_url','http://127.0.0.1:8765').replace(/\/+$/, '');
    if (!/^http:\/\/(?:127\.0\.0\.1|localhost):\d{1,5}$/.test(url)) throw new Error('Companion address must be localhost HTTP.');
    return url;
  }
  auth() {
    const key = this.pref('bridge_key','');
    if (!/^[A-Za-z0-9_-]{24,128}$/.test(key)) throw new Error('Start the Nyaa companion and enter its access key in extension settings.');
    return {'X-Companion-Key': key};
  }
  async call(path, body) {
    const headers = this.auth();
    let response;
    try {
      if (body !== undefined) {
        headers['Content-Type'] = 'application/json';
        response = await this.client.post(this.base()+path,headers,body);
      } else response = await this.client.get(this.base()+path,headers);
    } catch (e) { throw new Error('Cannot reach Nyaa companion. Start it and check its address.'); }
    let data;
    try { data = JSON.parse(response.body); } catch(e) { throw new Error('Invalid response from Nyaa companion.'); }
    if (response.statusCode >= 400 || data.error) throw new Error(data.error || 'Companion request failed (HTTP '+response.statusCode+').');
    return data;
  }
  async search(query,page) {
    if (Number(page) > 1) return {list:[],hasNextPage:false};
    const sort = this.pref('sort','seeds').toLowerCase() === 'latest' ? 'latest' : 'seeds';
    const aliases = this.pref('aliases','yes').toLowerCase() === 'no' ? 'no' : 'yes';
    return await this.call('/v1/search?q='+encodeURIComponent(String(query||''))+'&sort='+sort+'&aliases='+aliases);
  }
  async getPopular(page) {
    if (Number(page)>1) return {list:[],hasNextPage:false};
    return await this.call('/v1/search?q=&sort=seeds&aliases=no');
  }
  async getLatestUpdates(page) {
    if (Number(page)>1) return {list:[],hasNextPage:false};
    return await this.call('/v1/search?q=&sort=latest&aliases=no');
  }
  async getDetail(id) {
    if (!/^nyaa:\d+$/.test(id)) throw new Error('Invalid Nyaa release ID.');
    return await this.call('/v1/release/'+id.slice(5));
  }
  async getPageList(id) {
    const match=/^nyaa:(\d+):([a-f0-9]{16})$/.exec(id);
    if (!match) throw new Error('Invalid Nyaa chapter ID. Refresh release details.');
    const endpoint='/v1/read/'+match[1]+'/'+match[2];
    // Starting a chapter explicitly opts into adding it to the user's RD queue.
    for (let i=0;i<3;i++) {
      const result=await this.call(endpoint,{});
      if (result.status === 'ready') {
        if (!Array.isArray(result.pages) || !result.pages.length) throw new Error('No readable pages were found.');
        return result.pages.map(path=>{
          if (!/^\/v1\/page\/[a-f0-9]{32}\/\d+$/.test(path)) throw new Error('Invalid companion page path.');
          return {url:this.base()+path,headers:this.auth()};
        });
      }
      if (result.status !== 'pending') throw new Error('Unexpected companion state.');
    }
    throw new Error('Real-Debrid is preparing this chapter. Wait briefly, then reopen it. The existing job continues in the companion.');
  }
}
