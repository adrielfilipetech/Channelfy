import {tr, locale, shortDate} from "./i18n.js"
const num = n => n == null ? '—' : n.toLocaleString(locale)

const date = shortDate
const day = s => Date.parse(s.slice(0,10))/86400000
const axis = n => n.toLocaleString(locale,{notation:'compact',maximumFractionDigits:2})
// Cubic curves with horizontal tangents at local extrema, avoiding overshoots.
function path(points) {
  if (!points.length) return ''
  let d = 'M'+points[0]
  const slope = i => {
    if (i===0 || i===points.length-1) return 0
    const a=points[i][1]-points[i-1][1], b=points[i+1][1]-points[i][1]
    return a*b>0 ? 2*a*b/(a+b) : 0
  }
  for (let i=1; i<points.length; i++) {
    const [x,y]=points[i-1], [X,Y]=points[i], dx=(X-x)/3
    d+=` C${x+dx},${y+slope(i-1)/3} ${X-dx},${Y-slope(i)/3} ${X},${Y}`
  }
  return d
}

const gradient = (id,color) => `<defs><linearGradient id="${id}" x2="0" y2="1">
  <stop stop-color="${color}" stop-opacity=".21"/><stop offset="1" stop-color="${color}" stop-opacity=".012"/>
</linearGradient></defs>`

export function spark(vals, color, id) {
  const values = vals.filter(x=>x!=null)
  if (values.length<2) return ''
  const low=Math.min(...values), high=Math.max(...values)
  const points=values.map((v,i)=>[120*i/(values.length-1),high===low?23:44-(v-low)/(high-low)*39])
  const line=path(points)
  return `<svg class="spark" viewBox="0 0 120 54" preserveAspectRatio="none" aria-hidden="true">
    ${gradient(id,color)}<path d="${line} L120 54 L0 54Z" fill="url(#${id})"/>
    <path d="${line}" vector-effect="non-scaling-stroke" stroke-width="2" stroke="${color}" fill="none" stroke-linecap="round"/></svg>`
}

export function plot(el,data,metric) {
  const hourly=data.start===data.end, days=day(data.end)-day(data.start)+1
  const slots=hourly?24:days
  const points=Array.from({length:slots},(_,i)=>({
    label:hourly?String(i).padStart(2,'0')+'h':date(new Date((day(data.start)+i)*86400000).toISOString())
  }))
  for (const list of ['series','prior']) {
    for (const p of data[list]) {
      const idx=hourly?+p.at.slice(11,13):day(p.at)-day(data.start)+(list==='prior'?days:0)
      if (!points[idx]) continue
      points[idx][list]=!hourly && p.daily ? p.daily[metric] : p[metric]
      points[idx][list+'At']=date(p.at)+' · '+p.at.slice(11,16)
    }
  }
  const nums=points.flatMap(p=>[p.series,p.prior]).filter(n=>n!=null)
  if (!points.some(p=>p.series!=null)) {
    el.innerHTML=`<div class="empty">${tr('no_data_for_this_metric_in_this_period')}</div>`
    return
  }
  const w=el.clientWidth, h=el.clientHeight, yMax=h-33
  let min=Math.min(...nums),max=Math.max(...nums)
  const ticks=4
  if (max===min) {min=Math.max(0,min-2); max+=2}
  if (data.demo && !data.video && !hourly) min=0
  const rough=(max-min)/ticks, exp=10**Math.floor(Math.log10(rough))
  const step=Math.max(1,([1,1.25,1.5,2,2.5,3,4,5,6,7,8,9,10].find(n=>n*exp>=rough)||10)*exp)
  let lo=Math.floor(min/step)*step
  const actual=Math.max(1,Math.ceil(Math.max(step,(max-lo)/ticks)))
  const labels=Array.from({length:5},(_,i)=>lo+i*actual)
  const show= new Set(labels.map(axis)).size<5 ? num : axis
  const pad=Math.max(...labels.map(n=>show(n).length))*7+13
  const dx=(w-pad-18)/(slots-1)
  const x=i=>pad+i*dx, y=n=>yMax-((n-lo)/(ticks*actual))*(yMax-16)
  let html=gradient('area','var(--color-primary)')
  for (const n of labels) {
    html+=`<text x="0" y="${y(n)+4}">${show(n)}</text>
      <path d="M${pad} ${y(n)} H${x(slots-1)}" stroke="var(--color-border)" stroke-dasharray="4 4"/>`
  }
  const count=Math.min(slots,Math.max(3,Math.min(10,Math.floor((w-pad)/74))))
  for(let i=0;i<count;i++){
    const idx=Math.round(i*(slots-1)/(count-1))
    html+=`<text x="${x(idx)}" y="${h-7}" text-anchor="middle">${points[idx].label}</text>`
  }
  for (const key of ['prior','series']) {
    const current=key==='series'
    let segment=[]
    function draw(){
      if (!segment.length) return
      const d=path(segment), [lastX,lastY]=segment.at(-1)
      if(current) html+=`<path d="${d} L${lastX} ${yMax} L${segment[0][0]} ${yMax}Z" fill="url(#area)"/>`
      html+=`<path d="${d}" fill="none" stroke-linecap="round" stroke-linejoin="round" ${current?'stroke="var(--color-primary)" stroke-width="2.8"':'stroke="#ada6f5" stroke-width="2.1" stroke-dasharray="6 6"'}/>`
      if (segment.length===1 || current) html+=`<circle cx="${lastX}" cy="${lastY}" r="4.5" fill="${current?'var(--color-primary)':'#ada6f5'}" stroke="var(--surface)" stroke-width="2"/>`
      segment=[]
    }
    points.forEach((p,i)=>p[key]==null?draw():segment.push([x(i),y(p[key])]))
    draw()
  }
  el.innerHTML=`<svg aria-hidden="true">${html}</svg><div id="guide" hidden><i></i></div><div id="tip" hidden></div>`
  const tip=el.querySelector('#tip'), guide=el.querySelector('#guide')
  function hide(){tip.hidden=true;guide.hidden=true}
  function focus(i){
    const p=points[i]
    if(p?.series==null){hide();return}
    guide.hidden=tip.hidden=false
    guide.style.left=x(i)+'px'
    guide.firstChild.style.top=y(p.series)-20+'px'
    tip.innerHTML=`${p.seriesAt}<b>${num(p.series)} ${data.labels[metric].toLowerCase()}</b>`+
      (p.prior!=null?`<div>${tr('previous')} · ${num(p.prior)}</div>`:'')
    tip.style.left=Math.max(0,Math.min(w-tip.offsetWidth,x(i)+16+tip.offsetWidth>w?x(i)-tip.offsetWidth-16:x(i)+16))+'px'
    tip.style.top=Math.max(0,Math.min(yMax-tip.offsetHeight,y(p.series)-35))+'px'
  }
  el.onpointermove=e=>focus(Math.round((e.clientX-el.getBoundingClientRect().left-pad)/dx))
  el.onpointerleave=hide
  el.onblur=hide
  let idx=points.findLastIndex(p=>p.series!=null)
  el.onfocus=()=>focus(idx)
  el.onkeydown=e=>{
    if(['ArrowLeft','ArrowRight'].includes(e.key)){
      e.preventDefault()
      idx=Math.max(0,Math.min(slots-1,idx+(e.key==='ArrowRight'?1:-1)))
      focus(idx)
    }
  }
}
