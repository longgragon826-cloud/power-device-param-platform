import {html,state,effect,api,fmt,Chart,axis,Heading,I} from './ui.js'

function Range({device,value}){
 const min=device.vth_min,max=device.vth_max
 if(min==null||max==null)return html`<p>未提供完整参考区间</p>`
 const val=value===''?null:Number(value)
 const warn=val!=null&&(val<min||val>max)
 const option={
  grid:{top:45,bottom:32,left:24,right:25},
  xAxis:{...axis,min:Math.floor(Math.min(0,val??min,min)),max:Math.ceil(Math.max(max,val??max)+0.5),name:'V',splitNumber:6},
  yAxis:{type:'category',data:[''],show:false},
  series:[{type:'bar',data:[min],stack:'r',itemStyle:{color:'transparent'},silent:true},
   {type:'bar',stack:'r',data:[max-min],barWidth:18,itemStyle:{color:'#99dcd5',borderRadius:5},
    label:{show:true,position:'inside',formatter:min+' – '+max+' V',color:'#075a55',fontWeight:600},
    markLine:val==null?undefined:{symbol:['none','circle'],symbolSize:7,lineStyle:{type:'solid',width:2,color:warn?'#db6821':'#1863db'},
      label:{formatter:value+' V',fontWeight:700},data:[{xAxis:val}]}}]
 }
 return html`<${Chart} id="range" height=${115} options=${option}/>`
}

export function Check({all,part,pick}){
 const [form,edit]=state({}),[result,set]=state(null),[busy,wait]=state(false),[error,fail]=state('')
 const device=all.find(d=>d.part_number===part)
 function demo(){
   pick('TK20A25D')
   edit({part:'TK20A25D',vth:'3.8',condition:'VDS = 10 V, ID = 1 mA, Ta = 25 °C',demo:true})
 }

 const fields=form.part===part?form:{}
 const change=(key,value)=>edit({...fields,part,[key]:value,demo:false})
 effect(()=>{
   set(null);fail('');wait(false)
   if(!fields.vth&&!fields.br)return
   let active=true
   wait(true)
   const timer=setTimeout(()=>{
     const measured_params={device_type:device.device_type}
     if(fields.vth)measured_params.vth_measured=Number(fields.vth)
     if(fields.br)measured_params.v_br_measured=Number(fields.br)
     api('analysis/parameter-check',{part_number:part,measured_params,simulated_demo:!!fields.demo,
        test_conditions:{vth_test_condition:fields.condition||'',v_br_test_condition:fields.brCondition||''}})
        .then(x=>{if(active)set(x)}).catch(e=>{if(active)fail(e.message)}).finally(()=>{if(active)wait(false)})
   },250)
   return ()=>{active=false;clearTimeout(timer)}
 },[form,part])
 function input(label,key,example,type='number'){
   return html`<label>${label}<input type=${type} step=${type==='number'?'any':undefined} placeholder=${example} value=${fields[key]||''}
   onInput=${e=>change(key,e.target.value)}/></label>`
 }
 const status={warning:'参数超限 · 建议复核',checked:'在参考范围内',unverifiable:'无法校验 · 条件不可比',partially_checked:'部分参数可校验'}
 return html`<section id="check">
  <${Heading} title="参数一致性校验" icon="check">
   <button className="soft" onClick=${demo}><${I} name="play" size=${14}/>加载 TK20A25D 超限演示</button>
  <//>
  <div className="pad">
   <div className="form">
    <label>器件型号<select value=${part} onChange=${e=>{edit({});pick(e.target.value)}}>${all.map(d=>html`<option key=${d.id}>${d.part_number}</option>`)}</select></label>
    ${input('实测阈值 Vth (V)','vth','输入电压')}
    ${input('实测击穿 V_BR (V)','br','输入电压')}
   </div>
   <div className="conditions">
    ${input('阈值测试条件','condition','按手册完整录入条件','text')}
    ${input('击穿测试条件','brCondition','按手册完整录入条件','text')}
   </div>
   <div className="caption">阈值参考区间 · ${device.vth_min} – ${device.vth_max} V　 /　额定 VDS · ${device.vds_max} V</div>
   <${Range} device=${device} value=${fields.vth||''}/>
   <div role="status" className=${'verdict '+(result?.status||'')}>
     ${result?html`<b>${fields.demo?'模拟演示 · ':''}${status[result.status]}</b>
       ${Object.entries(result.checks).map(([key,c])=>html`<strong key=${key}>${key==='vth'?'Vth':'V_BR'} 偏差　${fmt(c.deviation_v)} V / ${fmt(c.deviation_percent)}%</strong>`)}
       ${result.inconclusive_parameters?.length>0&&html`<span>${result.inconclusive_parameters.join('、')} 缺少可比条件</span>`}`:
       error||(busy?'校验中…':'输入实测值和对应条件后自动校验')}
   </div>
   <p className="muted">${fields.demo?'模拟演示，':''}实际校验须满足可比测试条件，参数超限不等于确定故障。</p>
  </div></section>`
}

export function Scatter({all,part,pick}){
 const selected=all.find(d=>d.part_number===part)
 const point=d=>[d.vds_max,d.rds_on_max,d.part_number]
 const points=all.filter(d=>d.rds_on_max>0&&d.vds_max!=null)
 const option={
   grid:{left:65,right:26,top:45,bottom:55},
   tooltip:{trigger:'item',renderMode:'richText',formatter:p=>points.filter(d=>d.vds_max===p.value[0]&&d.rds_on_max===p.value[1]).map(d=>d.part_number).join(' / ')+'\n'+p.value[0]+' V  ·  '+p.value[1]+' Ω'},
   xAxis:{...axis,name:'额定电压 VDS (V)',nameLocation:'middle',nameGap:33,min:0},
   yAxis:{...axis,type:'log',name:'RDS(on) (Ω)  ·  对数轴',nameLocation:'end',nameTextStyle:{align:'left'},minorSplitLine:{show:true,lineStyle:{color:'#f5f7fa'}}},
   series:[{type:'scatter',symbolSize:12,itemStyle:{color:'#367cf0',opacity:.8,borderColor:'white'},data:points.filter(d=>d!==selected).map(point)},
   {type:'scatter',symbolSize:17,data:points.includes(selected)?[point(selected)]:[],label:{show:true,formatter:part,position:selected.vds_max>650?'left':'right',color:'#0c817a',fontWeight:'bold'},
   itemStyle:{color:'#00a68c',opacity:1,borderWidth:5,borderColor:'rgba(0,166,140,.18)'}}]
 }
 return html`<section><${Heading} icon="scatter" title="额定电压与导通电阻"><span className="muted">${points.length} 个型号</span><//>
   <${Chart} id="scatter" height=${338} options=${option} click=${e=>pick(e.value[2])}/>
   <div className="selection"><i/>${part} <b>${selected.vds_max} V</b> <b>${selected.rds_on_max} Ω</b><span>点击散点切换器件</span></div>
 </section>`
}

