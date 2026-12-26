'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const core = require('./core');

function activate(context) {
  const subscriptions=context.subscriptions;
  const config=()=>vscode.workspace.getConfiguration('scopeaudit');
  const diagnostics=vscode.languages.createDiagnosticCollection('scopeaudit');
  const events=new vscode.EventEmitter();
  const documents=new Map(), navigation=new Map();
  const snapshots=vscode.workspace.registerTextDocumentContentProvider('scopeaudit',{
    provideTextDocumentContent: async uri => {
      const info=documents.get(uri.toString());
      if (!info) return '该快照已过期。重新运行 ScopeAudit 即可。';
      if(info.text !== undefined) return info.text;
      return (await core.run(config().get('pythonPath'),context.extensionPath,'snapshot',
          [info.repo,info.commit,info.file])).source;
    }
  });
  let root, items=[], last, serial=0, source, priorityOnly=false, savedBranch='main';
  const worker=new core.StaticReviewer(context.extensionPath);
  const saves=new core.SavedReview(repo=>{
    if(source)return false;
    if(!vscode.workspace.isTrusted || !config().get('scanOnSave',false))return true;
    if(!(vscode.workspace.workspaceFolders||[]).some(w=>w.uri.fsPath===repo))return true;
    execute(repo,'static',core.staticArgs(repo,'review','HEAD',config().get('testRoots',[])),true)
      .catch(e=>vscode.window.setStatusBarMessage('ScopeAudit · '+String(e.message).slice(0,150),6000));
    return true;
  });
  function remember(uri,info) {
    documents.set(uri.toString(),info);
    if(documents.size>500)documents.delete(documents.keys().next().value);
    return uri;
  }
  const provider={
    onDidChangeTreeData:events.event,
    getTreeItem:v=>v,
    getChildren:()=>items.length?items:[new vscode.TreeItem('点击上方清单图标开始审查')]
  };
  const tree=vscode.window.createTreeView('scopeaudit.results',{treeDataProvider:provider,showCollapseAll:false});
  subscriptions.push(events,diagnostics,tree,snapshots);
  function clear() {
    serial++;source?.cancel();source=undefined;
    saves.clear();worker.stop();items=[];last=undefined;root=undefined;priorityOnly=false;
    documents.clear();
    navigation.clear();diagnostics.clear();tree.message=undefined;
    events.fire();
  }
  function guard(){
    if (!vscode.workspace.isTrusted) throw Error('请先确认工作区可信。');
  }
  async function folder() {
    guard();
    const workspaces=(vscode.workspace.workspaceFolders||[]).filter(f=>f.uri.scheme==='file');
    const active=vscode.window.activeTextEditor?.document.uri;
    const current=active && vscode.workspace.getWorkspaceFolder(active);
    const w=current || (workspaces.length===1?workspaces[0]:await vscode.window.showWorkspaceFolderPick());
    if (!w||w.uri.scheme!=='file') throw Error('请打开一个本地 Git 仓库的根目录。');
    if (!fs.existsSync(path.join(w.uri.fsPath,'.git')))throw Error('当前版本要求将 Git 仓库根目录作为 VS Code 工作区打开。');
    return w.uri.fsPath;
  }
  function currentUri(base,rel) {
    if (!core.rel(rel))throw Error('路径不在工作区内');
    const filename=path.join(base,rel);
    if(fs.existsSync(filename)){
      const real=path.relative(fs.realpathSync(base),fs.realpathSync(filename));
      if(real.startsWith('..'+path.sep)||real==='..'||path.isAbsolute(real))throw Error('文件链接指向工作区外');
    }
    return vscode.Uri.file(filename);
  }
  function virtual(run,repo,commit,file){
    const uri=vscode.Uri.from({scheme:'scopeaudit',path:'/'+commit.slice(0,12)+'/'+file,query:run});
    return remember(uri,{repo,commit,file});
  }
  async function show(uri,line){
    const doc=await vscode.workspace.openTextDocument(uri);
    const idx=Math.min(doc.lineCount-1,Math.max(0,(Number(line)||1)-1));
    await vscode.window.showTextDocument(doc,{selection:new vscode.Range(idx,0,idx,0),preview:true});
  }
  function entry(label,description,detail,icon,uri,line){
    const item=new vscode.TreeItem(label);
    item.description=description;
    item.tooltip=detail;
    item.iconPath=new vscode.ThemeIcon(icon);
    if(uri){
      const key=serial+':'+items.length;
      navigation.set(key,{uri,line});item.command={command:'scopeaudit.open',title:'查看证据',arguments:[key]};
    }else item.command={command:'scopeaudit.report',title:'查看报告'};
    items.push(item);
  }
  function targetOf(d,repo,r){
    const old=!!(r.deleted||(!r.line&&r.old_line));
    const uri=old?virtual(d.run_id,repo,d.base,r.path):
      d.head==='WORKTREE'?currentUri(repo,r.path):virtual(d.run_id,repo,d.head,r.path);
    return {old,uri,line:old?r.old_line:r.line};
  }
  function compareItem(item){
    guard();
    if(!last || !items.includes(item) || item.contextValue!=='scopeaudit.change')return;
    const r=item.signal;
    const before=virtual(last.run_id,root,last.base,r.path);
    const after=last.head==='WORKTREE'?currentUri(root,r.path):virtual(last.run_id,root,last.head,r.path);
    const i=Math.max(0,(r.line||r.old_line||1)-1);
    return vscode.commands.executeCommand('vscode.diff',before,after,'ScopeAudit · '+r.path,
      {preview:true,selection:new vscode.Range(i,0,i,0)});
  }
  async function jump(){
    guard();
    const d=last,repo=root;
    if(!d?.signals?.length)return vscode.window.showInformationMessage('请先运行一次有结果的静态审查。');
    const selected=await vscode.window.showQuickPick(d.signals.map(r=>({
      label:r.test||r.rule,description:r.path+' · '+(r.line||r.old_line||'—'),
      detail:r.rule+' · '+r.message,signal:r
    })),{placeHolder:'搜索全部提示，包括已过滤项目',matchOnDescription:true,matchOnDetail:true});
    if(selected&&last===d){
      const {uri,line}=targetOf(d,repo,selected.signal);return show(uri,line);
    }
  }
  function apply(repo,d) {
    const groups=new Map();
    const dirty=new Set(vscode.workspace.textDocuments.filter(x=>x.isDirty).map(x=>x.uri.toString()));
    navigation.clear();items=[];
    last=d;root=repo;
    if (d.command==='diff') {
      const changed=new Set(d.files.filter(f=>f.change==='modified').map(f=>f.path));
      for (const r of d.signals) {
        if(!core.rel(r.path))continue;
        const {old,uri,line}=targetOf(d,repo,r);
        const row=Math.max(0,(line||1)-1);
        const severity={high:vscode.DiagnosticSeverity.Warning,review:vscode.DiagnosticSeverity.Information,
          unknown:vscode.DiagnosticSeverity.Error,info:vscode.DiagnosticSeverity.Hint}[r.severity];
        const diagnostic=new vscode.Diagnostic(new vscode.Range(row,0,row,1),r.message+(r.test?' · '+r.test:''),severity);
        diagnostic.code=r.rule;
        diagnostic.source='ScopeAudit';
        if(!dirty.has(uri.toString())){
          if (!groups.has(uri.toString()))groups.set(uri.toString(),[uri,[]]);
          groups.get(uri.toString())[1].push(diagnostic);
        }
        if(items.length<300&&(!priorityOnly||core.matchesPriority(r))){
          entry(r.test||r.rule,(old?'旧 ':'')+path.basename(r.path)+' · '+(line||'—'),r.message,
            r.severity==='high'?'warning':r.severity==='unknown'?'error':r.direction?'arrow-up':'info',uri,line);
          const item=items[items.length-1];
          item.signal=r;
          if(changed.has(r.path)&&!d.snapshot)item.contextValue='scopeaudit.change';
        }
      }
      const count=priorityOnly?d.signals.filter(core.matchesPriority).length:d.signals.length;
      if(!items.length)entry(priorityOnly?'没有优先项，点击显示全部':'未发现静态信号','查看本次范围','当前筛选下没有可报告的提示。','check');
      if(!count&&priorityOnly)items[0].command={command:'scopeaudit.priority',title:'显示全部'};
      const where=d.focus?path.basename(d.focus):d.snapshot?'HEAD 快照':d.head==='INDEX'?'暂存区':d.head==='WORKTREE'?'工作区':'提交对比';
      tree.message=where+(d.baseline?.known?' · 已知 '+d.baseline.known:'')+(d.baseline?.ignored?' · 忽略 '+d.baseline.ignored:'')+' · '+(priorityOnly?'优先 '+count+' / ':'')+d.signals.length+' 条'+(count>300?'（前 300 条，可搜索全部）':'')+' · '+d.status;
    } else {
      tree.message='局部 '+d.status+' · 补偿 '+(d.search?.confirmed||0);
      for(const m of d.results) {
        entry(m.outcome,d.target+':'+m.line,m.change,'beaker',virtual(d.run_id,repo,d.head,d.target),m.line);
        for(const w of m.old_witnesses||[])entry('旧测试发现错误',w,w,'history');
        if(m.compensation){
          const c=m.compensation;
          entry(c.witness?'已确认补偿测试':c.status,c.witness||'查看搜索范围',
            '候选 '+c.candidate_count+'，已试 '+c.attempts.length,c.witness?'verified':'search',
            c.module?virtual(d.run_id,repo,d.head,c.module):null,c.witness_line||1);
          for (const attempt of c.attempts)entry(attempt.path,attempt.result,attempt.reasons.join(', '),'file-code',virtual(d.run_id,repo,d.head,attempt.path),1);
        }
      }
      if(!items.length)entry(d.reason,'查看本次范围','未完成足够的实测。','info');
    }
    const previous=[];
    diagnostics.forEach(uri=>{if(!groups.has(uri.toString()))previous.push([uri,undefined]);});
    diagnostics.set([...previous,...groups.values()].sort(([a],[b])=>a.toString().localeCompare(b.toString())));
    events.fire();
  }
  function report() {
    if (!last)return vscode.window.showInformationMessage('请先运行一次 ScopeAudit。');
    const uri=remember(vscode.Uri.from({scheme:'scopeaudit',path:'/ScopeAudit-'+last.run_id+'.txt'}),{text:core.reportText(last)});
    return show(uri,1);
  }
  async function execute(repo,mode,args,quiet=false) {
    guard();
    if(quiet && source)return;
    if(!quiet)saves.clear();
    if(root&&root!==repo)clear();
    source?.cancel();
    const local=new vscode.CancellationTokenSource();
    const turn=++serial;source=local;
    const previous=tree.message;
    const started=Date.now();
    tree.message=mode==='dynamic'?'正在复验，取消可停止…':last?'更新中 · 正显示上次结果':'正在扫描…';
    try {
      const d=await vscode.window.withProgress({
        location:quiet?vscode.ProgressLocation.Window:vscode.ProgressLocation.Notification,
        title:mode==='dynamic'?'ScopeAudit · 正在验证并查找替代测试':'ScopeAudit · 静态审查',cancellable:!quiet},
        async(_,token)=>{
          const sub=token.onCancellationRequested(()=>local.cancel());
          try {
            const python=config().get('pythonPath');
            if(mode==='static')return await worker.scan(python,args,local.token);
            return await core.run(python,context.extensionPath,mode,args,local.token);
          }
          finally{sub.dispose();}
        });
      if(turn!==serial||local.token.isCancellationRequested)return;
      if(mode==='dynamic')priorityOnly=false;
      d.elapsedMs=Date.now()-started;
      apply(repo,d);
      if(!quiet && mode==='dynamic')await report();
      if(!quiet && mode==='static'){
        if(d.status==='PARTIAL')vscode.window.showWarningMessage('ScopeAudit 部分文件未能分析，请查看报告。');
        else vscode.window.setStatusBarMessage('ScopeAudit · '+d.status+' · '+d.signals.length+' 条提示 · '+d.elapsedMs+' ms',7000);
      }
      return d;
    } catch(e) {
      if(turn!==serial)return;
      tree.message=last?'本次未完成 · 正显示上次结果':'未完成。请查看运行提示。';
      if(!local.token.isCancellationRequested)throw e;
    } finally {
      if(source===local){
        source=undefined;
        if(local.token.isCancellationRequested)tree.message=last?(previous||'上次结果'):'已取消';
        saves.flush();
      }
      local.dispose();
    }
  }
  async function review(mode,quiet=false){
    const repo=await folder();
    let base='HEAD';
    if (mode==='branch'){
      base=await vscode.window.showInputBox({title:'比较分支与当前 HEAD 的共同祖先',value:savedBranch,prompt:'仅审查提交，分支或提交必须在本地存在'});
      if(!base)return;
    }
    let file;
    if(mode==='file'){
      const doc=vscode.window.activeTextEditor?.document;
      if(!doc||doc.uri.scheme!=='file'||doc.languageId!=='python')throw Error('请打开已保存的 Python 测试文件。');
      if(doc.isDirty)throw Error('请先保存当前文件，避免显示磁盘旧版本。');
      file=path.relative(repo,doc.uri.fsPath).split(path.sep).join('/');
    }
    const result=await execute(repo,'static',core.staticArgs(repo,mode,base,config().get('testRoots',[]),file),quiet);
    if(mode==='branch'&&result)savedBranch=base;
    return result;
  }
  async function find() {
    const repo=await folder();
    const editor=vscode.window.activeTextEditor;
    if (!editor||editor.document.uri.scheme!=='file'||editor.document.languageId!=='python') throw Error('请在 Python 产品源码行上运行。');
    if (editor.document.isDirty) throw Error('请保存文件。动态验证只读取已提交内容。');
    const file=path.relative(repo,editor.document.uri.fsPath).split(path.sep).join('/');
    const line=editor.selection.active.line+1;
    if (!core.rel(file))throw Error('请选择仓库根目录内的普通文件。');
    const selector=await vscode.window.showInputBox({title:'选择起始测试范围',prompt:'输入相对测试文件或 nodeid，例如 tests/test_grade.py::test_boundary',ignoreFocusOut:true});
    if(!selector)return;
    const budget=config().get('searchBudget',2);
    const snapshot=await core.run(config().get('pythonPath'),context.extensionPath,'snapshot',[repo,'HEAD',file]);
    if(snapshot.source.replace(/\r\n/g,'\n')!==editor.document.getText().replace(/\r\n/g,'\n'))throw Error('当前文件与 HEAD 不同，请先核对提交和行号。');
    const args=core.proofArgs(repo,file,line,selector.trim(),budget,config().get('testRoots',[]),snapshot.revision);
    const confirm='执行已审查的代码';
    const answer=await vscode.window.showWarningMessage('运行 HEAD~1 和 HEAD 的测试？',{modal:true,
      detail:repo+' · '+snapshot.revision.slice(0,12)+'\n'+file+':'+line+' · '+selector+'\n将以当前账户权限执行所选测试及最多 '+budget+' 个额外测试模块，不隔离文件或网络。只在信任两个提交和依赖时继续。'},confirm);
    if(answer===confirm)return execute(repo,'dynamic',args);
  }
  function register(name,handler){
    subscriptions.push(vscode.commands.registerCommand('scopeaudit.'+name,async(...params)=>{
      try{return await handler(...params);}
      catch(e){vscode.window.showErrorMessage('ScopeAudit · '+String(e.message).slice(0,600));return undefined;}
    }));
  }
  for(const mode of ['review','staged','branch','snapshot','file']) register(mode,()=>review(mode));
  register('find',()=>find());
  register('report',()=>report());
  register('compare',compareItem);
  register('jump',jump);
  register('priority',()=>{
    if(!last?.signals||source)return;
    priorityOnly=!priorityOnly;apply(root,last);
  });
  register('clear',()=>clear());
  register('open',key=>{const dest=navigation.get(key);return dest&&show(dest.uri,dest.line);});
  subscriptions.push(vscode.workspace.onDidSaveTextDocument(doc=>{
    if(!vscode.workspace.isTrusted||doc.uri.scheme!=='file'||!config().get('scanOnSave',false))return;
    if(doc.languageId!=='python'&&!['scopeaudit.toml','pyproject.toml','scopeaudit-baseline.json'].includes(path.basename(doc.uri.fsPath)))return;
    const folder=vscode.workspace.getWorkspaceFolder(doc.uri);
    if(folder?.uri.scheme==='file'&&fs.existsSync(path.join(folder.uri.fsPath,'.git')))saves.schedule(folder.uri.fsPath);
  }),vscode.workspace.onDidChangeTextDocument(ev=>{
    if(root && ev.contentChanges.length && ev.document.uri.scheme==='file')diagnostics.delete(ev.document.uri);
  }),vscode.workspace.onDidChangeConfiguration(e=>{
    if(e.affectsConfiguration('scopeaudit.pythonPath')||e.affectsConfiguration('scopeaudit.testRoots'))clear();
    else if(!config().get('scanOnSave',false))saves.clear();
  }),vscode.workspace.onDidChangeWorkspaceFolders(clear),{dispose:clear});
  return {getReport:()=>last,getItems:()=>items};
}
module.exports={activate};
