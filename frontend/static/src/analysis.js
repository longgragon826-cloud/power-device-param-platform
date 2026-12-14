import {html,state,useData,Loading,Heading,fmt,Kpis,Chart,axis,Exports} from './ui.js'

function Curve({data,title,name,color}){
 const peak=Math.max(...data.map(p=>Math.abs(p[1])))
 const [factor,unit]=peak<1e-6?[1e9,'nA']:peak<1e-3?[1e6,'μA']:peak<1?[1000,'mA']:[1,'A']
 const option={
   grid:{left:65,right:26,bottom:58,top:45},
   tooltip:{trigger:'axis',renderMode:'richText',formatter:arr=>arr.map(p=>p.value[0]+' V\n'+p.value[1].toPrecision(6)+' '+unit).join('')},
   xAxis:{...axis,scale:true,name:'电压 (V)',nameGap:33,nameLocation:'middle',splitNumber:4},
   yAxis:{...axis,scale:true,name:'电流 ('+unit+')',splitNumber:5,axisLabel:{formatter:x=>Number(x.toPrecision(4))}},
   dataZoom:[{type:'inside',filterMode:'none',zoomOnMouseWheel:'ctrl'}],
   series:[{type:'line',showSymbol:false,lineStyle:{width:2.5,color},itemStyle:{color},data:data.map(([v,i])=>[v,i*factor]),
     areaStyle:{color:{type:'linear',x:0,y:0,x2:0,y2:1,colorStops:[{offset:0,color:color+'33'},{offset:1,color:color+'02'}]}}}]
 }
 return html`<section><${Heading} icon="wave" title=${title}><span className="muted">${data.length} 点</span><//><${Chart} id=${name} options=${option} height=${315}/></section>`
}
export function Waves({uid,select}){
 const [records,err]=useData('analysis/test-records')
 const row=records?.items.find(x=>x.device_uid===uid)||records?.items[0]
 const [d,error]=useData(row?'analysis/test-records/'+encodeURIComponent(row.device_uid)+'/curves':null)
 if(!row)return html`<${Loading} error=${err}/>`
 return html`<div>
   <div className="title"><div><h1>波形分析</h1><p>NASA 器件实测 V-I 曲线　/　共 ${records.total} 个器件</p></div>
    <select aria-label="选择 NASA 器件" className="device-select" value=${row.device_uid} onChange=${e=>select(e.target.value)}>
    ${records.items.map(r=>html`<option key=${r.device_uid} value=${r.device_uid}>${r.device_model}　·　${r.is_aged?'老化':'新器件'}　·　#${r.part_id}</option>`)}</select></div>
   <${Kpis} items=${[['实测阈值 Vth',fmt(row.vth_measured,4),'V','pulse'],['实测击穿 V_BR',fmt(row.v_br_measured,3),'V','wave'],['扫描峰值电流',fmt(row.i_d_max_measured*1e6,2),'μA','bars'],['最高电压下漏电流',fmt(row.i_leak_vmax*1e6,4),'μA','diagnosis']]}/>
   ${d?.device_uid===row.device_uid?html`<div className="curves">
    <${Curve} title="导通 · Turn On" name="turn_on" data=${d.turn_on} color="#2167e8"/>
    <${Curve} title="漏电 · LeakageIV" name="leakage" data=${d.leakage} color="#009c8b"/>
    <${Curve} title="击穿 · Breakdown" name="breakdown" data=${d.breakdown} color="#7656d5"/>
   </div>`:html`<${Loading} error=${error}/>`}
   <section><${Heading} icon="diagnosis" title="器件关联校验"><span className="tag">${row.check_status}</span><//>
   <div className="pad"><div className="facts">${[['器件编号',row.device_uid],['型号',row.device_model],['类型',row.device_type],['阈值测试电流',row.test_conditions.vth_current_a*1e6+' μA'],['关断电阻',fmt(row.r_off_vmax/1e6,3)+' MΩ']].map(([k,v])=>html`<div key=${k}><small>${k}</small><b>${v}</b></div>`)}</div>
   <div className="verdict">${row.deviation_summary.reason==='model_not_in_database'?'无法校验 · 参数库中无精确匹配型号':'校验结果'}　${row.deviation_summary.reason}</div>
   <p className="muted">扫描峰值电流与额定漏极电流含义不同。实测击穿电压仅在测试条件可比且低于额定电压时提示复核。</p></div></section>
 </div>`
}

export function Metrics({diagnosis,showCurve}){
 const [metrics,error]=useData('analysis/overview'),[data,err]=useData('analysis/test-records')
 const [group,set]=state('')
 if(!metrics||!data)return html`<${Loading} error=${error||err}/>`
 const {task1:a,task2:b,task3:c,task4:d}=metrics
 const rows=data.items.filter(r=>!group||r.device_model===group)
 const cv=a.cv_results
 const models=[...new Set(cv.map(r=>r.model))]
 const strategies=[...new Set(cv.map(r=>r.imbalance_strategy))]
 const plot={
   legend:{top:12,itemWidth:12,itemHeight:9,textStyle:{color:'#52647a'}},
   grid:{left:46,right:18,top:56,bottom:41},tooltip:{trigger:'axis'},
   xAxis:{type:'category',axisLabel:{fontSize:11,formatter:x=>x==='LogisticRegression'?'Logistic':x},data:models},
   yAxis:{...axis,max:1},series:strategies.map(name=>({
    name,type:'bar',barMaxWidth:23,itemStyle:{borderRadius:[4,4,0,0]},
    data:models.map(model=>cv.find(r=>r.model===model&&r.imbalance_strategy===name)?.binary_pr_auc_mean)
   }))
 }
 return html`<div>
 <div className="title"><div><h1>${diagnosis?'故障诊断':'数据总览'}</h1><p>Tasks 1–4　/　既有实验结果 · 只读</p></div><${Exports}/></div>
 <${Kpis} items=${[
 ['AI4I · 二分类 PR-AUC',fmt(a.best_binary_model.binary_pr_auc_mean,4),'','bars'],
 ['NASA · 实测曲线',b.load_summary.n_csvs_validated,'条','wave'],
 ['NPC · 跨负载 Macro-F1',fmt(c.best_group_kfold_5.macro_f1,4),'','grid'],
 ['NASA · 零先验 ROC-AUC',fmt(d.best_nasa_same_family.roc_auc_mean,4),'','diagnosis']]}/>
 ${!diagnosis&&html`<div className="split"><section><${Heading} title="AI4I 交叉验证 · PR-AUC" icon="bars"/><${Chart} id="cv" options=${plot}/></section>
 <section><${Heading} title="实验指标与适用范围" icon="diagnosis"/><div className="pad">
 <p>Task 1　${a.best_binary_model.model} · ${a.best_binary_model.imbalance_strategy}　F1 ${fmt(a.best_binary_model.binary_f1_mean,4)}</p>
 <p>Task 2　同族 MOSFET 共 ${b.same_family_mosfet_significant_count} 项显著差异特征</p>
 <p>Task 3　${c.best_group_kfold_5.model} · GroupKFold　准确率 ${fmt(c.best_group_kfold_5.accuracy*100)}%</p>
 <p>Task 4　${d.best_nasa_same_family.detector}　老化样本 ${d.best_nasa_same_family.n_aged_test} 个</p>
 <div className="verdict">实验指标描述已有数据集上的表现，不能据此断定单台设备故障。</div>
 </div></section></div>`}
 <section><${Heading} title="NASA 器件校验明细" icon="list">
 <select value=${group} onChange=${e=>set(e.target.value)}><option value="">全部型号</option>${[...new Set(data.items.map(r=>r.device_model))].map(m=>html`<option key=${m}>${m}</option>`)}</select><//>
 <div className="caption">共 ${data.total} 个器件，${data.summary.unverifiable} 个无法校验 · 缺少官方同型号参考 ${data.summary.reasons.model_not_in_database||0} 个</div>
 <div className="scroll records"><table><thead><tr>${['器件编号','型号','组别','Vth (V)','V_BR (V)','漏电流 (μA)','状态','原因','操作'].map(t=>html`<th key=${t}>${t}</th>`)}</tr></thead>
 <tbody>${rows.map(r=>html`<tr key=${r.device_uid}><td>${r.device_uid}</td><td>${r.device_model}</td><td>${r.is_aged?'老化':'新器件'}</td><td>${fmt(r.vth_measured,4)}</td><td>${fmt(r.v_br_measured,3)}</td><td>${fmt(r.i_leak_vmax*1e6,4)}</td><td><span className="tag">${r.check_status}</span></td><td>${r.deviation_summary.reason}</td><td><button className="text" onClick=${()=>showCurve(r.device_uid)}>查看波形 ›</button></td></tr>`)}</tbody></table></div></section>
 <section><${Heading} title="系统闭环" icon="sync"/><div className="pad">官网参数采集与清洗　→　SQLite 版本管理　→　实测曲线与特征关联　→　型号与条件核对　→　超限提示与人工复核<p className="muted">复核时可追溯原始单位、测试条件与手册。既有模型评估独立展示，平台不改写实验结果。</p></div></section>
 </div>`
}

