class DefaultExtension extends MProvider {
getHeaders(){return {};}
getFilterList(){return [];}
getSourcePreferences(){return [{key:"diagnostic_text",editTextPreference:{title:"Diagnostic text",summary:"Enter hello and save",value:""}},{key:"diagnostic_choice",listPreference:{title:"Diagnostic choice",summary:"Select second",valueIndex:0,entries:["First","Second"],entryValues:["first","second"]}}];}
async getPopular(){return {list:[],hasNextPage:false};}
async getLatestUpdates(){return {list:[],hasNextPage:false};}
async search(){return {list:[],hasNextPage:false};}
}