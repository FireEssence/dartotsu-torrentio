const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const code=fs.readFileSync('javascript/manga/src/en/nyaa_rd.js','utf8');
const prefs={nyaa_rd_bridge_key:'abcdefghijklmnopqrstuvwx'};
let reads=0;
class Client {
 async get(url, headers) {
  assert.match(url,/^http:\/\/127\.0\.0\.1:8765/);assert.equal(headers['X-Companion-Key'],prefs.nyaa_rd_bridge_key);
  if(url.includes('/v1/search'))return {statusCode:200,body:JSON.stringify({list:[{name:'Fixture',link:'nyaa:123'}],hasNextPage:false})};
  if(url.includes('/v1/release/123'))return {statusCode:200,body:JSON.stringify({chapters:[{name:'Volume 1',url:'nyaa:123:aaaaaaaaaaaaaaaa'}]})};
  throw Error('Unexpected request');
 }
 async post(url,headers,body){assert.match(url,/\/v1\/read\/123\/a{16}$/);assert.equal(headers['Content-Type'],'application/json');reads++;return {statusCode:200,body:JSON.stringify(reads===1?{status:'pending'}:{status:'ready',pages:['/v1/page/'+ 'a'.repeat(32)+'/0']})};}
}
const ctx={Client,MProvider:class{},SharedPreferences:class{get(k){return prefs[k];}}};
const ext=vm.runInNewContext(code+'\nnew DefaultExtension()',ctx);
(async()=>{
 const result=await ext.search('fixture',1);assert.equal(result.list[0].link,'nyaa:123');assert.equal((await ext.search('fixture',2)).list.length,0);
 const detail=await ext.getDetail('nyaa:123');const pages=await ext.getPageList(detail.chapters[0].url);assert.equal(reads,2);assert.equal(pages[0].url,'http://127.0.0.1:8765/v1/page/'+'a'.repeat(32)+'/0');assert.equal(pages[0].headers['X-Companion-Key'],prefs.nyaa_rd_bridge_key);
 prefs.nyaa_rd_bridge_url='http://evil.example';assert.throws(()=>ext.base(),/localhost/);
 console.log('Extension contract test passed.');
})().catch(e=>{console.error(e);process.exit(1);});
