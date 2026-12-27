'use strict';
const {msg, setLanguage, language}=require('./locale');
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const core = require('./core');

function activate(context) {
  const subscriptions=context.subscriptions;
  const config=()=>vscode.workspace.getConfiguration('scopeaudit');
  const readLanguage=()=>setLanguage(config().get('language','auto'),vscode.env.language);
  readLanguage();
  const diagnostics=vscode.languages.createDiagnosticCollection('scopeaudit');
  const events=new vscode.EventEmitter();
  const documents=new Map(), navigation=new Map();
  const snapshots=vscode.workspace.registerTextDocumentContentProvider('scopeaudit',{
    provideTextDocumentContent: async uri => {
      const info=documents.get(uri.toString());
      if (!info) return msg("This snapshot has expired. Run ScopeAudit again.");
      if(info.text !== undefined) return info.text;
      return (await core.run(config().get('pythonPath'),context.extensionPath,'snapshot',
          [info.repo,info.commit,info.file])).source;
    }
  });
  let root, items=[], last, serial=0, source, priorityOnly=false, savedBranch='main';
  const worker=new core.StaticReviewer(context.extensionPath);
  const saves=new core.SavedReview(repo=>{
    if(source)return false;
    // An ordinary save check must not replace an active protection review with a HEAD diff.
    if(last?.guard && root===repo)return true;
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
    getChildren:()=>items.length?items:[new vscode.TreeItem(msg("Select the checklist above to start a review."))]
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
    if (!vscode.workspace.isTrusted) throw Error(msg("Trust this workspace before using ScopeAudit."));
  }
  async function folder() {
    guard();
    const workspaces=(vscode.workspace.workspaceFolders||[]).filter(f=>f.uri.scheme==='file');
    const active=vscode.window.activeTextEditor?.document.uri;
    const current=active && vscode.workspace.getWorkspaceFolder(active);
    const w=current || (workspaces.length===1?workspaces[0]:await vscode.window.showWorkspaceFolderPick());
    if (!w||w.uri.scheme!=='file') throw Error(msg("Open the root of a local Git repository."));
    if (!fs.existsSync(path.join(w.uri.fsPath,'.git')))throw Error(msg("Open the repository root as your VS Code workspace."));
    return w.uri.fsPath;
  }
  function currentUri(base,rel) {
    if (!core.rel(rel))throw Error(msg("Path is outside the workspace."));
    const filename=path.join(base,rel);
    if(fs.existsSync(filename)){
      const real=path.relative(fs.realpathSync(base),fs.realpathSync(filename));
      if(real.startsWith('..'+path.sep)||real==='..'||path.isAbsolute(real))throw Error(msg("This link points outside the workspace."));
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
      navigation.set(key,{uri,line});item.command={command:'scopeaudit.open',title:msg("View evidence"),arguments:[key]};
    }else item.command={command:'scopeaudit.report',title:msg("Open report")};
    items.push(item);
  }
  function targetOf(d,repo,r){
    const old=!!(r.deleted||(!r.line&&r.old_line));
    const uri=old?virtual(d.run_id,repo,core.savedRef(d),r.path):
      d.head==='WORKTREE'?currentUri(repo,r.path):virtual(d.run_id,repo,d.head,r.path);
    return {old,uri,line:old?r.old_line:r.line};
  }
  function compareItem(item){
    guard();
    if(!last || !items.includes(item) || item.contextValue!=='scopeaudit.change')return;
    const r=item.signal;
    const before=virtual(last.run_id,root,core.savedRef(last),r.path);
    const after=last.head==='WORKTREE'?currentUri(root,r.path):virtual(last.run_id,root,last.head,r.path);
    const i=Math.max(0,(r.line||r.old_line||1)-1);
    return vscode.commands.executeCommand('vscode.diff',before,after,'ScopeAudit · '+r.path,
      {preview:true,selection:new vscode.Range(i,0,i,0)});
  }
  async function jump(){
    guard();
    const d=last,repo=root;
    if(!d?.signals?.length)return vscode.window.showInformationMessage(msg("Run a static review with findings first."));
    const selected=await vscode.window.showQuickPick(d.signals.map(r=>({
      label:r.test||r.rule,description:r.path+' · '+(r.line||r.old_line||'—'),
      detail:r.rule+' · '+r.message,signal:r
    })),{placeHolder:msg("Search all findings, including filtered results"),matchOnDescription:true,matchOnDetail:true});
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
        if(r.call_path && core.rel(r.call_path) && r.call_line>0){
          const caller=d.head==='WORKTREE'?currentUri(repo,r.call_path):virtual(d.run_id,repo,d.head,r.call_path);
          diagnostic.relatedInformation=[new vscode.DiagnosticRelatedInformation(
            new vscode.Location(caller,new vscode.Position(r.call_line-1,0)),r.caller||msg("Caller"))];
        }
        if(!dirty.has(uri.toString())){
          if (!groups.has(uri.toString()))groups.set(uri.toString(),[uri,[]]);
          groups.get(uri.toString())[1].push(diagnostic);
        }
        if(items.length<300&&(!priorityOnly||core.matchesPriority(r))){
          entry(r.test||r.rule,(old?msg("Old "):'')+path.basename(r.path)+' · '+(line||'—'),r.message,
            r.severity==='high'?'warning':r.severity==='unknown'?'error':r.direction?'arrow-up':'info',uri,line);
          const item=items[items.length-1];
          item.signal=r;
          if(changed.has(r.path)&&!d.snapshot)item.contextValue='scopeaudit.change';
        }
      }
      const count=priorityOnly?d.signals.filter(core.matchesPriority).length:d.signals.length;
      if(d.guard?.changed_fixtures?.length)entry(msg('Fixture data changed.'),d.guard.changed_fixtures.join(', '),msg('Open report'),'warning');
      if(d.guard?.policy_changed?.length)entry(msg("Settings changed. The saved policy is still in use."),d.guard.policy_changed.join(', '),msg("Open report"),'warning');
      if(!items.length)entry(priorityOnly?msg("No priority findings. Show all"):msg("No static findings"),msg("Check review scope"),msg("No findings match the active filter."),'check');
      if(!count&&priorityOnly)items[0].command={command:'scopeaudit.priority',title:msg("Show all")};
      const where=d.guard?msg("Saved test snapshot · ")+d.guard.name:d.focus?path.basename(d.focus):d.snapshot?msg("HEAD snapshot"):d.head==='INDEX'?msg("Staged changes"):d.head==='WORKTREE'?msg("Working tree"):msg("Commit comparison");
      tree.message=where+(d.baseline?.known?msg(" · Known ")+d.baseline.known:'')+(d.baseline?.ignored?msg(" · Ignored ")+d.baseline.ignored:'')+' · '+(priorityOnly?msg("Priority ")+count+' / ':'')+d.signals.length+msg(" findings")+(count>300?msg(" (first 300 shown, search covers all)"):'')+' · '+d.status;
    } else if(d.auto) {
      tree.message=msg("Saved test snapshot · ")+d.status+' · '+d.auto.selected.length+msg(" planned faults");
      for(const s of d.auto.selected){
        if(core.rel(s.target))entry(s.function,s.target+':'+s.line,s.change+' · '+s.reasons.join(', '),'beaker',currentUri(repo,s.target),s.line);
      }
      for(const g of d.groups)for(const m of g.results){
        entry(m.outcome,g.target+':'+m.line,m.change,'history',currentUri(repo,g.target),m.line);
        if(m.compensation?.witness)entry(msg("Confirmed compensating test"),m.compensation.witness,m.compensation.status,'verified');
      }
      if(!items.length)entry(d.reason,msg("Check review scope"),msg("Not enough runtime evidence."),'info');
    } else {
      tree.message=msg("Local ")+d.status+msg(" · Compensated ")+(d.search?.confirmed||0);
      for(const m of d.results) {
        entry(m.outcome,d.target+':'+m.line,m.change,'beaker',virtual(d.run_id,repo,d.head,d.target),m.line);
        for(const w of m.old_witnesses||[])entry(msg("The previous tests caught the fault"),w,w,'history');
        if(m.compensation){
          const c=m.compensation;
          entry(c.witness?msg("Confirmed compensating test"):c.status,c.witness||msg("Inspect search scope"),
            msg("Candidates ")+c.candidate_count+msg(", tried ")+c.attempts.length,c.witness?'verified':'search',
            c.module?virtual(d.run_id,repo,d.head,c.module):null,c.witness_line||1);
          for (const attempt of c.attempts)entry(attempt.path,attempt.result,attempt.reasons.join(', '),'file-code',virtual(d.run_id,repo,d.head,attempt.path),1);
        }
      }
      if(!items.length)entry(d.reason,msg("Check review scope"),msg("Not enough runtime evidence."),'info');
    }
    const previous=[];
    diagnostics.forEach(uri=>{if(!groups.has(uri.toString()))previous.push([uri,undefined]);});
    diagnostics.set([...previous,...groups.values()].sort(([a],[b])=>a.toString().localeCompare(b.toString())));
    events.fire();
  }
  function report() {
    if (!last)return vscode.window.showInformationMessage(msg("Run ScopeAudit first."));
    const uri=remember(vscode.Uri.from({scheme:'scopeaudit',path:'/ScopeAudit-'+last.run_id+'.txt'}),{text:core.reportText(last)});
    return show(uri,1);
  }
  async function execute(repo,mode,args,quiet=false) {
    guard();
    args=[...args,'--lang',language()];
    if(quiet && source)return;
    if(!quiet)saves.clear();
    if(root&&root!==repo)clear();
    source?.cancel();
    const local=new vscode.CancellationTokenSource();
    const turn=++serial;source=local;
    const previous=tree.message;
    const started=Date.now();
    tree.message=mode==='dynamic'?msg("Running paired tests. Cancel to stop…"):last?msg("Refreshing · Showing previous results"):msg("Reviewing…");
    try {
      const d=await vscode.window.withProgress({
        location:quiet?vscode.ProgressLocation.Window:vscode.ProgressLocation.Notification,
        title:mode==='dynamic'?msg("ScopeAudit · Verifying changes and checking other tests"):msg("ScopeAudit · Static review"),cancellable:!quiet},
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
      if(!quiet && (mode==='dynamic'||d.auto))await report();
      if(!quiet && (mode==='static'||(mode==='guard'&&!d.auto))){
        if(d.status==='PARTIAL')vscode.window.showWarningMessage(msg("ScopeAudit could not analyze every file. See the report."));
        else vscode.window.setStatusBarMessage('ScopeAudit · '+d.status+' · '+d.signals.length+msg(" findings · ")+d.elapsedMs+' ms',7000);
      }
      return d;
    } catch(e) {
      if(turn!==serial)return;
      tree.message=last?msg("Review incomplete · Showing previous results"):msg("Incomplete. Check the report.");
      if(!local.token.isCancellationRequested)throw e;
    } finally {
      if(source===local){
        source=undefined;
        if(local.token.isCancellationRequested)tree.message=last?(previous||msg("Previous results")):msg("Cancelled");
        saves.flush();
      }
      local.dispose();
    }
  }
  async function review(mode,quiet=false){
    const repo=await folder();
    let base='HEAD';
    if (mode==='branch'){
      base=await vscode.window.showInputBox({title:msg("Compare HEAD with the merge base"),value:savedBranch,prompt:msg("Only committed changes are reviewed. Choose a local branch or commit.")});
      if(!base)return;
    }
    let file;
    if(mode==='file'){
      const doc=vscode.window.activeTextEditor?.document;
      if(!doc||doc.uri.scheme!=='file'||doc.languageId!=='python')throw Error(msg("Open a saved Python test file."));
      if(doc.isDirty)throw Error(msg("Save the file before reviewing the on-disk version."));
      file=path.relative(repo,doc.uri.fsPath).split(path.sep).join('/');
    }
    const result=await execute(repo,'static',core.staticArgs(repo,mode,base,config().get('testRoots',[]),file),quiet);
    if(mode==='branch'&&result)savedBranch=base;
    return result;
  }
  async function find() {
    const repo=await folder();
    const editor=vscode.window.activeTextEditor;
    if (!editor||editor.document.uri.scheme!=='file'||editor.document.languageId!=='python') throw Error(msg("Select a line in a Python implementation file."));
    if (editor.document.isDirty) throw Error(msg("Save this file. Runtime checks use committed code only."));
    const file=path.relative(repo,editor.document.uri.fsPath).split(path.sep).join('/');
    const line=editor.selection.active.line+1;
    if (!core.rel(file))throw Error(msg("Choose a regular file under the repository root."));
    const selector=await vscode.window.showInputBox({title:msg("Choose the initial test scope"),prompt:msg("Enter a test path or node ID, e.g. tests/test_grade.py::test_boundary"),ignoreFocusOut:true});
    if(!selector)return;
    const budget=config().get('searchBudget',2);
    const snapshot=await core.run(config().get('pythonPath'),context.extensionPath,'snapshot',[repo,'HEAD',file]);
    if(snapshot.source.replace(/\r\n/g,'\n')!==editor.document.getText().replace(/\r\n/g,'\n'))throw Error(msg("This file differs from HEAD. Check the commit and line number."));
    const args=core.proofArgs(repo,file,line,selector.trim(),budget,config().get('testRoots',[]),snapshot.revision);
    const confirm=msg("Run reviewed code");
    const answer=await vscode.window.showWarningMessage(msg("Run tests from HEAD~1 and HEAD?"),{modal:true,
      detail:repo+' · '+snapshot.revision.slice(0,12)+'\n'+file+':'+line+' · '+selector+msg("\nThis will run the selected tests and up to ")+budget+msg(" additional modules with your account permissions and normal file and network access. Continue only if you trust both commits and their dependencies.")},confirm);
    if(answer===confirm)return execute(repo,'dynamic',args);
  }
  async function protect(action) {
    const repo=await folder();
    const dirty=vscode.workspace.textDocuments.some(x=>x.isDirty && x.uri.scheme==='file' && vscode.workspace.getWorkspaceFolder(x.uri)?.uri.fsPath===repo);
    if(dirty && action!=='clear')throw Error(msg("Save your workspace files before reviewing the saved snapshot."));
    const fixtures=config().get('fixtureRoots',[]);
    const trace=config().get('traceCalls',false),parallel=config().get('parallelReplay',false);
    const args=core.guardArgs(repo,action==='verify'?'prove':action,config().get('testRoots',[]),fixtures,trace,parallel);
    if(action==='check'||action==='prove')return execute(repo,'guard',args);
    if(action==='verify'){
      const plan=await execute(repo,'guard',args);
      if(!core.canVerify(plan,trace))return plan;
      const token=plan.guard.plan_id;
      if(!/^[a-f0-9]{64}$/.test(token))throw Error(msg("Invalid guard snapshot."));
      const yes=msg("Run trusted tests");
      const chosen=await vscode.window.showWarningMessage(msg("Run experimental verification with the saved and current tests?"),{
        modal:true,detail:repo+'\n'+msg("This runs both versions and up to two additional test modules with file and network access. Only continue if you trust the code, tests and dependencies.")+'\n'+core.fixtureNotice(plan)+(trace?'\n'+msg('Additional discovery runs may select different functions from the static preview.'):'')+(parallel?'\n'+msg('Concurrent test processes enabled.'):'')
      },yes);
      if(chosen!==yes||plan!==last)return plan;
      guard();
      return execute(repo,'dynamic',[...args,'--trust','--expect-plan',token]);
    }
    const start=action==='start';
    const yes=start?msg("Save snapshot"):msg("Remove snapshot");
    const answer=await vscode.window.showWarningMessage(start?msg("Protect the current tests?"):msg("Remove the saved default snapshot?"),{
      modal:true,detail:repo+'\n'+(start?msg("Test and settings contents will be saved unencrypted inside the local Git directory until you remove the snapshot.")+(fixtures.length?'\n'+msg("Included fixture paths · ")+fixtures.join(', '):''):msg("Your working files and Git index are left untouched."))
    },yes);
    if(answer!==yes)return;
    guard();
    const d=await core.run(config().get('pythonPath'),context.extensionPath,'guard',[...args,'--lang',language()]);
    if(last?.guard && root===repo)clear();
    vscode.window.setStatusBarMessage('ScopeAudit · '+d.status+' · '+d.protected_files+msg(" protected files"),7000);
    return d;
  }
  function register(name,handler){
    subscriptions.push(vscode.commands.registerCommand('scopeaudit.'+name,async(...params)=>{
      try{return await handler(...params);}
      catch(e){vscode.window.showErrorMessage('ScopeAudit · '+String(e.message).slice(0,600));return undefined;}
    }));
  }
  for(const mode of ['review','staged','branch','snapshot','file']) register(mode,()=>review(mode));
  register('find',()=>find());
  for(const [name,action] of [['guardStart','start'],['guardCheck','check'],['guardPlan','prove'],['guardVerify','verify'],['guardClear','clear']])
    register(name,()=>protect(action));
  register('report',()=>report());
  register('compare',compareItem);
  register('jump',jump);
  register('priority',()=>{
    if(!last?.signals||last.auto||source)return;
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
    if(e.affectsConfiguration('scopeaudit.language')){readLanguage();clear();return;}
    if(e.affectsConfiguration('scopeaudit.pythonPath')||e.affectsConfiguration('scopeaudit.testRoots'))clear();
    else if(!config().get('scanOnSave',false))saves.clear();
  }),vscode.workspace.onDidChangeWorkspaceFolders(clear),{dispose:clear});
  return {getReport:()=>last,getItems:()=>items};
}
module.exports={activate};
