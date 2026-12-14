import {createRoot} from './runtime.js'
import {html,state,effect,I,useData} from './ui.js'
import {Library} from './library.js'
import {Waves,Metrics} from './analysis.js'

const tabs=[['overview','数据总览','grid'],['diagnosis','故障诊断','diagnosis'],['waveforms','波形分析','wave'],['library','器件参数库','chip']]
function read(){
 const query=new URLSearchParams(location.search)
 return [tabs.find(t=>t[0]===query.get('tab'))?.[0]||'library',query.get('uid')||'']
}
function App(){
 const [[tab,uid],set]=state(read)
 const [health,error]=useData('health')
 function go(key,id=''){
  history.pushState(null,'','?'+new URLSearchParams(id?{tab:key,uid:id}:{tab:key}))
  set([key,id]);window.scrollTo(0,0)
 }
 effect(()=>{
    const back=()=>set(read())
    window.addEventListener('popstate',back)
    return ()=>window.removeEventListener('popstate',back)
 },[])
 return html`<header><div className="shell">
 <div className="brand"><div className="logo"><${I} name="pulse" size=${26}/></div>射频电源智能故障诊断平台</div>
 <nav>${tabs.map(([id,label,icon])=>html`<button key=${id} className=${tab===id?'active':''} onClick=${()=>go(id)}><${I} name=${icon}/>${label}</button>`)}</nav>
 <span className="health"><i className=${health?'ok':'off'}/>${health?'服务正常':error?'服务异常':'连接中'}</span>
 </div></header>
 <main className="shell">${tab==='library'?html`<${Library}/>`:tab==='waveforms'?html`<${Waves} uid=${uid} select=${id=>go(tab,id)}/>`:html`<${Metrics} key=${tab} diagnosis=${tab==='diagnosis'} showCurve=${id=>go('waveforms',id)}/>`}</main>`
}
createRoot(document.getElementById('root')).render(html`<${App}/>`)

