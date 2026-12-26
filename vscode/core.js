'use strict';
const path = require('node:path');
const {spawn} = require('node:child_process');

function rel(value) {
  return typeof value === 'string' && value.length > 0 && !/[\0-\x1f\\:]/.test(value) &&
    value.split('/').every(s => s && s !== '..' && s !== '.' && s.toLowerCase() !== '.git');
}

function interpreter(setting) {
  if (!setting) return process.platform === 'win32' ? 'python' : 'python3';
  if (!path.isAbsolute(setting) || /[\0\r\n]/.test(setting) || /\.(cmd|bat|ps1)$/i.test(setting)) {
    throw Error('请在 ScopeAudit 的用户设置中使用 Python 可执行文件的绝对路径。');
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
    const timeout=setTimeout(()=>stop('运行超时，已停止本次审查。'),dynamic ? 600000 : 90000);
    const cancel=token?.onCancellationRequested(()=>stop('已取消。'));
    if (token?.isCancellationRequested) stop('已取消。');
    child.on('error',e=>{trouble='无法启动 Python 3.11+，请检查 scopeaudit.pythonPath。'+e.message;});
    child.stdout.on('data',chunk=>{
      length+=chunk.length;
      if (length>32*1024*1024) stop('报告超过 32 MiB，请缩小范围。');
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
      } catch (err) {reject(Error('未能读取 ScopeAudit 结果。'+(stderr || err.message).slice(0,500)));}
    });
  });
}

function staticArgs(repo,mode,base,roots=[],file) {
  const args=['--repo',repo,'--base',base||'HEAD'];
  if(mode==='staged')args.push('--staged');
  if(mode==='snapshot')args.push('--snapshot');
  if(mode==='file'){
    if(!rel(file)||!file.endsWith('.py')) throw Error('请先打开一个 Python 测试文件。');
    args.push('--file',file);
  }
  if(mode==='branch')args.push('--head','HEAD','--merge-base');
  for(const root of roots){if(!rel(root))throw Error('无效测试目录');args.push('--test-root',root);}
  return args;
}

function proofArgs(repo,file,line,selector,budget,roots=[],commit='HEAD') {
  if(!/^(?:HEAD|[a-f0-9]{40}|[a-f0-9]{64})$/.test(commit))throw Error('无效提交');
  if (!rel(file)||!file.endsWith('.py')||!Number.isInteger(line)||line<1) throw Error('请选择产品代码的可变异行。');
  if(!selector || selector.startsWith('-') || selector.startsWith('@') || /[\0\r\n]/.test(selector) || !rel(selector.split('::')[0]))throw Error('请输入仓库内的测试文件、目录或 nodeid。');
  if(!Number.isInteger(budget)||budget<1||budget>10)throw Error('搜索预算应在 1–10 之间。');
  const args=['prove','--repo',repo,'--base',commit+'~1','--head',commit,'--target',file+':'+line,'--select',selector,
    '--max-mutants','1','--timeout','45','--compensate','--search-limit',String(budget),'--trust','--json'];
  for(const root of roots){if(!rel(root))throw Error('无效测试目录');args.push('--test-root',root);}
  return args;
}

function reportText(d) {
  const lines=['# ScopeAudit '+d.plugin_version+' · '+d.status,'',d.base+' → '+d.head,''];
  if (d.command==='diff') {
    lines.push('静态分析，未执行仓库代码。','');
    if(d.baseline)lines.push('新增 '+d.baseline.new+' · 已知 '+d.baseline.known+' · 忽略 '+d.baseline.ignored+' · '+d.baseline.state);
    if(d.policy)lines.push('配置 '+d.policy.source+' · '+d.policy.fail_on);
    if(d.baseline?.state==='different_mode')lines.push('基线属于另一种模式，本次没有隐藏任何问题。');
    if(d.baseline?.unmatched)lines.push('有 '+d.baseline.unmatched+' 条记录未匹配。确认范围一致后再更新基线。');
    if(d.focus)lines.push('只检查 '+d.focus+'，不含跨文件迁移。');
    if(d.snapshot)lines.push('仅查看已提交快照，不对比历史。');
    if(d.cache)lines.push('本轮复用 '+d.cache.hits+' 个文件，重新分析 '+d.cache.misses+' 个文件。','');
    for (const r of d.signals||[]) {
      lines.push('['+r.severity+'] '+r.rule+' · '+r.path+' '+(r.line||'旧行 '+(r.old_line||'–')),r.test||'',r.message,'');
    }
    if(!d.signals?.length)lines.push('没有新增静态提示。请留意当前扫描范围。');
    for(const key of ['known','ignored'])for(const s of d[key]||[])lines.push('['+key+'] '+s.path+' '+(s.line||s.old_line||'–')+' '+s.test+' · '+s.rule);
  } else {
    lines.push('本地选择范围：'+d.selector.join(', '),'目标：'+d.target,'');
    lines.push('局部结论只对这次比较成立。未找到补偿用例不能说明整个项目失去保护。',d.reason,'');
    for (const r of d.results||[]) {
      lines.push('L'+r.line+' '+r.change+' · '+r.outcome,...(r.old_witnesses||[]).map(w=>'旧版失败　'+w));
      const c=r.compensation;
      if (c) {
        lines.push('补偿搜索　'+c.status,c.witness?'独立复验通过　'+c.witness:'没有确认独立替代测试');
        for(const a of c.attempts)lines.push('  '+a.path+' · '+a.result+' · '+a.reasons.join(', '));
      }
    }
    if (d.search) lines.push('', '搜索开销　'+d.search.runs+' 个进程，'+d.search.case_reports+' 条用例记录。');
  }
  return lines.join('\n');
}
module.exports={rel,run,interpreter,staticArgs,proofArgs,reportText};


// The helper owns one static request at a time. No listening socket, shell,
// project paths on sys.path or dynamic proof command in this process.
class StaticReviewer {
  constructor(runtime, idleMs=45000) {
    this.runtime=runtime;
    this.idleMs=idleMs;
  }
  stop(reason='已取消。'){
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
    child.on('error',()=>broken('无法启动 Python 3.11+，请检查 scopeaudit.pythonPath。'));
    child.stdin.on('error',()=>broken('静态分析进程已退出，请重试。'));
    child.stderr.on('data',b=>{if(stderr.length<800)stderr+=b.toString('utf8');});
    child.on('close',()=>broken('静态分析进程已退出。'+stderr.slice(-400)));
    child.stdout.on('data',buf=>{
      if(this.proc!==proc || !this.pending)return;
      const job=this.pending;
      job.length+=buf.length;
      if(job.length>32*1024*1024)return broken('报告超过 32 MiB，请缩小范围。');
      job.parts.push(buf);
      if(!buf.includes(10))return;
      let data;
      try {data=JSON.parse(Buffer.concat(job.parts).toString('utf8'));}
      catch{return broken('无法读取静态审查报告。');}
      proc.busy=false;
      job.finish(data.status==='ERROR'?Error(String(data.error)):null,data);
      this.idle=setTimeout(()=>{if(this.proc===proc)this.stop();},this.idleMs);
      this.idle.unref();
    });
    return proc;
  }
  async scan(python,args,token){
    if(token?.isCancellationRequested)throw Error('已取消。');
    if(args[0]!=='--repo'||!args[1]||args.includes('--trust')||args.includes('--workflow'))throw Error('预期只读审查。');
    const exe=interpreter(python);
    clearTimeout(this.idle);
    if(this.pending||!this.proc||this.proc.exe!==exe||this.proc.repo!==args[1])this.stop();
    const proc=this.proc||this.launch(exe,args[1]);
    proc.busy=true;
    return new Promise((resolve,reject)=>{
      let listener;
      const timeout=setTimeout(()=>{if(this.proc===proc)this.stop('静态审查超时，请尝试只审查当前文件。');},90000);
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
