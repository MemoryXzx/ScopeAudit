'use strict';
const {msg}=require('./locale');
const path = require('node:path');
const {spawn} = require('node:child_process');

function rel(value) {
  return typeof value === 'string' && value.length > 0 && !/[\0-\x1f\\:]/.test(value) &&
    value.split('/').every(s => s && s !== '..' && s !== '.' && s.toLowerCase() !== '.git');
}

function interpreter(setting) {
  if (!setting) return process.platform === 'win32' ? 'python' : 'python3';
  if (!path.isAbsolute(setting) || /[\0\r\n]/.test(setting) || /\.(cmd|bat|ps1)$/i.test(setting)) {
    throw Error(msg("Use an absolute Python executable path in ScopeAudit user settings."));
  }
  return setting;
}

function cleanEnv(){
  const env = {...process.env};
  for(const key of Object.keys(env)){
    if (/^(PYTHON|GIT_|PYTEST_|COVERAGE_|NODE_OPTIONS)/i.test(key)) delete env[key];
  }
  return env;
}

function terminate(child){
  if(child.exitCode!==null || child.signalCode!==null)return;
  if(process.platform==='win32' && child.pid){
    const killer=spawn(path.join(process.env.SystemRoot||'C:\\Windows','System32','taskkill.exe'),
      ['/PID',String(child.pid),'/T','/F'],{shell:false,windowsHide:true,stdio:'ignore'});
    killer.on('error',()=>child.kill());
  }else child.kill();
}

function run(python, runtime, mode, args, token) {
  const dynamic = mode === 'dynamic';
  const prefix = dynamic ? ['-I','-B'] : ['-I','-S','-B'];
  const env=cleanEnv();
  return new Promise((resolve,reject) => {
    const child=spawn(interpreter(python), [...prefix,'-X','utf8',path.join(runtime,'engine.py'),mode,...args],
      {cwd:runtime,env,shell:false,windowsHide:true,stdio:['ignore','pipe','pipe']});
    let length=0, stderr='', trouble='', finished=false;
    const data=[];
    function stop(reason) {
      if (finished || trouble) return;
      trouble=reason;
      terminate(child);
    }
    const timeout=setTimeout(()=>stop(msg("Review stopped after the time limit.")),dynamic ? 600000 : 90000);
    const cancel=token?.onCancellationRequested(()=>stop(msg("Cancelled.")));
    if (token?.isCancellationRequested) stop(msg("Cancelled."));
    child.on('error',e=>{trouble=msg("Cannot start Python 3.11+. Check scopeaudit.pythonPath.")+e.message;});
    child.stdout.on('data',chunk=>{
      length+=chunk.length;
      if (length>32*1024*1024) stop(msg("Report exceeds 32 MiB. Reduce the review scope."));
      else data.push(chunk);
    });
    child.stderr.on('data',chunk=>{if (stderr.length<3000) stderr+=chunk.toString('utf8');});
    child.on('close',code=>{
      finished=true;clearTimeout(timeout);cancel?.dispose();
      if (trouble) return reject(Error(trouble));
      try {
        const report=JSON.parse(Buffer.concat(data).toString('utf8'));
        if (report.status==='ERROR') return reject(Error(String(report.error)));
        if (![0,1,2].includes(code)) throw Error('exit '+code);
        return resolve(report);
      } catch (err) {reject(Error(msg("Could not read the ScopeAudit result.")+(stderr || err.message).slice(0,500)));}
    });
  });
}

function staticArgs(repo,mode,base,roots=[],file) {
  const args=['--repo',repo,'--base',base||'HEAD'];
  if(mode==='staged')args.push('--staged');
  if(mode==='snapshot')args.push('--snapshot');
  if(mode==='file'){
    if(!rel(file)||!file.endsWith('.py')) throw Error(msg("Open a Python test file first."));
    args.push('--file',file);
  }
  if(mode==='branch')args.push('--head','HEAD','--merge-base');
  for(const root of roots){if(!rel(root))throw Error(msg("Invalid test directory."));args.push('--test-root',root);}
  return args;
}

function proofArgs(repo,file,line,selector,budget,roots=[],commit='HEAD') {
  if(!/^(?:HEAD|[a-f0-9]{40}|[a-f0-9]{64})$/.test(commit))throw Error(msg("Invalid commit."));
  if (!rel(file)||!file.endsWith('.py')||!Number.isInteger(line)||line<1) throw Error(msg("Choose a mutable line in the implementation."));
  if(!selector || selector.startsWith('-') || selector.startsWith('@') || /[\0\r\n]/.test(selector) || !rel(selector.split('::')[0]))throw Error(msg("Enter a test file, directory or node ID inside this repository."));
  if(!Number.isInteger(budget)||budget<1||budget>10)throw Error(msg("Search budget must be between 1 and 10."));
  const args=['prove','--repo',repo,'--base',commit+'~1','--head',commit,'--target',file+':'+line,'--select',selector,
    '--max-mutants','1','--timeout','45','--compensate','--search-limit',String(budget),'--trust','--json'];
  for(const root of roots){if(!rel(root))throw Error(msg("Invalid test directory."));args.push('--test-root',root);}
  return args;
}

function guardArgs(repo,action,roots=[],data=[],trace=false,parallel=false) {
  if(!['start','check','prove','clear','status'].includes(action))throw Error(msg("Invalid guard action."));
  const args=['guard',action,'--repo',repo,'--json'];
  if(action==='start'){
    for(const root of roots){
      if(!rel(root)||root.startsWith('-'))throw Error(msg("Invalid test directory."));
      args.push('--test-root',root);
    }
  }
  if(action==='start'){
    for(const root of data){
      if(!rel(root)||root.startsWith('-')||root.split('/').some(part=>part.startsWith('.')))throw Error(msg("Invalid test directory."));
      args.push('--fixture-root',root);
    }
  }
  if(action==='prove'&&trace)args.push('--trace');
  if(action==='prove'&&parallel)args.push('--parallel');
  if(action==='prove')args.push('--max-mutants','4','--stop-on-loss','--compensate','--search-limit','2');
  return args;
}

function savedRef(d) {
  if(!d.guard)return d.base;
  if(!/^[a-f0-9]{64}$/.test(d.guard.snapshot_id) || !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(d.guard.name))
    throw Error(msg("Invalid guard snapshot."));
  return 'GUARD/'+d.guard.name+'@'+d.guard.snapshot_id;
}

function canVerify(plan,trace){
  if(!plan?.guard || plan.mode!=='plan' || plan.runs!==0)return false;
  if(plan.status==='PLANNED')return true;
  // Discovery can find a dynamic call even if there is no static target.
  return !!trace && plan.status==='INCONCLUSIVE' && plan.reason==='no_supported_target'
    && plan.auto?.trace?.state==='requires_trust' && plan.signals?.length>0;
}

function fixtureNotice(d){
  const paths=d.guard?.fixture_roots||[];
  return paths.length?msg("Included fixture paths · ")+paths.join(', '):msg("Only Python files and root test settings are copied. Data files are omitted.");
}

function reportText(d) {
  const lines=['# ScopeAudit '+d.plugin_version+' · '+d.status,'',d.base+' → '+d.head,''];
  if(d.guard)lines.push(msg("Saved test snapshot · ")+d.guard.name+' · '+d.guard.protected_files+msg(" protected files"),'');
  if(d.auto){
    lines.push(msg("Experimental automatic verification"));
    lines.push(d.mode==='plan'?msg("Static plan. No tests ran."):msg("Only the selected tests and faults were exercised."),d.reason,'');
    for(const s of d.auto.selected){
      lines.push(s.target+':'+s.line+' · '+s.function+' · '+s.change+(s.return_values?' '+s.return_values.join(' → '):''),
        '  '+s.selectors.join(', '),'  '+s.reasons.join(', '),'  '+(s.chain||[]).join(' → '));
    }
    for(const g of d.groups){
      for(const m of g.results){
        lines.push(g.target+':'+m.line+' · '+m.outcome+' · '+m.old+' → '+m.new);
        if(m.compensation)lines.push(m.compensation.status+' · '+(m.compensation.witness||msg("No independent witness confirmed.")));
      }
    }
    lines.push('', d.auto.unplanned.length+msg(" findings outside this plan"),fixtureNotice(d));
    return lines.join('\n');
  }
  if (d.command==='diff') {
    lines.push(msg("Static review. No project tests were executed."),'');
    if(d.baseline)lines.push(msg("New ")+d.baseline.new+msg(" · Known ")+d.baseline.known+msg(" · Ignored ")+d.baseline.ignored+' · '+d.baseline.state);
    if(d.policy)lines.push(msg("Policy ")+d.policy.source+' · '+d.policy.fail_on);
    if(d.baseline?.state==='different_mode')lines.push(msg("Baseline mode differs. No known issues were suppressed."));
    if(d.baseline?.unmatched)lines.push(msg("There are ")+d.baseline.unmatched+msg(" unmatched entries. Verify the scope before updating the baseline."));
    if(d.focus)lines.push(msg("Only reviewing ")+d.focus+msg(", without cross-file moves."));
    if(d.snapshot)lines.push(msg("Committed snapshot only. No historical comparison."));
    if(d.cache)lines.push(msg("Reused ")+d.cache.hits+msg(" files. Analyzed ")+d.cache.misses+msg(" files."),'');
    if(d.guard?.changed_fixtures?.length)lines.push(msg('Fixture data changed.'));
    if(d.guard?.policy_changed?.length)lines.push(msg("Settings changed. The saved policy is still in use."));
    for (const r of d.signals||[]) {
      if(r.bounds)lines.push('x '+r.bounds.join(' → x '));
      if(r.mock_history)lines.push(r.mock_history.before+' → '+r.mock_history.after);
      lines.push('['+r.severity+'] '+r.rule+' · '+r.path+' '+(r.line||msg("Old line ")+(r.old_line||'–')),r.test||'',r.message,'');
    }
    if(!d.signals?.length)lines.push(msg("No new static findings. Check the review scope."));
    for(const key of ['known','ignored'])for(const s of d[key]||[])lines.push('['+key+'] '+s.path+' '+(s.line||s.old_line||'–')+' '+s.test+' · '+s.rule);
  } else {
    lines.push(msg("Initial test scope: ")+d.selector.join(', '),msg("Target: ")+d.target,'');
    lines.push(msg("This result is local to the selected scope. The search cannot prove a repository-wide loss."),d.reason,'');
    for (const r of d.results||[]) {
      lines.push('L'+r.line+' '+r.change+' · '+r.outcome,...(r.old_witnesses||[]).map(w=>msg("Old failure: ")+w));
      const c=r.compensation;
      if (c) {
        lines.push(msg("Compensation search: ")+c.status,c.witness?msg("Confirmed in isolation: ")+c.witness:msg("No independent witness confirmed."));
        for(const a of c.attempts)lines.push('  '+a.path+' · '+a.result+' · '+a.reasons.join(', '));
      }
    }
    if (d.search) lines.push('', msg("Search cost: ")+d.search.runs+msg(" processes, ")+d.search.case_reports+msg(" test records."));
  }
  return lines.join('\n');
}
module.exports={rel,run,interpreter,staticArgs,proofArgs,reportText,guardArgs,savedRef,fixtureNotice,canVerify};


// The helper owns one static request at a time. No listening socket, shell,
// project paths on sys.path or dynamic proof command in this process.
class StaticReviewer {
  constructor(runtime, idleMs=45000) {
    this.runtime=runtime;
    this.idleMs=idleMs;
  }
  stop(reason=msg("Cancelled.")){
    clearTimeout(this.idle);
    const proc=this.proc;
    this.proc=undefined;
    this.pending?.finish(Error(reason));
    if(proc){
      if(proc.busy)terminate(proc.child);
      else{
        proc.child.stdin.end();
        const fallback=setTimeout(()=>terminate(proc.child),1200);
        fallback.unref();
        proc.child.once('close',()=>clearTimeout(fallback));
      }
    }
  }
  launch(exe,repo){
    const child=spawn(exe,['-I','-S','-B','-X','utf8',path.join(this.runtime,'engine.py'),'serve'],
      {cwd:this.runtime,env:cleanEnv(),shell:false,windowsHide:true,stdio:['pipe','pipe','pipe']});
    const proc={child,exe,repo,busy:false};
    this.proc=proc;
    let stderr='';
    const broken=msg=>{if(this.proc===proc)this.stop(msg);};
    child.on('error',()=>broken(msg("Cannot start Python 3.11+. Check scopeaudit.pythonPath.")));
    child.stdin.on('error',()=>broken(msg("The review process stopped. Retry the scan.")));
    child.stderr.on('data',b=>{if(stderr.length<800)stderr+=b.toString('utf8');});
    child.on('close',()=>broken(msg("Review process stopped. ")+stderr.slice(-400)));
    child.stdout.on('data',buf=>{
      if(this.proc!==proc || !this.pending)return;
      const job=this.pending;
      job.length+=buf.length;
      if(job.length>32*1024*1024)return broken(msg("Report exceeds 32 MiB. Reduce the review scope."));
      job.parts.push(buf);
      if(!buf.includes(10))return;
      let data;
      try {data=JSON.parse(Buffer.concat(job.parts).toString('utf8'));}
      catch{return broken(msg("Could not read the static review report."));}
      proc.busy=false;
      job.finish(data.status==='ERROR'?Error(String(data.error)):null,data);
      this.idle=setTimeout(()=>{if(this.proc===proc)this.stop();},this.idleMs);
      this.idle.unref();
    });
    return proc;
  }
  async scan(python,args,token){
    if(token?.isCancellationRequested)throw Error(msg("Cancelled."));
    if(args[0]!=='--repo'||!args[1]||args.includes('--trust')||args.includes('--workflow'))throw Error(msg("Expected a read-only review."));
    const exe=interpreter(python);
    clearTimeout(this.idle);
    if(this.pending||!this.proc||this.proc.exe!==exe||this.proc.repo!==args[1])this.stop();
    const proc=this.proc||this.launch(exe,args[1]);
    proc.busy=true;
    return new Promise((resolve,reject)=>{
      let listener;
      const timeout=setTimeout(()=>{if(this.proc===proc)this.stop(msg("Static review timed out. Try the current file."));},90000);
      const job={parts:[],length:0,finish:(err,data)=>{
        if(this.pending!==job)return;
        clearTimeout(timeout);listener?.dispose();this.pending=undefined;
        if(err)reject(err);else resolve(data);
      }};
      this.pending=job;
      listener=token?.onCancellationRequested(()=>{if(this.pending===job)this.stop();});
      if(token?.isCancellationRequested){this.stop();return;}
      proc.child.stdin.write(JSON.stringify(args)+'\n');
    });
  }
}

// One trailing save survives a manual review, even when its debounce timer
// expires while the previous run is still busy.
class SavedReview {
  constructor(accept,delay=350){this.accept=accept;this.delay=delay;}
  schedule(repo){
    this.clear();
    this.repo=repo;
    this.timer=setTimeout(()=>{this.timer=undefined;this.flush();},this.delay);
  }
  flush(){
    if(!this.timer && this.repo && this.accept(this.repo))this.repo=undefined;
  }
  clear(){
    clearTimeout(this.timer);this.timer=undefined;this.repo=undefined;
  }
}

function matchesPriority(item){
  return item.priority===true||item.severity==='high'||item.severity==='unknown';
}

Object.assign(module.exports,{StaticReviewer,SavedReview,matchesPriority});
