'use strict';
const fs=require('node:fs'), path=require('node:path');
const {execFileSync}=require('node:child_process');
const assert=require('node:assert/strict');
const {performance}=require('node:perf_hooks');
const {rounds,paths,python}=JSON.parse(fs.readFileSync(0,'utf8'));
const work=path.resolve('worktree'), saved=path.resolve('saved');
const target=path.join(work,paths[0]);
const original=fs.readFileSync(path.join(saved,paths[0]),'utf8');
const edit=original.replace('350 + len(pickle.dumps(pdf))','150 + len(pickle.dumps(pdf))');
assert.notEqual(edit,original);
const rows=[];
async function measure(version,round) {
  for(const file of paths)fs.copyFileSync(path.join(saved,file),path.join(work,file));
  const runtime=path.resolve(String(version),'extension');
  const engine=require(path.join(runtime,'core.js'));
  const py=python[version-8];
  const args=engine.staticArgs(work,'review');
  const runner=version===9?new engine.StaticReviewer(runtime):null;
  const out={version,round};
  async function once(kind) {
    const start=performance.now();
    const r=await (runner?runner.scan(py,args):engine.run(py,runtime,'static',args));
    out[kind]=+(performance.now()-start).toFixed(3);
    assert.equal(r.plugin_version,'0.'+version+'.0');
    assert.equal(r.files.length,6);
    assert.equal(r.status,'REVIEW');
    if(runner){
      out[kind+'Hits']=r.cache.hits;
      assert.equal(r.cache.hits,kind==='repeat'?6:kind==='edit'?5:0);
      // This test also loses a second check. With unbalanced residuals the
      // detector only asserts widening, so tighter and unknown both clear it.
      const flagged=r.predicate_changes.some(x=>x.path===paths[0]&&x.line===1373&&x.relation==='wider');
      assert.equal(flagged,kind!=='edit');
    }
    return r;
  }
  try {
    const first=await once('cold');
    const repeat=await once('repeat');
    assert.deepEqual(first.signals,repeat.signals);
    fs.writeFileSync(target,edit);
    const edited=await once('edit');
    if(runner){
      const uncached=await engine.run(py,runtime,'static',args);
      assert.deepEqual(edited.predicate_changes,uncached.predicate_changes);
      assert.deepEqual(edited.signals,uncached.signals);
    }
    fs.writeFileSync(target,original);
    const start=performance.now();
    const cli=JSON.parse(execFileSync(py,['-I','-B','-X','utf8','-m','scopeaudit','diff','--repo',work,'--witness','--json'],{encoding:'utf8',maxBuffer:32*1024**2,windowsHide:true}));
    out.cli=+(performance.now()-start).toFixed(3);
    assert.deepEqual(cli.predicate_changes,first.predicate_changes);
    assert.deepEqual(cli.findings,first.findings);
    rows.push(out);
  }finally{runner?.stop();}
}
(async()=>{
  for(let round=0;round<rounds;round++){
    for(const ver of round%2?[9,8]:[8,9])await measure(ver,round);
  }
  process.stdout.write(JSON.stringify(rows));
})().catch(e=>{console.error(e);process.exitCode=1;});
