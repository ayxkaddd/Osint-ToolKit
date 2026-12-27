"""Settings grouping and draft preservation, with synthetic values and no network."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='needs node')


def node(script, file):
    result = subprocess.run(['node', '--input-type=module', '-e', script, file.as_uri()],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    assert result.returncode == 0, result.stderr


def test_settings_groups_changes_masks_and_proxy_summaries():
    node(r'''
import assert from 'node:assert/strict';
const {buildGroups, changedValues, applySaved, proxyRows} = await import(process.argv[1]);
const modules = [
 {module:'Email accounts', endpoint:'/email-accounts', fields:[
  {key:'ANTICAPTCHA_API_KEY', label:'Solver', type:'password', display:'••••old1', configured:true},
  {key:'EMAIL_BREACHES', type:'checkbox', display:'true'},
  {key:'CLOUDFLARE_SOLVER_BIN', type:'text', display:'/old/path'},
  {key:'DROPBOX_COOKIES', type:'password', display:''}]},
 {module:'Phone accounts', endpoint:'/phone-accounts', fields:[
  {key:'ANTICAPTCHA_API_KEY', type:'password', display:'••••old1', configured:true}]}];
const groups = buildGroups(modules);
const solver = groups.find(g=>g.title==='Samsung');
assert.equal(solver.section,'advanced');
assert.equal(solver.fields.length,1);
assert.equal(solver.usedBy.length,2);
assert.equal(groups.find(g=>g.title==='Dropbox').section,'sessions');
assert.equal(groups.find(g=>g.title==='Cloudflare runtime').section,'advanced');
const preferences = groups.find(g=>g.fields.some(f=>f.key==='EMAIL_BREACHES'));
assert.deepEqual(changedValues(preferences,{EMAIL_BREACHES:'false'}),{EMAIL_BREACHES:'false'});
assert.deepEqual(changedValues(solver,{ANTICAPTCHA_API_KEY:''}),{});
assert.deepEqual(changedValues(solver,{ANTICAPTCHA_API_KEY:' synthetic-key-1234 '}),{ANTICAPTCHA_API_KEY:'synthetic-key-1234'});
const saved=applySaved(solver,{ANTICAPTCHA_API_KEY:'synthetic-key-1234'},['ANTICAPTCHA_API_KEY']);
assert.equal(saved.fields[0].display,'••••1234');
assert.equal(solver.fields[0].display,'••••old1');
const rows=proxyRows('# comment\nhttp://user-country-us-session-test1-lifetime-10:secret@proxy.example:10000\nsocks5://proxy.example:1080', [{healthy:true,latency_ms:142}]);
assert.equal(rows.length,2);
assert.deepEqual(rows[0],{endpoint:'http://proxy.example:10000',country:'US',session:'test1',healthy:true,latency:142});
assert.equal(rows[1].healthy,false);
assert.ok(!JSON.stringify(rows).includes('secret'));
assert.ok(!JSON.stringify(rows).includes('user-country'));
''', ROOT / 'static/js/settings_model.js')


def test_samsung_modes_share_one_card_show_relevant_fields_and_preserve_hidden_values():
    node(r'''
import assert from 'node:assert/strict';
const {buildGroups, changedValues, fieldVisible, optionHelp, applySaved} = await import(process.argv[1]);
const fields = [
 {key:'SAMSUNG_SOLVER',type:'select',display:'free_headless',option_help:{free_headless:'No visible window',free_headed:'Opens on the app host',paid:'Billed tasks'}},
 {key:'ANTICAPTCHA_API_KEY',type:'password',display:'••••1234',show_if:{SAMSUNG_SOLVER:['paid']}},
 {key:'SAMSUNG_BROWSER_BIN',type:'text',display:'/usr/bin/chrome',show_if:{SAMSUNG_SOLVER:['free_headless','free_headed']}}
];
const [group] = buildGroups([{module:'Email accounts',endpoint:'/email-accounts',fields}]);
assert.equal(group.title,'Samsung');
assert.equal(group.section,'advanced');
assert.deepEqual(group.usedBy.map(m=>m.endpoint).sort(),['/email-accounts','/phone-accounts']);
assert.equal(optionHelp(fields[0],'free_headed'),'Opens on the app host');
assert.equal(fieldVisible(fields[1],{SAMSUNG_SOLVER:'free_headless'}),false);
assert.equal(fieldVisible(fields[1],{SAMSUNG_SOLVER:'paid'}),true);
assert.equal(fieldVisible(fields[2],{SAMSUNG_SOLVER:'paid'}),false);
assert.deepEqual(changedValues(group,{SAMSUNG_SOLVER:'free_headed',ANTICAPTCHA_API_KEY:'hidden-draft',SAMSUNG_BROWSER_BIN:'/usr/bin/chrome'}),{SAMSUNG_SOLVER:'free_headed'});
const changes=changedValues(group,{SAMSUNG_SOLVER:'paid',ANTICAPTCHA_API_KEY:'new-paid-key',SAMSUNG_BROWSER_BIN:'/hidden/draft'});
assert.deepEqual(changes,{SAMSUNG_SOLVER:'paid',ANTICAPTCHA_API_KEY:'new-paid-key'});
const saved=applySaved(group,changes,Object.keys(changes));
assert.equal(saved.fields[1].display,'••••-key');
assert.equal(saved.fields[2].display,'/usr/bin/chrome');
''', ROOT / 'static/js/settings_model.js')



def test_settings_are_grouped_by_what_they_are():
    """One row per service in the section for its kind, whichever module declares it."""
    node(r"""
import assert from 'node:assert/strict';
const {buildGroups} = await import(process.argv[1]);
const groups = buildGroups([
 {module:'Email accounts', endpoint:'/email-accounts', fields:[
  {key:'GITLAB_TOKEN', type:'password'}, {key:'EMAIL_BREACHES', type:'checkbox', configured:true},
  {key:'VOXER_ROUTER', type:'text'}, {key:'VOXER_SESSION_KEY', type:'password', configured:true},
  {key:'AKAMAI_RUNTIME', type:'text'}]},
 {module:'Phone accounts', endpoint:'/phone-accounts', fields:[
  {key:'SNAPCHAT_BROWSER_ENABLED', type:'checkbox'}, {key:'SNAPCHAT_BROWSER_BIN', type:'text'}]},
 {module:'Website contacts', endpoint:'/website', fields:[{key:'GITHUB_TOKEN', type:'password'}]},
 {module:'Something new', endpoint:'/new', fields:[{key:'NEW_API_KEY', type:'password'}, {key:'NEW_PATH', type:'text'}]}]);
const card = (key) => groups.find(g => g.fields.some(f => f.key === key));
const keys = (key) => card(key).fields.map(f => f.key);
assert.deepEqual(['GITLAB_TOKEN','VOXER_ROUTER','AKAMAI_RUNTIME','EMAIL_BREACHES','NEW_API_KEY','NEW_PATH'].map(k => card(k).section),
  ['connections','sessions','advanced','modules','connections','advanced']);
assert.deepEqual(keys('VOXER_ROUTER'), ['VOXER_SESSION_KEY', 'VOXER_ROUTER']);
assert.deepEqual(keys('SNAPCHAT_BROWSER_BIN'), ['SNAPCHAT_BROWSER_ENABLED', 'SNAPCHAT_BROWSER_BIN']);
assert.equal(card('GITHUB_TOKEN').usedBy.length, 4);
// the toolkit's own settings belong to no page
const [own] = buildGroups([{module:'Toolkit', endpoint:null, fields:[{key:'DEBUG_LOG', type:'checkbox', display:'false'}]}]);
assert.deepEqual([own.section, own.title, own.usedBy.length], ['advanced', 'Debug log', 0]);
assert.equal(new Set(groups.map(g => g.id)).size, groups.length);
""", ROOT / 'static/js/settings_model.js')

def test_saving_one_group_keeps_another_groups_draft_and_unload_notice():
    node(r'''
import assert from 'node:assert/strict';
const elements=new Map();
const listeners={};
class Element {
 constructor(id=''){this.id=id;this.events={};this.value='';this.checked=false;this.disabled=false;this.dataset={};this.classList={toggle(){}};this.forms=[];this.isConnected=true;}
 addEventListener(name,fn){this.events[name]=fn;}
 set innerHTML(html){this.html=html;if(this.id==='settingsModules')this.forms=parseForms(html);}
 get innerHTML(){return this.html||'';}
 querySelectorAll(selector){return selector.startsWith('form[')?this.forms:[];}
 setAttribute(){} removeAttribute(){} scrollIntoView(){} focus(){}
}
class Form extends Element {
 constructor(id,html){super();this.dataset.settingsForm=id;this.inputs=[];this.rows={};this.save=new Element();this.draft=new Element();
  for(const match of html.matchAll(/<input\b([^>]*)>/g)){
   const attrs=Object.fromEntries([...match[1].matchAll(/([\w-]+)="([^"]*)"/g)].map(m=>[m[1],m[2]]));
   if(!attrs.name)continue;
   const input=new Element();input.name=attrs.name;input.value=attrs.value||'';input.type=attrs.type;this.inputs.push(input);this.rows[input.name]=new Element();
  }
 }
 closest(){return this;}
 querySelectorAll(selector){if(selector.includes('checkbox'))return [];return [...this.inputs,this.save];}
 querySelector(selector){if(selector==='[data-save]')return this.save;if(selector==='[data-draft]')return this.draft;return this.rows[selector.match(/="([^"]+)"/)[1]];}
 set outerHTML(html){const container=elements.get('settingsModules');const index=container.forms.indexOf(this);container.forms.splice(index,1,...parseForms(html));this.isConnected=false;}
}
function parseForms(html){return [...html.matchAll(/<form\b[^>]*data-settings-form="([^"]+)"[^>]*>([\s\S]*?)<\/form>/g)].map(m=>new Form(m[1],m[2]));}
globalThis.document={getElementById(id){if(!elements.has(id))elements.set(id,new Element(id));return elements.get(id);}};
globalThis.window=globalThis;
globalThis.addEventListener=(name,fn)=>listeners[name]=fn;
globalThis.location={hash:''};
globalThis.CSS={escape:s=>s};
globalThis.escapeHtml=globalThis.escapeAttr=s=>String(s??'').replaceAll('&','&amp;').replaceAll('"','&quot;').replaceAll('<','&lt;');
globalThis.showTemporaryNotification=()=>{};
globalThis.faIcon=name=>`fas fa-${name}`;
globalThis.FormData=class {constructor(form){this.entries=form.inputs.filter(i=>!i.disabled).map(i=>[i.name,i.value]);}[Symbol.iterator](){return this.entries[Symbol.iterator]();}};
let reads=0;const posts=[];const timers=[];
globalThis.setTimeout=fn=>timers.push(fn);
globalThis.fetch=async(url,options={})=>{
 if(url==='/api/settings'){reads++;return {ok:true,json:async()=>({modules:['A','B'].map(name=>({module:name,endpoint:'/'+name,fields:[{key:name+'_KEY',label:name,type:'password',configured:false,display:''}]}))})};}
 if(url==='/api/settings/update'){const body=JSON.parse(options.body);posts.push(body);return {ok:true,json:async()=>({updated:Object.keys(body)})};}
 if(url==='/api/proxies')return {ok:true,json:async()=>({proxies:'http://proxy.example:1234',enabled:true,fetch_public:false,healthy:0,last_refresh:0})};
 if(url==='/auth/tg/status')return {ok:true,json:async()=>({configured:false})};
 return {ok:true,json:async()=>({balances:{}})};
};
await import(process.argv[1]);
await new Promise(resolve=>setImmediate(resolve));
const container=document.getElementById('settingsModules');
assert.equal(container.forms.length,2);
const [a,b]=container.forms;
a.inputs[0].value='synthetic-A-12345';
b.inputs[0].value='unfinished-B';
container.events.input();
assert.equal(a.save.disabled,false);
assert.equal(b.save.disabled,false);
await container.events.submit({preventDefault(){},target:a});
assert.deepEqual(posts,[{A_KEY:'synthetic-A-12345'}]);
assert.equal(reads,1,'saving must not reload all settings');
assert.equal(container.forms[1],b,'the other form must retain its identity');
assert.equal(b.inputs[0].value,'unfinished-B');
assert.equal(container.forms[0].inputs[0].value,'');
assert.ok(document.getElementById('settingsChanges').textContent.startsWith('1 section'));
const editor=document.getElementById('proxyList');
editor.value='http://draft.example:1234';
document.getElementById('proxyForm').events.input();
await document.getElementById('proxyRefresh').events.click();
await timers[0]();
assert.equal(editor.value,'http://draft.example:1234','health refresh must preserve proxy drafts');
assert.ok(document.getElementById('settingsChanges').textContent.startsWith('2 sections'));
let warned=false;
listeners.beforeunload({preventDefault(){warned=true;}});
assert.ok(warned,'unsaved changes in another section must still guard navigation');
''', ROOT / 'static/js/settings_page.js')


def test_the_github_plugins_old_token_is_still_the_github_token(monkeypatch):
    from utils import config
    monkeypatch.setattr(config, "_load", lambda: {"GITHUB_USER_TOKEN": "old"})
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert config.get_setting("GITHUB_TOKEN") == "old"
    monkeypatch.setattr(config, "_load", lambda: {"GITHUB_USER_TOKEN": "old", "GITHUB_TOKEN": "new"})
    assert config.get_setting("GITHUB_TOKEN") == "new"


def test_every_settings_icon_is_one_the_app_has():
    """A name Font Awesome 6.0.0 doesn't have shows as nothing."""
    import re
    model = (ROOT / "static/js/settings_model.js").read_text(encoding="utf-8")
    css = (ROOT / "static/vendor/fontawesome/css/all.min.css").read_text(encoding="utf-8")
    cards = re.findall(r"\['(?:connections|modules|proxies|sessions|advanced)', '[^']*', '([a-z0-9-]+)', \[", model)
    assert len(cards) > 30
    sections = ["plug", "sliders", "network-wired", "user-lock", "wrench", "gear", "puzzle-piece"]
    assert [n for n in cards + sections if not re.search(rf"\.fa-{n}:{{1,2}}before", css)] == []
