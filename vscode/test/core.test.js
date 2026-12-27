'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const path=require('node:path');
const core=require('../core');
test('static never authorizes project execution',()=>{
 for(const mode of ['review','staged','branch']){
   const a=core.staticArgs('C:\\a b',mode,'topic',['qa']);
   assert.equal(a.includes('--trust'),false);assert.ok(a.includes('C:\\a b'));
   assert.equal(a.includes('--merge-base'),mode==='branch');
   assert.equal(a.includes('--staged'),mode==='staged');
 }
});
test('paths and refs are arguments, never shell commands',()=>{
 for(const s of ['/etc/test.py','../escape.py','C:\\bad.py','a/.git/config','x\nfile'])assert.ok(!core.rel(s));
 assert.throws(()=>core.interpreter('run script'),/Python/);
 assert.throws(()=>core.proofArgs('root','m.py',2,'-p',4));
 assert.throws(()=>core.proofArgs('root','m.py',2,'tests',4,[],'HEAD & next'));
 assert.equal(core.interpreter(path.resolve('python')),path.resolve('python'));
 const pinned='9'.repeat(40);
 const a=core.proofArgs('root','m.py',2,'tests/test ok.py::test_x',2,[],pinned);
 assert.ok(a.includes('tests/test ok.py::test_x') && a.includes(pinned+'~1'));
 assert.equal(a.filter(x=>x==='--trust').length,1);
});
test('report preserves scoped loss and independent witness',()=>{
 const s=core.reportText({base:'a',head:'b',status:'LOSS',command:'prove',target:'m.py',selector:['test_a.py'],results:[{line:1,outcome:'loss',compensation:{status:'COMPENSATED',witness:'test_b.py::test_extra',attempts:[]}}]});
 assert.match(s,/LOSS/);assert.match(s,/COMPENSATED/);assert.match(s,/test_b/);
});

const fs=require('node:fs');
const os=require('node:os');
const {execFileSync}=require('node:child_process');
const {setTimeout:delay}=require('node:timers/promises');
function newRepo(t){
  const repo=fs.mkdtempSync(path.join(os.tmpdir(),'scope-review-'));
  const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>!k.startsWith('GIT_')));
  Object.assign(env,{GIT_CONFIG_GLOBAL:path.join(repo,"no-global-git"),GIT_CONFIG_NOSYSTEM:'1'});
  const git=(...a)=>execFileSync('git',['-c','user.email=fixture@example.invalid','-c','user.name=Test',...a],{cwd:repo,env,windowsHide:true});
  git('init','-q');
  const f=path.join(repo,'test_a.py');
  fs.writeFileSync(f,"def test_one(): assert size < width + 2\n");
  fs.writeFileSync(path.join(repo,'test_b.py'),"def test_two(): assert True\n");
  git('add','.');git('commit','-qm','start');
  t.after(()=>{
    const full=fs.realpathSync(repo);
    assert.equal(path.dirname(full),fs.realpathSync(os.tmpdir()));
    assert.match(path.basename(full),/^scope-review-[a-zA-Z0-9]+$/);
    fs.rmSync(full,{recursive:true,force:true,maxRetries:3});
  });
  return {repo,f};
}

test('active-file and snapshot scans remain distinct',()=>{
  assert.deepEqual(core.staticArgs('r','file','HEAD',[],'tests/test_a.py').slice(-2),['--file','tests/test_a.py']);
  assert.ok(core.staticArgs('r','snapshot').includes('--snapshot'));
  assert.throws(()=>core.staticArgs('r','file','HEAD',[],'../test.py'));
  assert.equal(core.matchesPriority({priority:true,severity:'review'}),true);
  assert.equal(core.matchesPriority({severity:'info'}),false);
});
test('a trailing save survives a busy review and coalesces earlier saves',async()=>{
  let busy=true;
  const events=[];
  const queue=new core.SavedReview(repo=>{if(busy)return false;events.push(repo);return true;},5);
  queue.schedule('old');queue.schedule('current');
  await delay(30);
  assert.deepEqual(events,[]);
  busy=false;queue.flush();queue.flush();
  assert.deepEqual(events,['current']);
  queue.schedule('ignored');queue.clear();
  await delay(30);assert.deepEqual(events,['current']);
});
test('worker reuses unchanged evidence and never reuses a changed saved file',async t=>{
  const {repo,f}=newRepo(t);
  const reviewer=new core.StaticReviewer(path.resolve(__dirname,'..'));
  t.after(()=>reviewer.stop());
  const args=core.staticArgs(repo,'review');
  fs.writeFileSync(f,"def test_one(): assert size < width + 7\n");
  const first=await reviewer.scan('',args);
  assert.equal(first.directional_priority,true);
  const second=await reviewer.scan('',args);
  assert.deepEqual(second.signals,first.signals);
  assert.notEqual(second.run_id,first.run_id);
  assert.equal(second.cache.hits,1);
  const last=fs.statSync(f);
  fs.writeFileSync(f,"def test_one(): assert size < width + 1\n");
  fs.utimesSync(f,last.atime,last.mtime);
  const updated=await reviewer.scan('',args);
  assert.equal(updated.cache.misses,1);
  assert.equal(updated.directional_priority,false);
  const focus=await reviewer.scan('',core.staticArgs(repo,'file','HEAD',[],'test_a.py'));
  assert.equal(focus.focus,'test_a.py');
  await assert.rejects(reviewer.scan('',[...args,'--workflow']));
  await assert.rejects(reviewer.scan('',[...args,'--trust']));
  await assert.rejects(reviewer.scan('',[...args,'--file','../test_other.py']));
  const snap=await reviewer.scan('',core.staticArgs(repo,'snapshot'));
  assert.equal(snap.snapshot,true);
  assert.equal(snap.signals[0].rule,'vacuous');
  assert.equal(snap.cache.hits,0);
});
test('cancelled worker is replaced and idle worker stops',async t=>{
  const {repo}=newRepo(t);
  const reviewer=new core.StaticReviewer(path.resolve(__dirname,'..'),20);
  t.after(()=>reviewer.stop());
  const args=core.staticArgs(repo,'review');
  const pending=reviewer.scan('',args);
  reviewer.stop();
  await assert.rejects(pending,/Cancelled/);
  const result=await reviewer.scan('',args);
  assert.equal(result.status,'NO_CHANGES');
  await delay(65);
  assert.equal(reviewer.proc,undefined);
});

test('project policy is reapplied even when the file cache is warm',async t=>{
  const {repo}=newRepo(t);
  const reviewer=new core.StaticReviewer(path.resolve(__dirname,'..'));
  t.after(()=>reviewer.stop());
  const args=core.staticArgs(repo,'snapshot');
  const settings=path.join(repo,'scopeaudit.toml');
  fs.writeFileSync(settings,'ignore=["vacuous"]\n');
  const hidden=await reviewer.scan('',args);
  assert.equal(hidden.baseline.ignored,1);
  assert.equal(hidden.signals.length,0);
  assert.match(core.reportText(hidden),/\[ignored\] test_b.py/);
  fs.writeFileSync(settings,'ignore=[]\n');
  const open=await reviewer.scan('',args);
  assert.ok(open.cache.hits>0);
  assert.equal(open.baseline.ignored,0);
  assert.equal(open.signals[0].rule,'vacuous');
});

test('report explains baseline scope and keeps suppressed rows separate',()=>{
  const report=core.reportText({base:'a',head:'b',command:'diff',status:'NO_SIGNAL',
     policy:{source:'scopeaudit.toml',fail_on:'never'},
     baseline:{new:0,known:1,ignored:0,state:'active',unmatched:2},
     known:[{test:'test_a',path:'a.py',line:5,rule:'tuple_assert'}],signals:[]});
  assert.match(report,/Known 1/);
  assert.match(report,/2 unmatched entries/);
  assert.match(report,/\[known\] a.py 5 test_a/);
});

test('locales switch at runtime without changing diagnostic identifiers',()=>{
 const i18n=require('../locale');
 try{
  i18n.setLanguage('auto','zh-CN');
  assert.equal(i18n.language(),'zh');
  assert.equal(i18n.msg('Known findings'),'Known findings');
  const r={plugin_version:'1.0.0',command:'diff',status:'REVIEW',base:'HEAD',head:'WORKTREE',signals:[{rule:'unused_comparison',severity:'review',message:'keep me',path:'test.py'}]};
  assert.match(core.reportText(r),/静态分析/);
  i18n.setLanguage('auto','en-GB');
  assert.match(core.reportText(r),/Static review/);
  assert.match(core.reportText(r),/unused_comparison/);
  assert.throws(()=>i18n.setLanguage('../outside'));
 } finally {i18n.setLanguage('en');}
});

test('English and Chinese command catalogs cover the same manifest',()=>{
 const en=require('../package.nls.json');
 const zh=require('../package.nls.zh-cn.json');
 const manifest=require('../package.json');
 assert.deepEqual(Object.keys(en).sort(),Object.keys(zh).sort());
 for(const c of manifest.contributes.commands){
   const key=c.title.slice(1,-1);
   assert.ok(en[key]&&zh[key]);
 }
});


test('guard actions are opt-in, non-executing and use a pinned local snapshot',()=>{
  for(const action of ['start','check','prove','clear','status']){
    assert.ok(!core.guardArgs('C:\\demo',action,['spec']).includes('--trust'));
  }
  assert.throws(()=>core.guardArgs('.', 'verify'));
  assert.throws(()=>core.guardArgs('.', 'start',['../spec']));
  assert.throws(()=>core.savedRef({guard:{name:'../test',snapshot_id:'a'.repeat(64)}}));
  const g={name:'default',snapshot_id:'b'.repeat(64)};
  assert.equal(core.savedRef({guard:g}),'GUARD/default@'+g.snapshot_id);
  assert.equal(core.savedRef({base:'abc'}),'abc');
  const plan={plugin_version:'1.1.0',status:'PLANNED',mode:'plan',base:'GUARD/default',head:'WORKTREE',
    auto:{selected:[],unplanned:[]},groups:[],reason:'awaiting_trust'};
  assert.match(core.reportText(plan),/No tests ran/);
  assert.match(core.reportText(plan),/Experimental automatic verification/);
});

test('workspace guard data is explicit and tracing remains non-executing',()=>{
 const preview=core.guardArgs('root','prove',[],['tests/data'],true,true);
 assert.ok(preview.includes('--parallel')&&preview.includes('--trace')&&!preview.includes('--trust'));
 assert.ok(core.guardArgs('root','start',[],['tests/data']).includes('--fixture-root'));
 assert.throws(()=>core.guardArgs('root','start',[],['tests/.secret']));
 assert.match(core.fixtureNotice({guard:{fixture_roots:['tests/data']}}),/tests\/data/);
});

test('discovery-only verification requires explicit opt-in and an eligible check',()=>{
 const p={guard:{},mode:'plan',runs:0,status:'INCONCLUSIVE',reason:'no_supported_target',
   signals:[{}],auto:{trace:{state:'requires_trust'}}};
 assert.equal(core.canVerify(p,false),false);
 assert.equal(core.canVerify(p,true),true);
 assert.equal(core.canVerify({...p,status:'PLANNED'},false),true);
 for(const x of [{signals:[]},{mode:'discovery'},{runs:1},{reason:'no_eligible_signals'}])
   assert.equal(core.canVerify({...p,...x},true),false);
});
