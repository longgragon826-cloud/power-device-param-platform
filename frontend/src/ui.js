import {React,htm,echarts} from './runtime.js'
export const html=htm.bind(React.createElement)
export const {useState:state,useEffect:effect,useRef:ref}=React
export const fmt=(x,n=2)=>x==null?'—':Number(x).toFixed(n)
export const date=x=>new Date(x).toLocaleString('sv-SE',{hour12:false})
export async function api(path,body){
  const response=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
  const data=await response.json()
  if(!response.ok) throw Error(typeof data.detail==='string'?data.detail:'请求失败 · HTTP '+response.status)
  return data
}
export function useData(path,version=0){
  const [value,set]=state(null), [error,fail]=state('')
  effect(()=>{
    let active=true
    set(null);fail('')
    if(path) api(path).then(x=>active&&set(x)).catch(e=>active&&fail(e.message))
    return ()=>{active=false}
  },[path,version])
  return [value,error]
}
export function Loading({error}){
  return html`<div className="loading" role="status">${error||'正在读取数据…'}</div>`
}
const paths={
 pulse:'M1 12h5l3-9 5 18 3-9h6',
 grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 diagnosis:'M12 2 3 6v6q0 6 9 10 9-4 9-10V6z M7 12h3l2-4 2 8 2-4h2',
 wave:'M2 12h3l2-6 3 12 3-16 3 20 3-10h3',
 chip:'M5 5h14v14H5z M9 9h6v6H9z M8 2v3m4-3v3m4-3v3M8 19v3m4-3v3m4-3v3M2 8h3m-3 4h3m-3 4h3m14-8h3m-3 4h3m-3 4h3',
 db:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
 check:'M21 11v1a9 9 0 1 1-6-8 M8 11l4 4 9-11',
 bars:'M4 19V9m6 10V4m6 15v-7m5 7H2',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
 sync:'M20 10a8 8 0 0 0-14-4L3 9m0-6v6h6 M4 14a8 8 0 0 0 14 4l3-3m0 6v-6h-6',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
 link:'M14 3h7v7M21 3 10 14M10 5H4v15h15v-6',
 list:'M8 5h13M8 12h13M8 19h13M3 5h1M3 12h1M3 19h1',
 scatter:'M3 3v18h18M9 15h.2M12 9h.2M17 12h.2M20 5h.2M7 10h.2',
 play:'M6 4l13 8-13 8z',
 arrow:'M5 12h14m-6-6 6 6-6 6',
 close:'M5 5l14 14M5 19 19 5'
}
export function I({name,size=18}){
 return html`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth=${name==='scatter'?2.8:1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d=${paths[name]}/></svg>`
}
export function Kpis({items}){
 return html`<div className="kpis">${items.map(([label,value,unit,icon,foot],i)=>html`
  <article key=${label} className=${'kpi tone'+i}><div className="tile"><${I} name=${icon} size=${25}/></div>
  <div><span>${label}</span><div className="num">${value}<small>${unit}</small></div></div>${foot}</article>`)}</div>`
}
export function Chart({options,click,height=300,id}){
 const el=ref(),instance=ref()
 effect(()=>{
   const chart=echarts.init(el.current,null,{renderer:'canvas'})
   instance.current=chart
   const observer=new ResizeObserver(()=>chart.resize())
   observer.observe(el.current)
   return ()=>{observer.disconnect();chart.dispose()}
 },[])
 effect(()=>{
   const c=instance.current
   c.setOption({animation:false,color:['#2166e8','#0caaa0','#8064dc'],textStyle:{fontFamily:'Microsoft YaHei, sans-serif',color:'#62728b'},...options},true)
   c.off('click')
   if(click)c.on('click',click)
 },[options,click])
 return html`<div className="chart" data-chart=${id} ref=${el} style=${ {height} }/>`
}
export const axis={type:'value',axisLabel:{color:'#65768d'},axisLine:{show:true,lineStyle:{color:'#dbe3ee'}},splitLine:{lineStyle:{color:'#e6ebf3',type:'dashed'}},nameTextStyle:{color:'#62728b'}}
export function Heading({icon,title,children}){
 return html`<div className="heading"><h2><${I} name=${icon} size=${20}/>${title}</h2>${children}</div>`
}
export function Exports(){
 return html`<details className="exports"><summary className="btn"><${I} name="download"/>导出 CSV ﹀</summary><div>
  ${[['devices','器件参数宽表'],['parameters','参数原始记录'],['nasa-check','NASA 校验结果'],['crawl-logs','采集日志']].map(([path,title])=>html`<a key=${path} href=${'/api/export/'+path+'.csv'} download>${title}</a>`)}
 </div></details>`
}

