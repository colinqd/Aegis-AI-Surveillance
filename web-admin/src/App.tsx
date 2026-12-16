import {useEffect,useMemo,useState} from "react";
import type {FormEvent} from "react";
import {apiClient,ApiError,Session} from "./api";
import {canCommandPtz,canManageSite,canPlaceLegalHold} from "./permissions";
import {capacityTrendCoordinates,capacityTrendPoints} from "./capacityChart";
import type {Role,Capacity,CapacityHistory,EventPage,RecordingPage,RetentionPolicy,LegalHold,SiteUser,AuditEvent,PtzList,DeviceList,BufferedReport} from "./types";
type Page="overview"|"devices"|"events"|"buffer"|"ptz"|"recordings"|"retention"|"holds"|"admin";
const labels:Record<Page,string>={overview:"总览",devices:"设备健康",events:"事件时间线",buffer:"录像缓冲",ptz:"云台控制",recordings:"录像",retention:"留存策略",holds:"Legal Holds",admin:"管理与审计"};
const admin=canManageSite, writer=canPlaceLegalHold;
const fmt=(n?:number|null)=>n==null?"—":n>=1024**4?(n/1024**4).toFixed(2)+" TB":n>=1024**3?(n/1024**3).toFixed(2)+" GB":(n/1024**2).toFixed(1)+" MB";
const dt=(s?:string|null)=>s?new Date(s).toLocaleString():"—";
type API=ReturnType<typeof apiClient>;
function Login({done}:{done:(s:Session)=>void}){
 const [url,U]=useState(import.meta.env.VITE_AEGIS_API_URL??""),[site,S]=useState(""),[uid,I]=useState(""),[token,T]=useState(""),[err,E]=useState("");
 return <main className="login"><form className="login-card" onSubmit={e=>{e.preventDefault();if(!site.trim()||!uid.trim()||!token.trim()){E("请完整填写站点、用户和令牌。");return;}done({baseUrl:url.trim(),siteId:site.trim(),userId:uid.trim(),token:token.trim(),role:"viewer"});}}>
 <div className="mark">A</div><p className="eyebrow">AEGIS · EDGE MANAGEMENT</p><h1>站点管理控制台</h1><p className="muted">令牌仅保存在当前页面内存中。刷新或退出后需要重新输入。</p>
 <label>Edge API Base URL<input value={url} onChange={e=>U(e.target.value)} placeholder="同源部署可留空"/></label><label>Site ID<input value={site} onChange={e=>S(e.target.value)} required/></label><label>Site User ID<input value={uid} onChange={e=>I(e.target.value)} required/></label><label>Access Token<input type="password" autoComplete="off" value={token} onChange={e=>T(e.target.value)} required/></label>{err&&<p className="error">{err}</p>}<button className="primary full">连接站点</button></form></main>;
}
function App(){
 const [session,setSession]=useState<Session|null>(null),[page,setPage]=useState<Page>("overview"),[err,setErr]=useState(""),[notice,setNotice]=useState("");
 const api=useMemo(()=>session?apiClient(session,()=>setSession(null)):null,[session]);
 const fail=(e:unknown)=>setErr(e instanceof ApiError?e.message:e instanceof Error?e.message:"请求失败");
 useEffect(()=>{if(!api||!session)return;let live=true;api.get<{role:Role}>(api.site("/me")).then(me=>{if(live)setSession(old=>old&&old.role!==me.role?{...old,role:me.role}:old);}).catch(fail);return()=>{live=false;};},[api]);
 useEffect(()=>{
  if(!session)return;
  let timer:number;
  const reset=()=>{window.clearTimeout(timer);timer=window.setTimeout(()=>setSession(null),30*60*1000);};
  window.addEventListener("pointerdown",reset);
  window.addEventListener("keydown",reset);
  window.addEventListener("touchstart",reset);
  reset();
  return()=>{window.clearTimeout(timer);window.removeEventListener("pointerdown",reset);window.removeEventListener("keydown",reset);window.removeEventListener("touchstart",reset);};
 },[session?.token]);
 const ok=(s:string)=>{setNotice(s);setErr("");};
 if(!session||!api)return <Login done={setSession}/>;
 return <div className="shell"><aside className="sidebar"><div className="brand"><span className="mark small">A</span><div><b>AEGIS</b><small>EDGE CONSOLE</small></div></div><div className="site-chip">● SITE <code>{session.siteId.slice(0,8)}…</code></div><nav>{(Object.keys(labels) as Page[]).map(p=><button key={p} className={page===p?"nav active":"nav"} onClick={()=>{setPage(p);setErr("");setNotice("");}}>{labels[p]}</button>)}</nav><div className="side-bottom"><span className="tag">{session.role}</span><button className="link" onClick={()=>setSession(null)}>退出连接</button></div></aside>
 <main className="main"><header className="top"><div><p className="eyebrow">SITE OPERATIONS</p><h1>{labels[page]}</h1></div><span className="muted">已连接 · {session.userId.slice(0,8)}…</span></header>
 {err&&<div className="alert error">{err}<button onClick={()=>setErr("")}>关闭</button></div>}{notice&&<div className="alert success">{notice}<button onClick={()=>setNotice("")}>关闭</button></div>}
 {page==="overview"&&<Overview api={api} fail={fail}/>}
 {page==="devices"&&<Devices api={api}/>}
 {page==="events"&&<EventsTimeline api={api}/>}
 {page==="buffer"&&<BufferView api={api}/>}
 {page==="ptz"&&<PtzPanel api={api} role={session.role} fail={fail} ok={ok}/>}
 {page==="recordings"&&<Recordings api={api} role={session.role} fail={fail} ok={ok}/>}
 {page==="retention"&&<Retention api={api} role={session.role} fail={fail} ok={ok}/>}
 {page==="holds"&&<Holds api={api} role={session.role} fail={fail} ok={ok}/>}
 {page==="admin"&&<Administration api={api} role={session.role} fail={fail} ok={ok}/>}
 <footer>Aegis Edge · Site-scoped data · Local-first privacy</footer></main></div>;
}
function useFetch<T>(load:()=>Promise<T>,deps:unknown[]){const [data,D]=useState<T|null>(null),[loading,L]=useState(true),[tick,Tick]=useState(0);const reload=()=>Tick(x=>x+1);useEffect(()=>{let live=true;L(true);load().then(x=>{if(live)D(x);}).catch(()=>{if(live)D(null);}).finally(()=>{if(live)L(false);});return()=>{live=false;};},[...deps,tick]);return {data,loading,reload};}
function Stat({name,value,sub}:{name:string;value:string;sub?:string}){return <article className="stat"><span>{name}</span><strong>{value}</strong><small>{sub}</small></article>}
function Empty({loading,empty}:{loading:boolean;empty:boolean}){return loading?<p className="muted">正在加载…</p>:empty?<p className="empty">暂无数据</p>:null}

function CapacityTrend({api}:{api:API}){
 const history=useFetch(()=>api.get<CapacityHistory>(api.site("/capacity-history?limit=96")),[api]);
 const points=useMemo(()=>capacityTrendPoints(history.data?.snapshots??[]),[history.data]);
 const coordinates=capacityTrendCoordinates(points);
 const latest=points.length?points[points.length-1]:null;
 return <div className="panel trend-panel">
  <div className="between"><div><h3>NAS 容量趋势</h3><p className="muted">基于定时快照；最多显示最近 96 个采样点</p></div>
   {latest&&<strong>{latest.usedPercent.toFixed(1)}% 已用</strong>}
  </div>
  {history.loading?<p className="muted">正在读取历史快照…</p>:points.length===0?<p className="empty">暂无容量历史。请在 NAS 上启用容量快照定时任务。</p>:
   <><svg className="trend-chart" viewBox="0 0 640 180" role="img" aria-label="NAS 物理卷使用率历史趋势">
    {[25,50,75,100].map(v=><g key={v}><line x1="30" x2="620" y1={160-v*1.35} y2={160-v*1.35} className="trend-grid"/><text x="4" y={164-v*1.35} className="trend-label">{v}%</text></g>)}
    <polyline points={coordinates} className="trend-line" fill="none" strokeLinecap="round" strokeLinejoin="round"/>
   </svg><div className="between muted"><span>{dt(points[0].sampledAt)}</span><span>{dt(points[points.length-1].sampledAt)}</span></div></>}
 </div>;
}

function Overview({api,fail}:{api:API;fail:(e:unknown)=>void}){
 const c=useFetch(()=>api.get<Capacity>(api.site("/storage")),[api]),r=useFetch(()=>api.get<RecordingPage>(api.site("/recordings?limit=1&offset=0")),[api]),h=useFetch(()=>api.get<{legal_holds:LegalHold[]}>(api.site("/legal-holds?active_only=true&limit=100")),[api]);
 useEffect(()=>{if(!c.loading&&!c.data)fail(new Error("容量数据暂不可用。"));},[c.loading]);
 const v=c.data?.volume,q=c.data?.site_quota;
 return <section><div className="section-head"><div><h2>站点运行概况</h2><p>容量、录像索引与证据保全状态</p></div><button className="secondary" onClick={()=>{c.reload();r.reload();h.reload();}}>刷新</button></div>
 <div className="stats"><Stat name="录像记录" value={r.data?.total.toLocaleString()??"—"} sub="站点索引总量"/><Stat name="活动 Legal Holds" value={h.data?.legal_holds.length.toString()??"—"} sub="当前查询最多 100 条"/><Stat name="NAS 已用空间" value={fmt(v?.used_bytes)} sub={v?"总量 "+fmt(v.total_bytes):"物理卷状态不可用"}/><Stat name="站点配额使用率" value={q?.used_percent==null?"未配置":q.used_percent.toFixed(1)+"%"} sub={q?.enabled?"配额 "+fmt(q.quota_bytes):"配额未启用"}/></div>
 <CapacityTrend api={api}/><div className="panel"><h3>存储容量</h3>{v?<><div className="between"><span>物理卷使用</span><b>{fmt(v.used_bytes)} / {fmt(v.total_bytes)}</b></div><div className="meter"><i style={{width:Math.min(100,v.total_bytes?100*v.used_bytes/v.total_bytes:0)+"%"}}/></div><div className="muted">可用 {fmt(v.free_bytes)} · 最低保留 {fmt(v.minimum_free_bytes)} · 配额预留 {fmt(q?.reserved_bytes)}</div></>:<Empty loading={c.loading} empty={!c.loading}/>}</div>
 <div className="panel"><h3>录像状态分布</h3>{c.data?.recordings_by_status?.map(x=><div className="dist" key={x.status}><span>{x.status}</span><b>{x.count}</b><small>{fmt(x.size_bytes)}</small></div>)}<Empty loading={c.loading} empty={!c.loading&&!c.data?.recordings_by_status?.length}/></div></section>;
}

function EventsTimeline({api}:{api:API}){
 const [severity,S]=useState(""),[eventType,T]=useState(""),[offset,O]=useState(0);
 const query=new URLSearchParams({limit:"50",offset:String(offset)});
 if(severity)query.set("severity",severity);
 if(eventType.trim())query.set("event_type",eventType.trim());
 const data=useFetch(()=>api.get<EventPage>(api.site("/events?"+query.toString())),[api,severity,eventType,offset]);
 return <section>
  <div className="section-head"><div><h2>事件时间线</h2><p>站点级事件、严重程度与已关联录像片段</p></div><button className="secondary" onClick={()=>data.reload()}>刷新</button></div>
  <div className="toolbar event-filters">
   <label>严重级别<select value={severity} onChange={e=>{S(e.target.value);O(0);}}><option value="">全部</option>{["info","low","medium","high","critical"].map(v=><option key={v}>{v}</option>)}</select></label>
   <label>事件类型<input value={eventType} onChange={e=>{T(e.target.value);O(0);}} maxLength={64} placeholder="例如 fall_detected"/></label>
   <span className="muted">共 {data.data?.total??"—"} 条事件</span>
  </div>
  <Empty loading={data.loading} empty={!data.loading&&!data.data?.events.length}/>
  {data.data?.events.map(item=><article className="panel timeline-item" key={item.event_id}>
   <div className="between timeline-heading"><div><span className={"severity severity-"+item.severity}>{item.severity}</span><b>{item.event_type}</b></div><time>{dt(item.started_at)}</time></div>
   <p className="timeline-summary">{item.summary||"未提供事件摘要"}</p>
   <div className="between muted"><span>设备 <code>{item.device_id.slice(0,8)}…</code></span><span>{item.confidence==null?"置信度未知":"置信度 "+(item.confidence*100).toFixed(1)+"%"}</span></div>
   <div className="linked-recordings"><b>关联录像 ({item.recording_segments.length})</b>
    {item.recording_segments.length?item.recording_segments.map(seg=><div className="dist" key={seg.segment_id}><code>{seg.segment_id.slice(0,8)}…</code><span>{dt(seg.started_at)}</span><span>{fmt(seg.size_bytes)}</span><span>{seg.status}</span><small>{seg.integrity_status??"完整性未检查"}</small></div>):<p className="muted">暂无关联录像片段</p>}
   </div>
  </article>)}
  <div className="pagination"><button className="secondary" disabled={!offset} onClick={()=>O(Math.max(0,offset-50))}>上一页</button><span>{data.data?.total?offset+1:0}–{Math.min(offset+50,data.data?.total??0)} / {data.data?.total??0}</span><button className="secondary" disabled={!data.data||offset+50>=data.data.total} onClick={()=>O(offset+50)}>下一页</button></div>
 </section>;
}

function Recordings({api,role,fail,ok}:{api:API;role:Role;fail:(e:unknown)=>void;ok:(s:string)=>void}){
 const [status,S]=useState(""),[offset,O]=useState(0),[preview,P]=useState<{candidate_count:number;candidate_bytes:number}|null>(null);
 const query=new URLSearchParams({limit:"50",offset:String(offset)});if(status)query.set("status",status);
 const data=useFetch(()=>api.get<RecordingPage>(api.site("/recordings?"+query)),[api,status,offset]);
 async function hold(id:string){const reason=window.prompt("请输入保全原因（至少 3 个字符）");if(!reason||reason.trim().length<3)return;try{await api.post(api.site("/legal-holds"),{segment_id:id,reason:reason.trim()});ok("Legal Hold 已创建。");data.reload();}catch(e){fail(e);}}
 async function previewRetention(){try{P(await api.get<{candidate_count:number;candidate_bytes:number}>(api.site("/retention/preview")));}catch(e){fail(e);}}
 return <section><div className="section-head"><div><h2>录像索引</h2><p>跨设备元数据、完整性状态与保全状态</p></div><button className="secondary" onClick={()=>void previewRetention()}>留存预览</button></div><div className="toolbar"><label>状态筛选<select value={status} onChange={e=>{S(e.target.value);O(0);}}><option value="">全部</option>{["READY","PROTECTED","DELETE_PENDING","TRASHED","DELETED","MISSING"].map(x=><option key={x}>{x}</option>)}</select></label><span className="muted">共 {data.data?.total??"—"} 条</span></div>
 <div className="table-wrap"><table><thead><tr><th>开始时间</th><th>设备</th><th>大小</th><th>状态</th><th>完整性</th><th>保全</th><th>操作</th></tr></thead><tbody>{data.data?.recordings.map(x=><tr key={x.segment_id}><td>{dt(x.started_at)}</td><td><code>{x.device_id.slice(0,8)}…</code></td><td>{fmt(x.size_bytes)}</td><td>{x.status}</td><td>{x.integrity_status??"未检查"}</td><td>{x.has_active_legal_hold?"Legal Hold":x.protected?"Protected":"—"}</td><td>{writer(role)&&!x.has_active_legal_hold&&["READY","PROTECTED"].includes(x.status)?<button className="link" onClick={()=>void hold(x.segment_id)}>设置保全</button>:"—"}</td></tr>)}</tbody></table><Empty loading={data.loading} empty={!data.loading&&!data.data?.recordings.length}/></div>
 <div className="pagination"><button className="secondary" disabled={!offset} onClick={()=>O(Math.max(0,offset-50))}>上一页</button><span>{offset+1}–{Math.min(offset+50,data.data?.total??0)} / {data.data?.total??0}</span><button className="secondary" disabled={!data.data||offset+50>=data.data.total} onClick={()=>O(offset+50)}>下一页</button></div>
 {preview&&<div className="panel"><div className="between"><h3>Retention Preview · 只读</h3><button className="link" onClick={()=>P(null)}>关闭</button></div><b>{preview.candidate_count} 个候选 · {fmt(preview.candidate_bytes)}</b><p className="muted">自动删除未启用；此预览不移动或删除文件。</p></div>}</section>;
}
function Retention({api,role,fail,ok}:{api:API;role:Role;fail:(e:unknown)=>void;ok:(s:string)=>void}){
 const pol=useFetch(()=>api.get<{policies:RetentionPolicy[]}>(api.site("/retention-policies")),[api]),cap=useFetch(()=>api.get<Capacity>(api.site("/storage")),[api]);
 const [event,E]=useState(""),[severity,V]=useState("medium"),[days,D]=useState(""),[recomputeExisting,R]=useState(false),[quota,Q]=useState(""),[warn,W]=useState(""),[critical,C]=useState("");
 useEffect(()=>{const q=cap.data?.site_quota;if(q?.quota_bytes)Q(String(q.quota_bytes));if(q?.warning_percent)W(String(q.warning_percent));if(q?.critical_percent)C(String(q.critical_percent));},[cap.data]);
 async function savePolicy(e:FormEvent){e.preventDefault();try{const result=await api.put<{retention_scope:string;recompute_result:{segments_selected:number;segments_updated:number;segments_unchanged:number;segments_skipped_unavailable:number;truncated:boolean}|null}>(api.site("/retention-policies"),{event_type:event.trim(),severity,retention_days:Number(days),recompute_existing:recomputeExisting});ok(result.recompute_result?`策略已保存并重算已有录像：选中 ${result.recompute_result.segments_selected}，更新 ${result.recompute_result.segments_updated}，未变 ${result.recompute_result.segments_unchanged}${result.recompute_result.truncated?"（达到本次上限，请再次执行）":""}。`:"留存策略已保存，仅影响之后建立的事件关联。");E("");D("");R(false);pol.reload();}catch(x){fail(x);}}
 async function saveQuota(e:FormEvent){e.preventDefault();try{await api.put(api.site("/storage-policy"),{quota_bytes:Number(quota),warning_percent:Number(warn),critical_percent:Number(critical),enabled:true});ok("容量配额已更新。");cap.reload();}catch(x){fail(x);}}
 return <section><div className="section-head"><div><h2>留存与容量治理</h2><p>不自动设定留存天数或站点配额</p></div></div><div className="panel"><h3>事件分级留存策略</h3><div className="table-wrap"><table><thead><tr><th>事件类型</th><th>严重级别</th><th>留存天数</th><th>更新时间</th></tr></thead><tbody>{pol.data?.policies.map(x=><tr key={x.event_type+x.severity}><td>{x.event_type}</td><td>{x.severity}</td><td>{x.retention_days} 天</td><td>{dt(x.updated_at)}</td></tr>)}</tbody></table><Empty loading={pol.loading} empty={!pol.loading&&!pol.data?.policies.length}/></div>
 {admin(role)&&<form className="form-row" onSubmit={savePolicy}><label>事件类型<input value={event} onChange={e=>E(e.target.value)} maxLength={64} required placeholder="fall_detected"/></label><label>严重级别<select value={severity} onChange={e=>V(e.target.value)}>{["info","low","medium","high","critical"].map(x=><option key={x}>{x}</option>)}</select></label><label>留存天数<input type="number" min="1" max="3650" value={days} onChange={e=>D(e.target.value)} required/></label><label className="check"><input type="checkbox" checked={recomputeExisting} onChange={e=>R(e.target.checked)}/>同时重算已有关联录像</label><button className="primary">保存策略</button></form>}{admin(role)&&<p className="muted">默认仅影响之后建立的事件关联；勾选追溯重算后，会按全局期限与该段所有关联事件中的最长期限更新已有录像，可能延长旧证据保留。</p>}</div>
 <div className="panel"><h3>站点存储配额</h3><p className="muted">当前配额：{fmt(cap.data?.site_quota?.quota_bytes)} · 已用 {fmt(cap.data?.site_quota?.used_bytes)} · 预留 {fmt(cap.data?.site_quota?.reserved_bytes)}</p>{admin(role)?<form className="form-row" onSubmit={saveQuota}><label>配额（bytes）<input type="number" min="1" value={quota} onChange={e=>Q(e.target.value)} required/></label><label>警告阈值 %<input type="number" min="1" max="99" value={warn} onChange={e=>W(e.target.value)} required/></label><label>严重阈值 %<input type="number" min="2" max="100" value={critical} onChange={e=>C(e.target.value)} required/></label><button className="primary">更新配额</button></form>:<p className="muted">仅 Site Admin 可修改。</p>}</div></section>;
}
function Holds({api,role,fail,ok}:{api:API;role:Role;fail:(e:unknown)=>void;ok:(s:string)=>void}){
 const [active,A]=useState(true),[reasons,R]=useState<Record<string,string>>({});
 const data=useFetch(()=>api.get<{legal_holds:LegalHold[]}>(api.site("/legal-holds?active_only="+active+"&limit=100&offset=0")),[api,active]);
 async function release(id:string){const reason=reasons[id]?.trim();if(!reason||reason.length<3){fail(new Error("解除保全必须填写至少 3 个字符的原因。"));return;}if(!window.confirm("确认解除 Legal Hold？该操作会写入审计日志。"))return;try{await api.post(api.site("/legal-holds/"+encodeURIComponent(id)+"/release"),{reason});ok("Legal Hold 已解除。");data.reload();}catch(e){fail(e);}}
 return <section><div className="section-head"><div><h2>Legal Holds</h2><p>解除需要 Site Admin 权限和书面原因</p></div><label className="check"><input type="checkbox" checked={active} onChange={e=>A(e.target.checked)}/>仅活动保全</label></div>{data.data?.legal_holds.map(h=><article className="panel" key={h.hold_id}><div className="between"><b>{h.released_at?"已解除":"活动中"}</b><small>{dt(h.placed_at)}</small></div><p>Segment <code>{h.segment_id}</code></p><p>Device <code>{h.device_id}</code></p><p>{h.reason}</p><small className="muted">设置人：{h.placed_by}</small>{!h.released_at&&admin(role)&&<form className="form-row" onSubmit={e=>{e.preventDefault();void release(h.hold_id);}}><label>解除原因<input value={reasons[h.hold_id]??""} onChange={e=>R(x=>({...x,[h.hold_id]:e.target.value}))} required minLength={3}/></label><button className="danger">解除保全</button></form>}{h.released_at&&<p className="muted">解除时间 {dt(h.released_at)} · {h.release_reason}</p>}</article>)}<Empty loading={data.loading} empty={!data.loading&&!data.data?.legal_holds.length}/></section>;
}
/** Loads audit pages on demand; the API pages by before_id, not offset. */
function useAuditPages(api:API){
 const [events,E]=useState<AuditEvent[]>([]);
 const [cursor,C]=useState<number|null|undefined>(undefined);
 const [loading,L]=useState(true);
 const [err,X]=useState("");
 async function load(next:number|null|undefined){
  L(true);X("");
  try{
   const q=next==null?"/audit?limit=50":"/audit?limit=50&before_id="+next;
   const page=await api.get<{audit_events:AuditEvent[];next_before_id:number|null}>(api.site(q));
   E(old=>next==null?page.audit_events:[...old,...page.audit_events]);
   C(page.next_before_id);
  }catch(e){X(e instanceof Error?e.message:"加载失败");}
  finally{L(false);}
 }
 useEffect(()=>{void load(undefined);},[api]);
 return {events,loading,error:err,hasMore:cursor!=null,loadMore:()=>void load(cursor)};
}

function Administration({api,role,fail,ok}:{api:API;role:Role;fail:(e:unknown)=>void;ok:(s:string)=>void}){
 const users=useFetch(()=>api.get<{users:SiteUser[]}>(api.site("/users")),[api]),audit=useAuditPages(api);
 const [email,E]=useState(""),[name,N]=useState(""),[newRole,R]=useState<Role>("viewer"),[ttl,T]=useState("90"),[token,Token]=useState("");
 if(!admin(role))return <div className="panel"><h2>需要 Site Admin 权限</h2><p className="muted">用户和管理审计仅对 Site Admin 开放。</p></div>;
 async function create(e:FormEvent){e.preventDefault();try{const x=await api.post<{access_token:string}>(api.site("/users"),{email,display_name:name,role:newRole,ttl_days:Number(ttl)});Token(x.access_token);E("");N("");ok("用户创建成功。Token 仅在当前页面显示一次。");users.reload();}catch(x){fail(x);}}
 async function revoke(id:string){if(!window.confirm("确认撤销此用户令牌？"))return;try{await api.post(api.site("/users/"+encodeURIComponent(id)+"/revoke"));ok("用户令牌已撤销。");users.reload();}catch(x){fail(x);}}
 return <section><div className="section-head"><div><h2>用户与审计</h2><p>管理身份生命周期与操作记录</p></div></div>{token&&<div className="alert warning"><div><b>一次性 Access Token</b><p className="token">{token}</p><small>立即安全交付；不会写入浏览器持久存储。</small></div><button className="secondary" onClick={()=>void navigator.clipboard?.writeText(token)}>复制</button><button className="link" onClick={()=>Token("")}>隐藏</button></div>}
 <div className="panel"><h3>创建站点用户</h3><form className="form-row" onSubmit={create}><label>Email<input type="email" value={email} onChange={e=>E(e.target.value)} required/></label><label>显示名称<input value={name} onChange={e=>N(e.target.value)} required/></label><label>角色<select value={newRole} onChange={e=>R(e.target.value as Role)}><option value="viewer">Viewer</option><option value="operator">Operator</option><option value="site_admin">Site Admin</option></select></label><label>有效期（天）<input type="number" min="1" max="365" value={ttl} onChange={e=>T(e.target.value)} required/></label><button className="primary">创建用户</button></form></div>
 <div className="panel"><h3>站点用户</h3><div className="table-wrap"><table><thead><tr><th>用户</th><th>角色</th><th>状态</th><th>到期时间</th><th>操作</th></tr></thead><tbody>{users.data?.users.map(u=><tr key={u.user_id}><td>{u.display_name}<small>{u.email}</small></td><td>{u.role}</td><td>{u.revoked?"已撤销":"有效"}</td><td>{dt(u.expires_at)}</td><td>{!u.revoked?<button className="link" onClick={()=>void revoke(u.user_id)}>撤销</button>:"—"}</td></tr>)}</tbody></table><Empty loading={users.loading} empty={!users.loading&&!users.data?.users.length}/></div></div>
 <div className="panel"><h3>管理审计日志</h3><div className="table-wrap"><table><thead><tr><th>时间</th><th>操作者</th><th>角色</th><th>操作</th><th>资源</th></tr></thead><tbody>{audit.events.map(a=><tr key={a.id}><td>{dt(a.created_at)}</td><td>{a.actor_user_id.slice(0,8)}…</td><td>{a.actor_role}</td><td>{a.action}</td><td>{a.resource_type} {a.resource_id}<details className="audit-details"><summary>详情</summary><pre>{JSON.stringify(a.details??{},null,2)}</pre></details></td></tr>)}</tbody></table><Empty loading={audit.loading} empty={!audit.loading&&!audit.events.length}/></div>{audit.error&&<p className="error">{audit.error}</p>}{audit.hasMore&&<button className="secondary" disabled={audit.loading} onClick={audit.loadMore}>加载更多</button>}</div></section>;
}
function PtzPanel({api,role,fail,ok}:{api:API;role:Role;fail:(e:unknown)=>void;ok:(s:string)=>void}){
 const data=useFetch(()=>api.get<PtzList>(api.site("/ptz")),[api]);
 const [selected,S]=useState(""),[pan,P]=useState("90"),[tilt,T]=useState("90");
 const devices=data.data?.devices??[];
 const current=devices.some(d=>d.device_id===selected)?selected:(devices[0]?.device_id??"");
 async function send(mode:string,extra?:Record<string,number>){
  if(!current){fail(new Error("没有可用设备。"));return;}
  try{await api.post(api.site("/ptz/commands"),{device_id:current,mode,valid_for_ms:800,...extra});ok("云台命令已下发，等待执行器回报。");data.reload();
      // The executor reports asynchronously, so refresh again once it has had time to apply.
      window.setTimeout(()=>data.reload(),1500);}catch(e){fail(e);}
 }
 return <section>
  <div className="section-head"><div><h2>云台控制</h2><p>显示执行器回报的实际角度；命令即时下发且受 TTL 约束</p></div><button className="secondary" onClick={()=>data.reload()}>刷新</button></div>
  <div className="panel"><h3>执行器状态</h3><div className="table-wrap"><table><thead><tr><th>设备</th><th>模式</th><th>Pan</th><th>Tilt</th><th>状态</th><th>上报时间</th></tr></thead><tbody>
   {devices.map(d=><tr key={d.device_id}><td>{d.name}<small>{d.device_id.slice(0,8)}…</small>{d.bound_executor_device_id&&<small className="muted">→ 执行器 {d.bound_executor_device_id.slice(0,8)}…</small>}</td><td>{d.mode??"—"}</td><td>{d.pan_deg==null?"—":d.pan_deg.toFixed(1)}</td><td>{d.tilt_deg==null?"—":d.tilt_deg.toFixed(1)}</td><td>{d.status??"—"}</td><td>{dt(d.reported_at)}</td></tr>)}
  </tbody></table><Empty loading={data.loading} empty={!data.loading&&!devices.length}/></div></div>
  <div className="panel"><h3>手动控制</h3>
   {canCommandPtz(role)?
    <form className="form-row" onSubmit={e=>{e.preventDefault();void send("MANUAL",{pan_target_deg:Number(pan),tilt_target_deg:Number(tilt)});}}>
     <label>设备<select value={current} onChange={e=>S(e.target.value)}>{devices.map(d=><option key={d.device_id} value={d.device_id}>{d.name}</option>)}</select></label>
     <label>Pan 角度<input type="number" min="8" max="172" step="0.5" value={pan} onChange={e=>P(e.target.value)} required/></label>
     <label>Tilt 角度<input type="number" min="35" max="145" step="0.5" value={tilt} onChange={e=>T(e.target.value)} required/></label>
     <button className="primary">应用角度</button>
     <button type="button" className="secondary" onClick={()=>void send("HOME")}>回 Home</button>
     <button type="button" className="secondary" onClick={()=>void send("STOP")}>停止</button>
    </form>
   :<p className="muted">只有 Operator 或 Site Admin 可以下发云台命令。</p>}
  </div>
 </section>;
}

const stateLabel:Record<string,string>={online:"在线",offline:"离线",revoked:"已吊销",never_seen:"未上报"};
function Devices({api}:{api:API}){
 const data=useFetch(()=>api.get<DeviceList>(api.site("/devices")),[api]);
 const rows=data.data?.devices??[];
 const problems=rows.filter(d=>d.problems.length>0);
 return <section>
  <div className="section-head"><div><h2>设备健康</h2><p>心跳超过 45 分钟未到达即判定离线；离线时不显示过期的组件状态</p></div><button className="secondary" onClick={()=>data.reload()}>刷新</button></div>
  {problems.length>0&&<div className="alert warning">{problems.length} 台设备存在异常。</div>}
  <div className="panel"><div className="table-wrap"><table><thead><tr><th>设备</th><th>状态</th><th>最后心跳</th><th>网络</th><th>摄像头</th><th>录像</th><th>AI</th><th>电量</th><th>问题</th></tr></thead><tbody>
   {rows.map(d=><tr key={d.device_id}>
    <td>{d.name}<small>{d.device_id.slice(0,8)}…</small></td>
    <td><span className={d.state==="online"?"tag ok":"tag bad"}>{stateLabel[d.state]??d.state}</span></td>
    <td>{d.heartbeat_age_seconds==null?"—":Math.round(d.heartbeat_age_seconds/60)+" 分钟前"}</td>
    <td>{d.network_type??"—"}</td>
    <td>{d.camera_status??"—"}</td>
    <td>{d.recording_status??"—"}</td>
    <td>{d.ai_status??"—"}</td>
    <td>{d.battery_percent==null?"—":d.battery_percent+"%"}</td>
    <td>{d.problems.length?d.problems.join(", "):"—"}</td>
   </tr>)}
  </tbody></table><Empty loading={data.loading} empty={!data.loading&&!rows.length}/></div></div>
 </section>;
}


function BufferView({api}:{api:API}){
 const data=useFetch(()=>api.get<BufferedReport>(api.site("/buffered-recordings")),[api]);
 const r=data.data;
 const pct=(n:number,t:number)=>t>0?Math.round(n*100/t)+"%":"—";
 const total=r?(r.protected.bytes+r.ordinary.bytes):0;
 return <section>
  <div className="section-head"><div><h2>录像缓冲</h2><p>相机连续录制；只有检测到人/狗/猫/车附近的片段与最近 15 分钟会长期保留，其余被覆盖</p></div><button className="secondary" onClick={()=>data.reload()}>刷新</button></div>
  <div className="cards">
   <Stat name="受保护" value={r?String(r.protected.count)+" 段":"—"} sub={r?fmt(r.protected.bytes)+" · "+pct(r.protected.bytes,total):undefined}/>
   <Stat name="普通录像" value={r?String(r.ordinary.count)+" 段":"—"} sub={r?fmt(r.ordinary.bytes)+" · "+pct(r.ordinary.bytes,total):undefined}/>
   <Stat name="采样片段" value={r?String(r.sampled_segments):"—"} sub="最近 500 段"/>
  </div>
  <div className="panel"><h3>受保护片段</h3><p className="muted">由事件窗口或 Legal Hold 保护，不会被覆盖。</p>
   <div className="table-wrap"><table><thead><tr><th>开始时间</th><th>设备</th><th>大小</th><th>原因</th></tr></thead><tbody>
    {r?.protected.segments.map(s=><tr key={s.segment_id}><td>{dt(s.started_at)}</td><td>{s.device_id.slice(0,8)}…</td><td>{fmt(s.size_bytes)}</td><td>{s.legal_hold?"Legal Hold":"事件窗口"}</td></tr>)}
   </tbody></table><Empty loading={data.loading} empty={!data.loading&&!r?.protected.segments.length}/></div></div>
  {r&&<p className="muted">采样于 {dt(r.sampled_at)} · 数据来自已上传到 Edge 的片段，设备本地尚未上传的部分不计入。</p>}
 </section>;
}

export default App;