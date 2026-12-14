import {html,state,effect,useData,Loading,Heading,api,fmt,I,Kpis,Exports,date} from './ui.js'
import {Check,Scatter} from './check.js'

function Detail({part,close}){
 const [d,error]=useData('devices/'+encodeURIComponent(part))
 effect(()=>{
  const escape=e=>{if(e.key==='Escape')close()}
  window.addEventListener('keydown',escape)
  return ()=>window.removeEventListener('keydown',escape)
 },[])
 return html`<div className="shade" onClick=${close}><section role="dialog" aria-label="器件详情" onClick=${e=>e.stopPropagation()}>
  <${Heading} title=${part+' · 器件详情'} icon="chip"><button onClick=${close} aria-label="关闭"><${I} name="close"/></button><//>
  ${!d?html`<${Loading} error=${error}/>`:html`<div className="pad">
   <p>${d.device.manufacturer}　${d.device.device_type}　${d.device.package}　<a href=${d.device.source_url} target="_blank" rel="noopener">官网详情 ↗</a>　${d.device.datasheet_url&&html`<a href=${d.device.datasheet_url} target="_blank" rel="noopener">手册 · ${d.device.datasheet_version} ↗</a>`}</p>
   <div className="scroll"><table><thead><tr><th>参数</th><th>原始值</th><th>标准值</th><th>测试条件</th><th>来源</th></tr></thead>
   <tbody>${d.parameters.map(p=>html`<tr key=${p.param_name}><td>${p.param_name}</td><td>${p.raw_value??'—'}</td><td>${p.value??'—'} ${p.unit}</td><td>${p.test_condition||'未提供'}</td><td><a href=${p.source_url} target="_blank" rel="noopener">官网 ↗</a></td></tr>`)}</tbody></table></div>
   <h3>参数变更历史 · ${d.history.length}</h3>${d.history.map(h=>html`<p key=${h.param_name+h.changed_at}>${date(h.changed_at)}　${h.param_name}　${h.old_value} → ${h.new_value} ${h.unit}</p>`)}
   <p className="muted">文档日期取自产品页。缺少测试条件时，实测参数无法直接校验。</p>
  </div>`}
 </section></div>`
}
function Audit({version}){
 const [data,error]=useData('crawler/logs',version)
 if(!data)return html`<${Loading} error=${error}/>`
 const a=data.robots||{}
 return html`<details className="audit"><summary>采集日志与 robots.txt 审计　<span className="tag">HTTP ${a.http_status}</span>　${data.items.length} 条记录</summary>
 <div className="pad">
 <p><a href=${a.url}>robots.txt</a>　${date(a.checked_at)}　${a.permitted?'已读取规则，按 URL 校验':'未确认访问许可，已停止直连'}</p>
 <p>Allow · ${a.allow?.join(', ')??'未知'}　Disallow · ${a.disallow?.join(', ')??'未知'}　Crawl-delay · ${a.crawl_delay??'未知'}</p>
 <p className="muted">${a.reason}</p>
 <div className="scroll logs"><table><thead><tr><th>时间</th><th>批次</th><th>型号 / 请求</th><th>HTTP</th><th>状态</th><th>耗时 ms</th><th>原因</th></tr></thead>
 <tbody>${[...data.items].sort((x,y)=>Number(y.status==='failed')-Number(x.status==='failed')).map(r=>html`<tr key=${r.id}><td>${date(r.crawled_at)}</td><td title=${r.batch_id}>${r.batch_id.slice(0,16)}</td><td><a href=${r.url}>${r.part_number||r.url.split('/').pop()}</a></td><td>${r.http_status??'—'}</td><td>${r.status}</td><td>${r.elapsed_ms??'—'}</td><td title=${r.error_reason}>${r.error_reason?.slice(0,40)||'—'}</td></tr>`)}</tbody></table></div>
 </div></details>`
}
const cols=[['part_number','器件型号'],['package','封装'],['vds_max','VDS','V'],['id_max','ID','A'],['pd_max','PD','W'],['vth_min','Vth 范围','V'],['rds_on_max','RDS(on)','Ω'],['ciss_typ','Ciss','pF'],['qg_typ','Qg','nC']]
function Catalog({all,part,pick,open}){
 const [q,search]=state(''),[pkg,filter]=state(''),[sort,order]=state([]),[page,move]=state(1)
 const packages=[...new Set(all.map(d=>d.package))].sort()
 const list=all.filter(d=>(!pkg||pkg===d.package)&&[d.part_number,d.package,d.manufacturer].join(' ').toLowerCase().includes(q.trim().toLowerCase()))
 const [key,dir]=sort
 if(key)list.sort((a,b)=>dir*(typeof a[key]==='string'?a[key].localeCompare(b[key]):a[key]-b[key]))
 const size=7,pages=Math.ceil(list.length/size)
 effect(()=>{move(1)},[q,pkg,sort])
 effect(()=>{const idx=list.findIndex(d=>d.part_number===part);if(idx>=0)move(1+Math.floor(idx/size))},[part])
 return html`<section className="catalog">
   <${Heading} icon="list" title="器件参数表">
    <div className="actions">
     <label className="search"><${I} name="search"/><input aria-label="搜索器件" value=${q} onInput=${e=>search(e.target.value)} placeholder="搜索型号、封装或制造商" type="search"/></label>
     <select aria-label="封装筛选" value=${pkg} onChange=${e=>filter(e.target.value)}><option value="">全部封装</option>${packages.map(p=>html`<option key=${p}>${p}</option>`)}</select>
    </div>
   <//>
   <div className="scroll"><table><thead><tr>${cols.map(([k,label,unit])=>html`<th key=${k}><button className="sort" onClick=${()=>order([k,k===key?-dir:1])}>${label}${unit?' ('+unit+')':''}<span>${key===k?(dir>0?'↑':'↓'):'↕'}</span></button></th>`)}<th>手册</th><th>操作</th></tr></thead>
   <tbody>${list.slice((page-1)*size,page*size).map(d=>html`<tr key=${d.id} onClick=${()=>pick(d.part_number)} className=${part===d.part_number?'chosen':''}>
   ${cols.map(([k])=>html`<td key=${k}>${k==='vth_min'?(d[k]??'—')+' – '+(d.vth_max??'—'):k==='package'?html`<span className="package">${d[k]}</span>`:k==='part_number'?html`<button className="text model" onClick=${()=>pick(d.part_number)}>${d[k]}</button>`:d[k]??'—'}</td>`)}
   <td>${d.datasheet_url?html`<a className="pdf" target="_blank" rel="noopener" href=${d.datasheet_url}>PDF <${I} name="link" size=${13}/></a>`:'—'}</td>
   <td><button className="text detail" onClick=${()=>open(d.part_number)}>详情 ›</button></td></tr>`)}</tbody></table>
   ${!list.length&&html`<p className="loading">未找到匹配器件，请修改筛选条件。</p>`}</div>
   <div className="pager"><span>共 ${list.length} 个型号　·　每页 ${size} 条</span><div>
   <button disabled=${page<=1} onClick=${()=>move(page-1)}>‹</button>
   ${Array.from({length:pages},(_,i)=>html`<button key=${i} className=${i+1===page?'current':''} onClick=${()=>move(i+1)}>${i+1}</button>`)}
   <button disabled=${page>=pages} onClick=${()=>move(page+1)}>›</button></div></div>
 </section>`
}

export function Library(){
 const [version,reload]=state(0),[part,pick]=state('TK20A25D'),[detail,open]=state(''),[busy,wait]=state(false),[msg,notify]=state('')
 const [s,err]=useData('devices/summary',version),[data,error]=useData('devices?page_size=100',version)

 async function run(){
   wait(true);notify('')
   try{
    const r=await api('crawler/run',{mode:'indexed'})
    notify('离线重放完成 · 成功 '+r.success+' 条，失败 '+r.failed+' 条')
    reload(version+1)
   }catch(e){notify(e.message)}finally{wait(false)}
 }
 if(!s||!data)return html`<${Loading} error=${err||error}/>`
 const logs=s.logs, all=[...data.items].sort((a,b)=>a.id-b.id)
 return html`<div>
  <div className="title"><div><h1>器件参数库</h1><p>东芝功率 MOSFET　<span className="sep">/</span>　官网公开索引 · 离线导入</p></div>
    <div className="actions"><${Exports}/><button className="primary" disabled=${busy} onClick=${run}><${I} name="sync"/>${busy?'正在重放…':'重放参数库'}</button></div>
  </div>
  ${msg&&html`<p role="status" className="toast">${msg}<button className="text" onClick=${()=>notify('')}>关闭</button></p>`}
  <${Kpis} items=${[
   ['器件型号数',s.device_count,'个','chip'],['参数记录数',s.parameter_count,'条','db'],
   ['核心字段完整率',Number(fmt(s.completeness*100)), '%','check'],
   ['采集 / 导入成功率',logs.total?fmt(100*logs.success/logs.total):'—','%','bars',html`<span className="tag" title=${s.robots?.reason}>robots ${s.robots?.http_status??'未知'}</span>`]
  ]}/>
  <${Catalog} all=${all} part=${part} pick=${pick} open=${open}/>
  <div className="split" id="comparison"><${Scatter} all=${all} part=${part} pick=${pick}/><${Check} all=${all} part=${part} pick=${pick}/></div>
  <${Audit} version=${version}/>
  ${detail&&html`<${Detail} part=${detail} close=${()=>open('')}/>`}
 </div>`
}

