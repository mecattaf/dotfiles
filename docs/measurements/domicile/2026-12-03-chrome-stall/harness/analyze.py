import json,re,sys,statistics,collections
from pathlib import Path
r=Path(sys.argv[1]);out={"run":r.name}
def read(n,default=None):
 p=r/n
 return json.loads(p.read_text()) if p.exists() else default
out['qualification']=read('qualification.json');out['failure']=read('failure.json');out['fault_control']=read('fault-control.json');out['interpretation_note']='An unchanged RAF counter in one adjacent 0.5s report is not a hang verdict. Static fixtures intentionally stop RAF; shell-obscured windows are intentionally throttled even when document.hidden is false.'
pending={};completed=[];destroyed=set();commits=collections.Counter();last_commit={};commit_gaps=[];observer=[];first=None;last=None
for line in (r/'owned-chrome-wayland.log').open(errors='replace'):
 m=re.match(r'\[(\d+):(\d+):(\d+(?:\.\d+)?)\]',line)
 if not m:continue
 t=int(m[1])*3600+int(m[2])*60+float(m[3]);first=t if first is None else first;last=t
 m=re.search(r'wl_surface[#@](\d+)\.frame\(new id wl_callback[#@](\d+)\)',line)
 if m:pending[m[2]]=(t,m[1]);destroyed.discard(m[1])
 m=re.search(r'wl_callback[#@](\d+)\.done\(',line)
 if m and m[1] in pending:
  start,surf=pending.pop(m[1]);completed.append({'at':round(start-first,6),'surface':surf,'seconds':round(t-start,6)})
 m=re.search(r'wl_surface[#@](\d+)\.destroy\(',line)
 if m:destroyed.add(m[1])
 m=re.search(r'wl_surface[#@](\d+)\.commit\(',line)
 if m:
  surf=m[1];commits[surf]+=1
  if surf in last_commit:commit_gaps.append((t-last_commit[surf],surf,last_commit[surf]-first))
  last_commit[surf]=t
 if 'CompositorAnimationObserver is active for too long' in line:observer.append(line.strip())
lats=sorted(c['seconds'] for c in completed)
def percent(p):return lats[min(len(lats)-1,int((len(lats)-1)*p))] if lats else None
out['wayland']={'seconds_observed':round(last-first,4) if last else None,'completed_frame_callbacks':len(completed),'callback_seconds':{'median':statistics.median(lats) if lats else None,'p95':percent(.95),'p99':percent(.99),'max':max(lats) if lats else None},'callbacks_over_250ms':[c for c in completed if c['seconds']>.25],'callbacks_over_1s':[c for c in completed if c['seconds']>1],'unmatched_at_end':[{'id':i,'surface':s,'age_seconds':round(last-t,5),'surface_destroyed':s in destroyed} for i,(t,s) in pending.items()],'commits_by_surface':dict(commits),'largest_commit_gaps':[{'seconds':round(d,5),'surface':s,'start':round(t,5)} for d,s,t in sorted(commit_gaps,reverse=True)[:12]],'animation_observer_warnings':observer}
hb=read('heartbeats.json',[]);groups=collections.defaultdict(list)
for h in hb:groups[h['values'].get('tab','undistinguished')].append(h)
by_tab={}
for tab,rows in groups.items():
 gaps=[];stalls=[]
 for a,b in zip(rows,rows[1:]):
  if a['values'].get('hidden')!='false' or b['values'].get('hidden')!='false':continue
  dt=b['t']-a['t'];gaps.append(dt)
  if dt<3 and int(b['values']['ticks'])>int(a['values']['ticks']) and int(b['values']['rafs'])==int(a['values']['rafs']):stalls.append({'start':a['t'],'end':b['t'],'seconds':round(dt,5),'ticks_before':a['values']['ticks'],'ticks_after':b['values']['ticks'],'rafs':b['values']['rafs']})
 by_tab[tab]={'samples':len(rows),'visible_samples':sum(h['values'].get('hidden')=='false' for h in rows),'max_adjacent_visible_report_gap':round(max(gaps),5) if gaps else None,'adjacent_visible_timer_progress_without_raf':stalls}
out['heartbeats']={'total':len(hb),'by_tab':by_tab}
a=read('actions.json',[]);out['actions']={'total':len(a),'failures':[v for v in a if not v.get('ok',v.get('success',True))],'max_seconds':max([v.get('seconds',0) for v in a],default=0)}
log=(r/'domicile.log').read_text(errors='replace');out['compositor']={'deadline_fallback_messages':log.count('the engine did not report these frames in time'),'expired_buffer_messages':log.count('the engine never released a client buffer'),'frame_done_messages':log.count('the engine drew a frame; its callbacks go'),'presented_messages':log.count('the engine presented a frame'),'frame_taken_messages':log.count('the engine took a frame'),'stall_lines':[l for l in log.splitlines() if re.search(r'no frame at its new surface|no begin frames|no frame for|frame sink.*closed|ERROR',l)][-15:]}
(r/'analysis.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({'run':out['run'],'qualification':out['qualification'],'failure':out['failure'],'actions':out['actions'],'callback_seconds':out['wayland']['callback_seconds'],'completed_frame_callbacks':len(completed),'over_250ms':len(out['wayland']['callbacks_over_250ms']),'over_1s':len(out['wayland']['callbacks_over_1s']),'unmatched_at_end':len(pending),'animation_observer_warnings':observer,'compositor_counts':{k:v for k,v in out['compositor'].items() if k!='stall_lines'},'heartbeats':{'total':len(hb),'tabs':{k:{n:v for n,v in x.items() if n!='adjacent_visible_timer_progress_without_raf'} for k,x in by_tab.items()}}},indent=2))
