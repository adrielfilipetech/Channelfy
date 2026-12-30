import {tr, locale, longDate, shortDate, relative, translate, languagePicker} from "./i18n.js"
import {plot,spark} from './chart.js'
const $ = s => document.querySelector(s)
const icon = (name,cls='')=>`<svg class="icon ${cls}" aria-hidden="true"><use href="/static/icons.svg#${name}"/></svg>`
const esc = s => String(s??'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const fmt = n=>n==null?'—':n.toLocaleString(locale)

const date = longDate
const stamp = s=>s?shortDate(s)+' · '+s.slice(11,16):'—'
const offset = (s,n)=>new Date(Date.parse(s)+n*86400000).toISOString().slice(0,10)
const interval = hours=>hours===1?tr("hourly"):hours<24?`${tr('every')} ${hours} ${tr('hours')}`:hours===24?tr("daily"):`${tr('every')} ${hours/24} ${tr('days')}`
const pages = {
  home:[tr("dashboard"),'LayoutDashboard'], overview:[tr("overview"),'ChartSpline'], channels:[tr("channels"),'MonitorPlay'],
  videos:[tr("videos"),'SquarePlay'], reports:[tr("reports"),'FileChartColumn'],
  runs:[tr("snapshots"),'Activity'], settings:[tr("settings"),'Settings']
}
const colors=['#7351f8','#2786f9','#f58b37']
const symbols={views:'Eye',subscribers:'UsersRound',uploads:'SquarePlay',likes:'ThumbsUp',comments:'MessageCircle'}
const formats={pdf:['PDF','FileText',tr("summary_with_charts_and_tables")],xlsx:['Excel (XLSX)','FileSpreadsheet',tr("all_snapshots_in_the_period")],png:[tr("image_png"),'Image',tr("high_resolution_visual_summary")]}
const modal=$('#modal')
let preset=28
const chosen=new Set()
let candidates=[]
let withComments=false, rankingTab='top', groupTab=''
let visible=50
let data, page='home', metric='views', sortKey='views', desc=true, search='', seq=0, timer, loading=false
let query={}
const channel = ()=>data.channels.find(c=>c.id===data.channel)
const selected = ()=>data.video?data.catalog.find(v=>v.id===data.video):null
const avatar = c=>c.image?`<img class="avatar" src="${esc(c.image)}" alt="">`:`<span class="avatar">${esc(c.title[0])}</span>`
const identity = c=>`${avatar(c)}<span class="ellipsis">${esc(c.title)}<small class="ellipsis">${esc(c.handle||'YouTube')}</small></span>`
const btn = (action,txt,symbol,cls='',val='')=>`<button class="btn ${cls}" data-action="${action}" data-value="${esc(val)}">${icon(symbol)}${txt}</button>`
const ibtn = (act,ico,title,val='',cls='')=>`<button class="icon-btn ${cls}" title="${esc(title)}" aria-label="${esc(title)}" data-action="${act}" data-value="${esc(val)}">${icon(ico)}</button>`
const item = (act,txt,val='',ico='',chosen=false)=>`<button class="${chosen?'chosen':''}" data-action="${act}" data-value="${esc(val)}">${ico?icon(ico):''}${txt}</button>`
const pop = (trigger,list,cls='btn',left=false)=>`<div class="pop"><button data-action="toggle" aria-expanded="false" class="${cls}">${trigger}${icon('ChevronDown','last')}</button><div class="popup ${left?'left':''}" hidden>${list}</div></div>`
const glyph = (name,color='var(--color-primary)')=>`<div class="glyph" style="--tint:${color}">${icon(name)}</div>`

function notify(message){
  const toast=$('#toast')
  toast.textContent=message
  toast.hidden=false
  clearTimeout(timer)
  timer=setTimeout(()=>toast.hidden=true,4500)
}
async function api(path,method='GET',body={}){
  const res=await fetch('/api/'+path,method==='GET'?{}:{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  const value=await res.json().catch(()=>null)
  if(!res.ok||!value) throw Error(translate(value?.error)||tr("operation_failed_check_the_server"))
  if(value.error)value.error=translate(value.error)
  return value
}
async function load(changes={},silent=false){
  fetching=true
  const id=++seq
  const next={...query,...changes}
  if(preset){delete next.start;delete next.end;next.days=preset}
  else delete next.days
  try{
    const params=page==='home'?{home:1,channel:next.channel||''}:next
    const out=await api('dashboard?'+new URLSearchParams(params))
    if(id!==seq) return
    if(data?.channel!==out.channel || data?.video!==out.video){
      chosen.clear();withComments=false
    }
    for(const k of Object.keys(out.labels||{}))out.labels[k]=translate(out.labels[k])
    for(const r of out.runs||[]){ r.origin=translate(r.origin);r.error=translate(r.error) }
    for(const v of out.catalog||[])v.comment_error=translate(v.comment_error)
    if(page==='home')out.channels.sort((a,b)=>(b.growth??-Infinity)-(a.growth??-Infinity))
    data=out
    query=next
    if(!data.metrics?.includes(metric)) metric='views'
    render(silent)
  }catch(e){
    if(!data) $('#content').innerHTML=`<section class="card empty">${esc(e.message)}${btn('retry',tr("retry"),'RefreshCw')}</section>`
    else if(!silent) notify(e.message)
  }finally{if(seq===id)fetching=false}
}
function ago(s){
  const n=Math.floor((new Date(data.now)-new Date(s))/60000)
  return n<1?tr("now"):n<60?relative(n,"minute"):n<1440?relative(Math.floor(n/60),"hour"):`${tr('on')} `+stamp(s)
}
function frame(){
  const c=page==='home'?null:channel()
  $('#nav').innerHTML=Object.entries(pages).map(([key,[name,i]],n)=>
    (n===0?`<div class="section">${tr('main')}</div>`:key==='runs'?`<div class="section">${tr('system')}</div>`:'')+
    `<a href="#${key}" ${page===key?'class="active" aria-current="page"':''}>${icon(i)}${name}</a>`).join('')
  $('#asideFoot').innerHTML=(data.demo?`<div class="demo-box">${icon('FlaskConical')}<strong>${tr('demo_mode')}</strong>
    <p>${tr('explore_the_dashboard_with_sample_data')}</p>${btn('connect',tr("connect_youtube"),'Plus')}</div>`:'')+
    `<div class="server inline"><i class="dot"></i>${tr('local_server')}</div>`
  const menu=data.channels.map(ch=>item('channel',avatar(ch)+`<span class="ellipsis">${esc(ch.title)}</span>`,ch.id,'',ch===c)).join('')
  $('#bar').innerHTML=`<div class="inline">${ibtn('menu','Menu',tr("open_menu"))}
    <a href="#home" class="bar-logo"><img width="34" height="34" alt="" src="/static/channelfy.svg">Channelfy</a>
    ${c?pop(identity(c),menu+'<hr>'+item('add',tr("add_channel"),'','Plus'),'channel',true):btn('add',tr("add_channel"),'Plus')}</div>
    <div class="inline">${data.demo?`<button class="short-demo" data-action="connect" title="${tr('connect_youtube')}">Demo</button>`:''}${c?`<span class="sync inline" title="${stamp(c.last_at)}">${tr('last_snapshot')} ${ago(c.last_at)}</span>
    ${ibtn('refresh','RefreshCw',tr("collect_now"))}<i class="line"></i>`:''}
    ${ibtn('theme',getEffectiveTheme()==='dark'?'Sun':'Moon',tr("toggle_theme"))}
    <button class="usage" data-action="usage" title="${tr('api_usage')}"><b>${fmt(data.requests24)}</b> ${tr('request_count')}<br>${tr('requests24')}</button></div>`
}
function periodButton(){
  const options={1:tr("today"),7:tr("last_7_days"),14:tr("last_14_days"),28:tr("last_28_days")}
  const match=Object.keys(options).find(n=>data.end===data.today&&data.start===offset(data.today,1-n))
  const text=options[match]||shortDate(data.start)+' – '+shortDate(data.end)
  return pop(icon('CalendarDays')+text,Object.entries(options).map(([n,s])=>item('period',s,n,'',match===n)).join('')+'<hr>'+item('custom',tr("custom_range"),'','CalendarDays'))
}
function heading(){
  let title=`<h1>${pages[page][0]}</h1>`, actions=''
  if(channel() && ['overview','videos','reports'].includes(page)){
    if(selected()) title=`<div class="title-line"><button class="link" data-action="back">${icon('ChevronLeft')}${tr('videos')}</button><h1>${esc(selected().title)}</h1></div>`
    actions=periodButton()
    if(page==='videos'&&!data.video) actions+=btn('add',tr("add_video"),'Plus','btn_act')
    else if(page!=='reports') actions+=pop(icon('Download')+tr("export"),commentOption()+Object.entries(formats).map(([k,v])=>item('export',v[0],k,v[1])).join(''),'btn btn_act')
  }
  if(page==='channels') actions=(data.demo?'':btn('newGroup',tr('new_group'),'Plus'))+btn('add',tr("add_channel"),'Plus','btn_act')
  if(page==='runs'&&channel()) actions=periodButton()+btn('refresh',tr("collect_now"),'RefreshCw','btn_act')
  return `<div class="heading between">${title}<div class="actions inline">${actions}</div></div>`
}
function stats(){
  return '<div class="kpis">'+data.metrics.map((key,i)=>{
    const n=data.latest[key], base=data.first[key]
    let caption=base==null||n==null?tr("unavailable"):data.count===1?tr("first_snapshot"):`${tr('start_of_period')} · ${fmt(base)}`
    let values=data.series.map(p=>p[key])
    if(data.count>1 && base>0 && n!=null){
      const direction=n>base?'gain':n<base?'loss':'stable'
      const arrow=n===base?'':icon(n>base?'ArrowUpRight':'ArrowDownRight')
      const change=((n-base)/base*100).toLocaleString(locale,{maximumFractionDigits:1})
      caption=`<span class="stat-change ${direction}" title="${tr('start_of_period')} · ${fmt(base)}">${arrow}${change}%</span> ${tr('in_period')}`
      if(data.demo && !data.video && data.start!==data.end && key!=='uploads') values=data.series.map(p=>p.daily[key])
    }
    return `<button class="card stat ${data.demo?'':'live'} ${fmt(n).length>9?'wide':''}" data-action="metric" data-value="${key}" title="${tr('show_on_chart')} · ${data.labels[key]}">
      <div class="inline stat-title">${glyph(symbols[key],colors[i])}${data.labels[key]}</div>
      <div class="value" ${fmt(n).length>11?'style="font-size:22px"':''}>${fmt(n)}</div>
      <div class="stat-footer">${caption}</div>${spark(values,colors[i],'kpi'+i)}</button>`
  }).join('')+'</div>'
}
function chart(){
  const hasPrior=data.prior.some(p=>p[metric]!=null)
  return `<section class="card chart"><div class="between chart-head">
    <h2>${data.video?tr("video_performance"):tr("channel_performance")}</h2>
    <div class="legend inline"><span>${tr('current_period')}</span>${hasPrior?`<span class="prev">${tr('previous_period')}</span>`:''}</div>
    ${pop(data.labels[metric],data.metrics.map(k=>item('metric',data.labels[k],k,symbols[k],metric===k)).join(''),'btn compact')}
    </div><div id="plot" role="figure" aria-label="${data.labels[metric]} ${data.start===data.end?tr("by_hour"):tr("by_day")}. ${tr('use_the_arrow_keys_to_inspect_values')}" tabindex="0"></div></section>`
}
function tableRows(full){
  const known=new Map(data.videos.map(v=>[v.id,v]))
  let rows
  if(full||rankingTab==='recent'){
    const all=data.catalog.map(v=>known.get(v.id)||v)
    rows=full?all.filter(v=>v.title.toLowerCase().includes(search.toLowerCase())):
      all.filter(v=>v.published && Date.parse(v.published)<=Date.parse(data.now))
        .sort((a,b)=>Date.parse(b.published)-Date.parse(a.published)).slice(0,5)
  }else{
    rows=rankingTab==='launches'?data.launches:data.top_videos.map(v=>({...v,trend:known.get(v.id)?.trend}))
  }
  if(full)rows.sort((a,b)=>{
    const x=a[sortKey],y=b[sortKey]
    if(x==null||y==null)return (x==null)-(y==null)
    return (desc?-1:1)*(typeof x==='string'?x.localeCompare(y):x-y)
  })
  return rows.slice(0,full?visible:10).map((v,i)=>`<tr>
    <td><div class="inline">${full?'':`<b class="rank">${i+1}</b>`}<button data-action="video" data-value="${esc(v.id)}" class="inline video">
    ${v.image?`<img loading="lazy" class="thumb" alt="" src="${v.thumbnail_id?`/api/thumbnail/${v.thumbnail_id}`:esc(v.image)}">`:glyph('SquarePlay')}
    <span><strong>${esc(v.title)}</strong><small>${full&&!data.demo?description(v)+' · ':''}${date(v.published)}</small></span></button></div></td>
    ${['views','likes','comments'].map(k=>`<td title="${tr('snapshot')} de ${stamp(v.at)}">${fmt(v[k])}</td>`).join('')}
    <td>${!full&&rankingTab==='launches'?stamp(v.at):spark(v.trend||[],'#7959fa','vid'+i)||'—'}</td>
    <td>${full&&!data.demo?ibtn('configure','Settings',tr("track_video"),v.id):ibtn('video','ChevronRight',tr("view_performance"),v.id)}</td>
    </tr>`).join('')||`<tr><td colspan="6" class="empty">${!full&&rankingTab==='launches'?tr('no_launch_data'):tr('no_videos_found_in_this_period')}</td></tr>`
}
function videoTable(full=false){
  const launches=!full&&rankingTab==='launches'
  const columns={title:tr("video"),views:tr("views"),likes:tr("likes"),comments:tr("comments")}
  return `<section class="card"><div class="between table-top">${full?`<h2>${tr("channel_videos")}</h2>`:tabs('ranking',[['top',tr('top_channel_videos')],['launches',tr('launch_ranking')],['recent',tr('recent_five')]],rankingTab)}
    ${full?`<label class="search">${icon('Search')}<input id="search" class="input" type="search" placeholder="${tr('search_videos')}" aria-label="${tr('search_videos')}" value="${esc(search)}"></label>`:
      `<div class="inline"><a href="#videos" class="link">${tr('view_all')} ${icon('ArrowRight')}</a></div>`}</div>
    ${launches&&channel().launch_days?`<p class="ranking-note">${tr('launch_basis')} · ${durationLabels[channel().launch_days]}</p>`:''}
    <div class="table-wrap"><table class="video-list"><thead><tr>${Object.entries(columns).map(([k,name])=>!full?`<th>${name}</th>`:`<th><button data-action="sort" data-value="${k}">${name}${sortKey===k?icon(desc?'ArrowDown':'ArrowUp'):''}</button></th>`).join('')}
      <th>${launches?tr('snapshot'):tr('trend')}</th><th></th></tr></thead><tbody id="videos">${tableRows(full)}</tbody></table></div>${full&&visible<data.catalog.length?btn('more',tr("show_more"),'ChevronDown','compact more'):''}</section>`
}
function readings(){
  if(!data.count)return ''
  return `<section class="card"><div class="table-top between"><h2>${data.video?tr("video_snapshots"):tr("channel_snapshots")}</h2>
    <small>${data.count>100?`${tr('latest_100_of')} `+fmt(data.count):fmt(data.count)+` ${tr('in_period')}`} · ${data.zone}</small></div>
    <div class="table-wrap history"><table><thead><tr><th>${tr('date_and_time')}</th>${data.metrics.map(k=>'<th>'+data.labels[k]+'</th>').join('')}</tr></thead>
    <tbody>${data.readings.map(r=>`<tr><td>${date(r.at)} · ${r.at.slice(11,19)}</td>${data.metrics.map(k=>`<td>${fmt(r[k])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section>`
}
function commentOption(){
  return data.demo?'':`<label class="include-comments"><span class="inline"><input type="checkbox" id="includeComments" ${withComments?'checked':''}>${tr('include_comments_and_replies')}</span>
    <small>${tr('all_saved_messages')} ${data.video?tr("for_this_video"):tr("for_videos_tracked_in_this_period")}. ${tr('for_png_the_zip_includes_a_spreadsheet')}</small></label>`
}
function reportList(){
  return `<section class="card panel"><h2>${tr('export_report')}</h2><p>${esc(selected()?.title||channel().title)} · ${date(data.start)} ${tr('to')} ${date(data.end)} · ${fmt(data.count)} ${tr('snapshots_alt')}</p>${commentOption()}${Object.entries(formats).map(([f,[name,i,desc]])=>
    `<div class="row-item between"><div class="inline">${glyph(i)}<div><strong>${name}</strong><p>${desc}</p></div></div>${btn('export',tr("download"),'Download','compact',f)}</div>`).join('')}</section>`
}
function tabs(action,options,current){
  return `<div class="category-tabs">${options.map(([id,label])=>
    `<button data-action="${action}" data-value="${id}" aria-pressed="${id===current}">${esc(label)}</button>`).join('')}</div>`
}
function groupPicker(c){
  return `<select class="select group-picker" aria-label="${tr('group')} · ${esc(c.title)}" data-group="${esc(c.id)}">
    <option value="">${tr('ungrouped')}</option>${data.groups.map(g=>
      `<option value="${g.id}" ${g.id===c.group_id?'selected':''}>${esc(g.name)}</option>`).join('')}</select>`
}
function channelsPanel(){
  const active=data.groups.find(g=>String(g.id)===groupTab)
  if(!active && groupTab!=='none')groupTab=''
  const channels=data.channels.filter(c=>!groupTab||(active?c.group_id===active.id:!c.group_id))
  const filters=data.demo?'':tabs('filterGroup',[['',tr('all_groups')],...data.groups.map(g=>[String(g.id),g.name]),['none',tr('ungrouped')]],groupTab)

  return `<section class="card panel"><header><h2>${tr('tracked_channels')}</h2><p>${tr('videos_inherit_the_channel_schedule_by_def')}</p></header>
    <div class="between">${filters}${active?ibtn('deleteGroup','Trash2',tr('delete_group'),active.id,'danger'):''}</div>
    ${channels.length?'':`<p>${tr('empty_group')}</p>`}${channels.map(c=>
    `<div class="between row-item"><button class="channel" data-action="channel" data-value="${esc(c.id)}">${identity(c)}</button>
    <div><strong>${interval(c.hours)}</strong><p>${tr('next_snapshot')} · ${stamp(c.next_at)}</p></div>
    <div class="inline">${data.demo?btn('connect',tr("connect_youtube"),'Plus','compact'):groupPicker(c)+btn('launch',tr("new_releases"),'Zap','compact',c.id)+btn('interval',tr("edit_interval"),'Clock3','compact',c.id)+ibtn('remove','Trash2',tr("remove_channel"),c.id,'danger')}</div></div>`).join('')}</section>`
}
function runsPanel(){
  const c=channel()
  return `<section class="card panel"><div class="between"><div><h2>${interval(c.hours)}</h2><p>${tr('next_snapshot')} · ${stamp(c.next_at)} · ${data.zone}</p></div>
    ${btn('interval',tr("edit_interval"),'Clock3','compact',c.id)}</div></section>
    <section class="card"><div class="table-top between"><h2>${tr('snapshot_history')}</h2><small>${tr('up_to_100_entries_per_period')}</small></div><div class="table-wrap history"><table>
    <thead><tr><th>${tr('date_and_time')}</th><th>${tr('type')}</th><th>${tr('videos')}</th><th>${tr('status')}</th></tr></thead><tbody>
    ${data.runs.map(r=>`<tr><td>${date(r.at)} · ${r.at.slice(11,19)}</td><td>${r.origin}</td><td>${fmt(r.count)}</td><td>${r.error?`<span class="danger">${esc(r.error)}</span>`:`<span class="badge-kit badge-kit--success">${tr('completed')}</span>`}</td></tr>`).join('')}</tbody></table></div></section>`
}
async function showBackups(){
  const box=$('#backupInventory')
  try{
    const {files,limit}=await api('backups')
    const size=new Intl.NumberFormat(locale,{minimumFractionDigits:2,maximumFractionDigits:2})
    box.innerHTML=`<div class="between"><strong>${tr('automatic_backups')}</strong><strong>${files.length} / ${limit}</strong></div>
      <p>${tr('backup_rotation')}</p>
      ${files.map(f=>`<div class="between"><span>${esc(f.name)}</span><strong>${size.format(f.bytes/1000000)} MB</strong></div>`).join('')}`
  }catch{
    box.textContent=tr('backup_list_failed')
  }
}

function settingsPanel(){
  return languagePicker()+`<section class="card panel"><h2>${tr('youtube_connection')}</h2>
    <div class="row-item between"><div><strong>YouTube Data API v3</strong>
    <p>${tr('rotation_help')}</p></div>
    ${btn('usage',tr('api_usage'),'Activity')}${btn('connect',tr('add_api'),'KeyRound')}</div>
    <div class="row-item"><strong>${tr('data_and_privacy')}</strong>
    <p>${tr('public_youtube_snapshots_stay_in_local_pos')}</p>
    <p><a target="_blank" rel="noopener" href="https://www.youtube.com/t/terms">${tr('youtube_terms')}</a> · <a target="_blank" rel="noopener" href="https://policies.google.com/privacy">${tr('google_privacy')}</a></p></div></section>
    <section class="card panel"><h2>${tr('local_server')}</h2>
    <div class="row-item between"><strong>${tr('time_zone')}</strong>${data.zone}</div>
    <div class="row-item between"><strong>${tr('videos_per_channel')}</strong>${channel()?modeLabel(channel()):data.recent+' '+tr('most_recent')}</div>
    <div class="row-item between"><div><strong>${tr('postgresql_backup')}</strong><p>${tr('daily_at_03_00_backups_folder')}</p><p>${tr('includes_all_channels_comments_and_thumbna')}</p></div>${btn('backup',tr("download_backup"),'Download','compact')}</div>
    <div class="row-item" id="backupInventory" aria-live="polite"></div>
    <div class="row-item between"><strong>${tr('appearance')}</strong>${btn('theme',tr("toggle_theme"),'Sun','compact')}</div></section>`
}
const growthFormat=new Intl.NumberFormat(locale,{style:'percent',maximumFractionDigits:2,signDisplay:'exceptZero'})
const compactCount=new Intl.NumberFormat(locale,{notation:'compact',maximumFractionDigits:2})
let featuredId='', paused=false, slideTimer
function revealRank(){
  const row=$('.home-row.current'), list=$('.rank-list')
  if(row && list.scrollHeight>list.clientHeight)
    list.scrollTop=row.offsetTop-(list.clientHeight-row.offsetHeight)/2
}
function rotate(step){
  const channels=data.channels
  const i=channels.findIndex(c=>c.id===featuredId)
  featuredId=channels[(i+step+channels.length)%channels.length].id
  $('#spotlight').innerHTML=spotlight()
  document.querySelectorAll('[data-show]').forEach(el=>el.classList.toggle('current',el.dataset.show===featuredId))
  revealRank()
}
function startSlides(){
  clearInterval(slideTimer)
  if(paused||page!=='home'||data.channels.length<2)return
  slideTimer=setInterval(()=>{
    if(!document.hidden&&!modal.open&&$('#spotlight')&&!$('#spotlight:focus-within'))rotate(1)
  },10000)
}
const averageFormat=new Intl.NumberFormat(locale,{maximumFractionDigits:1})
const perVideo=n=>n==null?'—':n>=10000?compactCount.format(n):averageFormat.format(n)
function spotlight(){
  const channels=data.channels, i=channels.findIndex(c=>c.id===featuredId), c=channels[i]
  const leader=c.launch_leader
  return `<div class="between"><button class="channel" data-action="channel" data-value="${esc(c.id)}">${identity(c)}</button>
    <small>${tr('last_snapshot')} · ${stamp(c.summary.at)}　${i+1} / ${data.channels.length}</small></div>
    <div class="home-stats">${['views','subscribers','uploads'].map((k,j)=>`<div>
      <div class="inline">${glyph(symbols[k],colors[j])}${data.labels[k]}</div><strong title="${fmt(c.summary[k])}">${c.summary[k]>=1e8?compactCount.format(c.summary[k]):fmt(c.summary[k])}</strong></div>`).join('')}
      <div><div class="inline">${glyph(symbols.comments,'#16ae85')}${tr('engagement_average')}</div>
      <strong class="engagement">${perVideo(c.likes_per_video)} <span>/</span> ${perVideo(c.comments_per_video)}</strong></div></div>
    ${leader?`<button class="launch-leader" data-action="launchRanking" data-value="${esc(c.id)}">
      ${leader.image?`<img class="thumb" alt="" src="${esc(leader.image)}">`:glyph('SquarePlay')}
      <span><b>1/${c.launch_count} · ${tr('launch_ranking')}</b><strong>${esc(leader.title)}</strong>
      <small>${fmt(leader.views)} ${tr('views').toLowerCase()} · ${durationLabels[c.launch_days]}</small></span>
      ${icon('ChevronRight')}</button>`:''}
    ${btn('channel',tr('overview'),'ArrowRight','compact',c.id)}`
}
function homePanel(){
  if(!data.channels.some(c=>c.id===featuredId))featuredId=data.channels[0].id
  const controls=data.channels.length>1?`<div class="inline">
    ${ibtn('prevSlide','ChevronLeft',tr('previous_channel'))}
    <button class="btn compact" data-action="pauseSlides">${paused?tr('resume_slides'):tr('pause_slides')}</button>
    ${ibtn('nextSlide','ChevronRight',tr('next_channel'))}</div>`:''
  return `<div class="wall"><section class="card panel showcase"><div id="spotlight" aria-live="off">${spotlight()}</div>${controls}</section>
    <section class="card panel ranking"><h2>${tr('growth_title')} · ${data.channels.length}</h2>
    <p>${tr('growth_window')}</p><div class="rank-list">
    ${data.channels.map((c,i)=>`<button class="home-row ${c.id===featuredId?'current':''}" data-show="${esc(c.id)}" data-action="channel" data-value="${esc(c.id)}">
      <b>${c.growth==null?'—':i+1}</b><span class="channel">${identity(c)}</span>
      <strong>${c.growth==null?'—':growthFormat.format(c.growth)}</strong></button>`).join('')}</div></section></div>`
}
function body(){
  if(page==='home'&&data.channels.length)return homePanel()
  if(page==='settings')return settingsPanel()
  if(page==='channels' && (channel()||data.groups.length))return channelsPanel()
  if(page==='videos'&&!channel())return `<section class="card empty">${btn('pickVideos',tr('compare'),'ChartNoAxesCombined','btn_act')}</section>`
  if(!channel())return `<section class="card empty">${icon('MonitorPlay')}<h2>${tr('add_your_first_channel')}</h2>${tr('paste_a_handle_or_youtube_link_to_save_you')}${btn('add',tr("add_channel"),'Plus','btn_act')}</section>`
  if(page==='runs')return runsPanel()+readings()
  let html=data.runs[0]?.error?`<div class="alert alert--warning">${icon('CircleAlert')}${esc(data.runs[0].error)}</div>`:''
  if(page==='videos'&&!selected())return html+launchPanel()+`<section class="card panel compare-bar">
    <div class="between">${btn('mode',modeLabel(channel()),'SlidersHorizontal','compact')}
    ${btn('pickVideos',tr('compare'),'ChartNoAxesCombined','btn_act')}</div></section>`+videoTable(true)
  if(selected()&&!data.demo)html+=`<div class="between"><a href="https://www.youtube.com/watch?v=${esc(data.video)}" target="_blank" rel="noopener" class="link">${tr('watch_on_youtube')} ${icon('ExternalLink')}</a></div>${trackingPanel(selected())}`
  if(!data.latest)return html+`<section class="card empty">${icon('CalendarDays')}<h2>${tr('no_snapshots_in_this_period')}</h2>${tr('choose_another_period_to_see_available_dat')}${btn('period',tr("last_28_days"),'CalendarDays','','28')}</section>`+(page==='overview'&&!selected()?videoTable():'')
  if(page==='reports')html+=reportList()
  if(!data.demo && data.count===1)html+=`<div class="alert alert--info">${tr('first_snapshot_saved_the_chart_shows_the_l')}</div>`
  html+=stats()+chart()
  if(selected()&&!data.demo)html+=extras()
  if(selected()||page==='reports')html+=readings()
  if(!selected()&&page!=='reports')html+=videoTable()
  const note=data.demo?tr("demo_with_fictional_data")+
    (!data.video&&data.start!==data.end?` ${tr('the_chart_shows_daily_values')}`:''):
    `YouTube Data API v3 · ${tr('cumulative_totals_last_snapshot_on')} ${stamp(data.latest.at)}. `+
    tr("a_dash_indicates_missing_data")
  return html+`<p class="notice">${icon('Info')}${note}</p>`
}
let observer
function render(live=false){
  const searchInput=live&&$('#search:focus')
  const opened=live?[...document.querySelectorAll('.conversation details[open]')].map(el=>el.dataset.thread):[]
  const scroll=live?[...document.querySelectorAll('.threads,.table-wrap')].map(el=>[el.scrollLeft,el.scrollTop]):[]
  if(live&&page==='settings'&&$('#backupInventory')){frame();showBackups();return}
  document.title='Channelfy · '+pages[page][0]
  frame()
  $('#content').innerHTML=heading()+'<div class="stack">'+body()+'</div>'
  if(page==='settings')showBackups()
  if(page==='home')revealRank()
  if(!live||!slideTimer)startSlides()
  if(searchInput&&$('#search')){
    $('#search').focus({preventScroll:true})
    $('#search').setSelectionRange(searchInput.selectionStart,searchInput.selectionEnd)
  }
  if(live){
    document.querySelectorAll('.conversation details').forEach(el=>el.open=opened.includes(el.dataset.thread))
    document.querySelectorAll('.threads,.table-wrap').forEach((el,i)=>{if(scroll[i])el.scroll(...scroll[i])})
  }
  observer?.disconnect()
  const el=$('#plot')
  if(el){
    observer=new ResizeObserver(()=>plot(el,data,metric))
    observer.observe(el)
  }
}
function dialog(title,fields,label,callback,del=false){
  modal.innerHTML=`<div class="between"><h2>${title}</h2>${ibtn('close','X',tr("close"))}</div>
  <form class="form">${fields}<div class="alert alert--error" hidden></div>
  <button class="btn ${del?'btn_del':'btn_act'}" type="submit">${label}</button></form>`
  modal.showModal()
  const form=modal.querySelector('form')
  form.onsubmit=async e=>{
    e.preventDefault()
    const b=form.querySelector('button[type=submit]'), err=form.querySelector('.alert--error')
    b.disabled=true; b.textContent=tr("please_wait");err.hidden=true
    try{
      await callback(Object.fromEntries(new FormData(form)))
      if(form.isConnected)modal.close()
    }catch(ex){err.textContent=ex.message;err.hidden=false}
    finally{b.disabled=false;b.textContent=label}
  }
}
const field = (name,label,type='text',attrs='')=>`<label class="field"><span class="field-label">${label}</span><input class="input" type="${type}" name="${name}" ${attrs} required></label>`
function hoursField(value){
  return `<label class="field"><span class="field-label">${tr('collection_interval')}</span><div class="select-wrap">
    <select class="select" name="hours">${data.intervals.map(n=>`<option value="${n}" ${value===n?'selected':''}>${interval(n)}</option>`).join('')}</select></div></label>`
}
function usageRows({keys,other}){
  const total=keys.reduce((n,k)=>n+k.count,other)
  const rows=keys.map(k=>`<div class="between key-row">
    <div><strong>${esc(k.note||tr('api_key_alt'))}</strong><p>•••• ${esc(k.suffix)}</p></div>
    <b>${fmt(k.count)}</b>${k.managed?'':ibtn('removeKey','Trash2',tr('remove_api'),k.id,'danger')}
  </div>`).join('')
  return `<p><strong>${fmt(total)} ${tr('request_count')} ${tr('requests24')}</strong></p>
    ${rows}${other?`<div class="between key-row"><span>${tr('other_api')}</span><b>${fmt(other)}</b></div>`:''}`
}
async function showUsage(){
  const usage=await api('keys')
  modal.innerHTML=`<div class="between"><h2>${tr('api_usage')}</h2>${ibtn('close','X',tr('close'))}</div>
    <div class="form"><div id="key-usage">${usageRows(usage)}</div>
    <p>${tr('rotation_help')}</p>${btn('connect',tr('add_api'),'Plus','btn_act')}</div>`
  modal.showModal()
}
let usageTimer
function refreshUsage(){
  const list=$('#key-usage')
  if(!modal.open||!list||usageTimer)return
  usageTimer=setTimeout(async()=>{
    usageTimer=null
    if(!modal.open||!list.isConnected)return
    try{list.innerHTML=usageRows(await api('keys'))}catch(err){notify(err.message)}
  },1000)
}
function connect(){
  const first=!data.key
  dialog(tr("connect_youtube"),`<p>${tr('enable_youtube_data_api_v3_in')} <a href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" target="_blank" rel="noopener">Google Cloud</a> ${tr('and_create_an')} <a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noopener">${tr('api_key')}</a> ${tr('restricted_to_this_service')}</p>
    ${field('key',tr("api_key_alt"),'password',`placeholder="${tr('paste_your_key')}" autocomplete="off" minlength="20" maxlength="160"`)}
    <label class="field">${tr('api_note')}<input class="input" name="note" maxlength="160" autocomplete="off"></label>
    <p>${tr('the_server_checks_your_key_with_google_and')} <a href="https://www.youtube.com/t/terms" target="_blank" rel="noopener">${tr('youtube_terms')}</a>. ${tr('see_the')} <a href="https://policies.google.com/privacy" target="_blank" rel="noopener">${tr('google_privacy_policy')}</a>.</p>`,
    tr("verify_and_save"),async values=>{
      await api('key','POST',values)
      await load({channel:'',video:''})
      notify(tr("key_verified_and_saved"))
      if(first&&!data.channels.length)add()
    })
}
function add(){
  if(!data.key)return connect()
  dialog(tr("add_channel_or_video"),field('target',tr("handle_id_or_youtube_link"),'text',`placeholder="${tr('channel_or_https_youtu_be')}" maxlength="500"`)+
    hoursField(24)+`<p>${tr('adding_a_video_also_tracks_its_channel_exi')}</p>`,
    tr("start_tracking"),async values=>{
      const result=await api('channels','POST',{...values,hours:+values.hours})
      preset=28;query={channel:result.id,video:result.video||''}
      await navigate(result.video?'videos':'overview',query.video)
      notify(result.error||tr("first_snapshot_saved_to_postgresql"))
    })
}
function changeInterval(id){
  if(data.demo)return connect()
  const c=data.channels.find(v=>v.id===id)
  dialog(tr("edit_interval"),`<p>${esc(c.title)}</p>`+hoursField(c.hours)+`<p>${tr('the_next_check_is_scheduled_from_the_last')}</p>`,tr("save_interval"),async v=>{
    await api('channels/'+id,'PATCH',{hours:+v.hours})
    await load(); notify(tr("interval_updated"))
  })
}
function remove(id){
  const c=data.channels.find(v=>v.id===id)
  dialog(tr("remove_channel_alt"),`<p>${tr('removing')} <strong>${esc(c.title)}</strong>${tr('will_delete_its_history_and_video_data_exi')}</p>`,tr("remove_channel_and_history"),async ()=>{
    await api('channels/'+id,'DELETE')
    await load({channel:'',video:''});notify(tr("channel_removed"))
  },true)
}
function custom(){
  const attrs=`max="${data.today}"`
  dialog(tr("custom_period"),`<div class="form-row">${field('start',tr("start"),'date',attrs+` value="${data.start}"`)}${field('end',tr("end"),'date',attrs+` value="${data.end}"`)}</div><p>${tr('select_a_single_day_for_hourly_data')}</p>`,
    tr("apply_range"),async v=>{
      if(v.start>v.end)throw Error(tr("start_date_must_precede_end_date"))
      preset=0; await load(v)
    })
}
async function download(fmt){
  if(!data.latest)return notify(tr("no_snapshots_to_export_for_this_period"))
  const params=new URLSearchParams({start:data.start,end:data.end,channel:data.channel,video:data.video,metric})
  const include=withComments&&!data.demo
  if(include)params.set('comments','1')
  const ext=include&&fmt==='png'?'zip':fmt
  const filename=`channelfy-${data.video||data.channel}-${data.start}-${data.end}${include?'-comentarios':''}.${ext}`
  notify(tr("generating_report"))
  const res=await fetch('/api/export/'+fmt+'?'+params)
  if(!res.ok)throw Error(translate((await res.json().catch(()=>null))?.error)||tr("export_failed"))
  const a=document.createElement('a')
  a.href=URL.createObjectURL(await res.blob())
  a.download=filename
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  notify(tr("report_ready"))
}
function closeMenus(){
  document.querySelectorAll('.popup:not([hidden])').forEach(m=>{
    m.hidden=true; m.previousElementSibling.setAttribute('aria-expanded','false')
  })
}
function navigate(target,video=''){
  document.body.classList.remove('open')
  chosen.clear()
  clearInterval(slideTimer)
  slideTimer=null
  page=target
  search='';sortKey='views';desc=true;metric='views'
  if(location.hash!=='#'+page)history.pushState(null,'','#'+page)
  window.scrollTo(0,0)
  return load({video})
}
function route(){
  const target=location.hash.slice(1)
  return navigate(Object.hasOwn(pages,target)?target:'home')
}
window.addEventListener('hashchange',route)
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){closeMenus();document.body.classList.remove('open')}
})
document.addEventListener('change',async e=>{
  const el=e.target
  if(!el.dataset.group)return
  el.disabled=true
  try{
    await api('channels/'+el.dataset.group,'PATCH',{group_id:Number(el.value)||null})
    await load()
  }catch(error){notify(error.message);render()}
})
document.addEventListener('input',e=>{
  if(e.target.id==='includeComments')withComments=e.target.checked
  if(e.target.dataset.compare){
    const id=e.target.dataset.compare
    if(e.target.checked)chosen.add(id);else chosen.delete(id)
    updateComparison()
  }
  if(e.target.id==='compareSearch')filterCandidates()
  if(e.target.id==='search'){
    search=e.target.value
    $('#videos').innerHTML=tableRows(true)
  }
})
document.addEventListener('click',async e=>{
  const b=e.target.closest('[data-action]')
  if(b?.dataset.action!=='menu' && e.target.closest('#bar'))document.body.classList.remove('open')
  if(b?.dataset.action==='toggle'){
    const list=b.nextElementSibling, opening=list.hidden
    closeMenus()
    list.hidden=!opening;b.setAttribute('aria-expanded',String(opening));return
  }
  if(e.target.closest('.include-comments'))return
  closeMenus()
  const link=e.target.closest('a[href^="#"]')
  if(link){e.preventDefault();await navigate(link.hash.slice(1));return}
  if(!b)return
  const v=b.dataset.value
  try{
    switch(b.dataset.action){
      case 'prevSlide':rotate(-1);startSlides();break
      case 'nextSlide':rotate(1);startSlides();break
      case 'pauseSlides':
        paused=!paused
        b.textContent=paused?tr('resume_slides'):tr('pause_slides')
        startSlides();break
      case 'retry':return route()
      case 'menu':document.body.classList.toggle('open');break
      case 'closeMenu':document.body.classList.remove('open');break
      case 'close':modal.close();break
      case 'theme':toggleTheme(null);frame();break
      case 'settings':return navigate('settings')
      case 'launchRanking':
        query.channel=v
        rankingTab='launches'
        await navigate('overview')
        $('[data-action="ranking"][aria-pressed="true"]')?.scrollIntoView({block:'center',inline:'nearest'})
        break
      case 'channel':rankingTab='top';query.channel=v;return navigate('overview')
      case 'video':return navigate('videos',v)
      case 'back':return navigate('videos')
      case 'add':return add()
      case 'usage':return await showUsage()
      case 'removeKey':return dialog(tr('remove_api'),`<p>${esc(b.closest('.key-row').firstElementChild.innerText)} · ${tr('remove_api_help')}</p>`,tr('remove_api'),async()=>{
        await api('keys/'+v,'DELETE')
        await load()
        await showUsage()
      },true)
      case 'connect':return connect()
      case 'custom':return custom()
      case 'period':preset=+v;return load()
      case 'interval':return changeInterval(v)
      case 'remove':return remove(v)
      case 'sort':
        desc=sortKey===v?!desc:v!=='title';sortKey=v;render();break
      case 'metric':metric=v;render();break
      case 'export':await download(v);break
      case 'pickVideos':return await pickVideos()
      case 'selection':chosen.clear();filterCandidates();updateComparison();break
      case 'ranking':rankingTab=v;render();break
      case 'filterGroup':groupTab=v;render();break
      case 'newGroup':return dialog(tr('new_group'),field('name',tr('group'),'text','maxlength="50"'),tr('new_group'),async values=>{
        const group=await api('groups','POST',values)
        groupTab=String(group.id)
        await load()
      })
      case 'deleteGroup':return dialog(tr('delete_group'),`<p>${tr('keep_channels')}</p>`,tr('delete_group'),async ()=>{
        await api('groups/'+v,'DELETE')
        groupTab=''
        await load()
      },true)
      case 'compare':return compare()
      case 'launch':return launchForm(v)
      case 'backup':await backup(b);break
      case 'configure':return configureVideo(v)
      case 'mode':return modeForm()
      case 'replies':{
        const all=[...document.querySelectorAll('.conversation details')]
        const expand=all.some(t=>!t.open)
        all.forEach(t=>t.open=expand)
        b.textContent=expand?tr("collapse_replies"):tr("expand_replies")
        break
      }
      case 'reach':return reachForm()
      case 'more':visible+=50;render();break
      case 'pin':{
        const pinned=!data.catalog.find(x=>x.id===v).pinned
        await api('videos/'+v,'PATCH',{pinned,channel:data.channel})
        await load();notify(pinned?tr("video_pinned_for_future_checks"):tr("video_unpinned"));break
      }
      case 'refresh':{
        if(data.demo){await load();notify(tr("demo_refreshed_connect_youtube_to_save_rea"));return}
        if(loading)return
        loading=true;b.disabled=true
        try{
          const r=await api('channels/'+data.channel+'/collect','POST')
          await load();notify(r.error||tr("snapshot_saved_to_postgresql"))
        }finally{loading=false;b.disabled=false}
        break
      }
    }
  }catch(ex){notify(ex.message)}
})
let stream, pending=false, refreshTimer, fetching=false
route()
function scheduleRefresh(){
  if(pending&&!document.hidden&&refreshTimer)return
  pending=true
  refreshTimer=setTimeout(refreshLive,120)
}
async function refreshLive(){
  refreshTimer=null
  if(!pending||document.hidden)return
  if(fetching||loading||$('.popup:not([hidden])')){
    refreshTimer=setTimeout(refreshLive,300)
    return
  }
  pending=false
  const version=seq
  await load({},!!data)
  if(seq===version+1&&modal.open&&$('.comparison')){
    try{await pickVideos(true)}catch(error){notify(error.message)}
  }
}
function listen(){
  stream?.close()
  if(document.hidden)return
  if(data)scheduleRefresh()
  if(!window.EventSource)return
  stream=new EventSource('/api/events')
  stream.onmessage=({data:event})=>{
    if(event==='request'){
      refreshUsage()
      const counter=$('.usage b')
      if(counter&&data)counter.textContent=fmt(++data.requests24)
      return
    }
    if(event==='ready'||event.startsWith('channel:')||event.startsWith('video:'))scheduleRefresh()
  }
}
window.addEventListener('online',listen)
document.addEventListener('visibilitychange',listen)
window.addEventListener('pagehide',()=>stream?.close())
window.addEventListener('pageshow',e=>{if(e.persisted)listen()})
listen()
setInterval(()=>{
  if(!document.hidden&&(!stream||stream.readyState!==1))scheduleRefresh()
},5000)
setInterval(()=>{if(!document.hidden)scheduleRefresh()},60000)


const modeLabel=c=>c.mode==='all'?tr("all_videos"):c.mode==='selected'?tr("selected_only"):`${tr('latest')} ${c.recent||data.recent} ${tr('and_pinned')}`
function modeForm(){
  if(data.demo)return connect()
  const c=channel()
  dialog(tr("channel_tracking"),`<label class="field">${tr('included_videos')}<select class="select" name="mode">
    ${[['all',tr("all_public_videos")],['recent',tr("latest_n_and_pinned")],['selected',tr("selected_only")]].map(([k,t])=>`<option value="${k}" ${c.mode===k?'selected':''}>${t}</option>`).join('')}</select></label>
    ${field('recent',tr("number_of_recent_videos"),'number',`min="1" max="5000" value="${c.recent}"`)}
    <p>${tr('saving_starts_a_background_check_large_cha')}</p>`,tr("save_and_collect"),async v=>{
      await api('channels/'+c.id,'PATCH',{mode:v.mode,recent:+v.recent})
      await load();notify(tr("check_scheduled_the_list_will_refresh_auto"))
    })
}
function tracking(v){
  return !v.paused && (v.auto_until ? Date.parse(v.auto_until)>Date.now() : v.pinned||v.included)
}
function deadline(v){
  return tr('track_end')+' '+date(v.auto_until)+' · '+v.auto_until.slice(11,16)+' '+esc(data.zone)
}
function description(v){
  if(!tracking(v))return tr('inactive_video')+(v.auto_until?' · '+tr('tracking_ended'):'')
  return [tr('tracking_active'),interval(v.cadence||channel().hours),v.auto_until&&deadline(v)].filter(Boolean).join(' · ')
}
function trackingPanel(v){
  const active=tracking(v)
  return `<section class="card panel between tracking">
    <strong class="${active?'is-active':''}">${description(v)}</strong>
    ${btn('configure',active?tr('edit_tracking'):tr('track_video'),active?'Settings':'Activity',active?'compact':'btn_act',v.id)}
  </section>`
}
function configureVideo(id){
  const v=data.catalog.find(x=>x.id===id)
  const active=tracking(v)
  const current=!active?'on':v.auto_until?'keep':v.pinned?'on':'auto'
  const modes=[['on',tr('always_track')],['timed',tr('timed_track')],['auto',tr('follow_channel_rule')],['off',tr('stop_track')]]
  if(current==='keep')modes.unshift(['keep',deadline(v)])
  dialog(active?tr('edit_tracking'):tr('track_video'),`<p>${esc(v.title)}</p>
    <strong>${description(v)}</strong>
    <label class="field">${tr('tracking_mode')}<select class="select" name="state">
      ${modes.map(([k,t])=>`<option value="${k}" ${current===k?'selected':''}>${t}</option>`).join('')}
    </select></label>
    ${field('days',tr('track_days'),'number','min="1" max="3650" value="7"')}
    <label class="field">${tr('stats_frequency')}<select class="select" name="cadence">
      <option value="">${tr('use_channel_interval')} · ${interval(channel().hours)}</option>
      ${data.intervals.map(h=>`<option value="${h}" ${h===v.cadence?'selected':''}>${interval(h)}</option>`).join('')}
    </select></label><p data-help></p>`,tr('save'),async x=>{
      if(x.state==='keep' && +x.cadence===v.cadence)return
      await api('videos/'+id,'PATCH',{channel:data.channel,paused:x.state==='off',
        pinned:['on','timed','keep'].includes(x.state),cadence:+x.cadence||null,
        days:x.state==='timed'?+x.days:null,keep_until:x.state==='keep'})
      await load();notify(tr('tracking_updated'))
    })
  const {state,days,cadence}=modal.querySelector('form').elements
  const help={on:tr('always_help'),timed:tr('timed_help'),auto:tr('auto_help'),off:tr('stop_help')}
  function update(){
    const mode=state.value
    days.closest('label').hidden=days.disabled=mode!=='timed'
    cadence.closest('label').hidden=cadence.disabled=['auto','off'].includes(mode)
    cadence.options[0].disabled=mode!=='on'
    if(cadence.options[0].disabled&&!cadence.value)cadence.value=channel().hours
    const hint=modal.querySelector('[data-help]')
    hint.hidden=mode==='keep'
    hint.textContent=help[mode]||''
  }
  state.onchange=update
  update()
}
function extras(){
  const v=selected(), r=data.reach
  return variants()+`<section class="card panel"><div class="between"><h2>${tr('youtube_search_impressions')}</h2>
    ${btn('reach',tr("enter_impressions"),'Edit3','compact')}</div>
    <p>${r?`<strong>${(100*r.searches/r.total).toLocaleString(locale,{maximumFractionDigits:2})}%</strong> · ${fmt(r.searches)} ${tr('of')} ${fmt(r.total)} ${tr('impressions_in_period_manual_data')}`:tr("the_public_api_does_not_provide_impression")}</p></section>
    ${conversationPanel(v)}`
}
function conversationPanel(v){
  const groups=new Map()
  for(const m of data.messages||[]){
    if(!groups.has(m.root))groups.set(m.root,{replies:[]})
    const group=groups.get(m.root)
    if(m.parent)group.replies.push(m)
    else group.main=m
  }
  const message=m=>`<div class="message"><span class="initial" aria-hidden="true">${esc(Array.from((m.author||'?').replace(/^@/,''))[0]?.toUpperCase())}</span>
    <div><strong>${esc(m.author||tr("unknown_author"))}</strong> <small>${date(m.published)} · ${m.published.slice(11,16)}</small>
      <p>${esc(m.content)}</p></div></div>`
  const rows=Array.from(groups.values()).map(({main,replies})=>`<article class="conversation">
    ${main?message(main):`<small>${tr('original_comment_unavailable')}</small>`}
    ${replies.length?`<details data-thread="${esc(replies[0].root)}"><summary>${icon('ChevronDown')}${replies.length} ${replies.length===1?tr("reply"):tr("replies")}</summary>
      <div class="answers">${replies.map(message).join('')}</div></details>`:''}</article>`).join('')
  return `<section class="card panel conversation-panel"><div class="between"><h2>${tr('saved_comments')}</h2>
    ${Array.from(groups.values()).some(g=>g.replies.length)?`<button class="link" data-action="replies">${tr('expand_replies')}</button>`:''}</div>
    <p>${tr('up_to_100_recently_active_threads_replies')}</p>
    ${v.comment_error?`<p class="danger">${esc(v.comment_error)}</p>`:''}
    <div class="threads">${rows||`<p>${v.paused?tr("tracking_paused"):v.comment_due?tr("comment_collection_pending"):tr("no_comments_available")}</p>`}</div></section>`
}
function reachForm(){
  dialog(tr("thumbnail_impressions"),`<p>${date(data.start)} ${tr('to')} ${date(data.end)} · ${tr('use_impressions_from_the_same_period_exclu')}</p>`+
    field('total',tr("total_across_sources"),'number',`min="1" value="${data.reach?.total??''}"`)+field('searches',tr("impressions_in_youtube_search"),'number',`min="0" value="${data.reach?.searches??''}"`),tr("save_and_calculate"),async v=>{
      await api('videos/'+data.video+'/reach','POST',{start:data.start,end:data.end,total:+v.total,searches:+v.searches})
      await load()
    })
}
async function pickVideos(refresh=false){
  const {channel,start,end}=data
  const rows=await api('comparison-videos?'+new URLSearchParams({channel,start,end}))
  if(page!=='videos'||data.channel!==channel||data.start!==start||data.end!==end)return
  if(refresh&&(!modal.open||!$('.comparison')))return
  const linked=candidates.filter(v=>v.external&&chosen.has(v.id))
  const ids=new Set(linked.map(v=>v.id))
  candidates=[...linked,...rows.filter(v=>!ids.has(v.id))]
  const available=new Set(candidates.map(v=>v.id))
  for(const id of chosen)if(!available.has(id))chosen.delete(id)
  if(refresh&&chosen.size>=2)return compare()
  modal.innerHTML=`<div class="between"><h2>${tr('compare_videos')}</h2>${ibtn('close','X',tr('close'))}</div>
    <p>${tr('compare_hint')}</p>
    <form id="compareLink" class="inline">
      <input class="input" name="target" required placeholder="${tr('video_link')}" aria-label="${tr('video_link')}">
      <button class="btn" type="submit">${icon('Plus')}${tr('add_video')}</button>
    </form>
    <p id="linkError" role="alert" hidden></p>
    <input class="input" id="compareSearch" type="search" placeholder="${tr('compare_search')}" aria-label="${tr('compare_search')}">
    <div id="candidates"></div>
    <div class="between">${btn('selection',tr('clear_choices'),'X','compact')}${btn('compare',tr('compare'),'ChartNoAxesCombined','btn_act')}</div>`
  $('#compareLink').onsubmit=async e=>{
    e.preventDefault()
    const form=e.currentTarget, button=form.querySelector('button'), error=$('#linkError')
    button.disabled=true
    error.hidden=true
    try{
      const row=await api('comparison-videos','POST',{target:form.elements.target.value.trim()})
      if(!form.isConnected||!modal.open)return
      candidates=[row,...candidates.filter(v=>v.id!==row.id)]
      chosen.add(row.id)
      form.reset()
      $('#compareSearch').value=''
      filterCandidates()
      $('#candidates').scrollTop=0
      updateComparison()
      form.elements.target.focus()
    }catch(err){error.textContent=err.message;error.hidden=false}
    finally{button.disabled=false}
  }
  filterCandidates()
  updateComparison()
  modal.showModal()
}
function filterCandidates(){
  const term=$('#compareSearch').value.trim().toLowerCase()
  $('#candidates').innerHTML=candidates.filter(v=>(v.title+' '+v.creator).toLowerCase().includes(term))
    .map(v=>`<label><input type="checkbox" data-compare="${esc(v.id)}" ${chosen.has(v.id)?'checked':''}>
      ${v.image?`<img loading="lazy" src="${esc(v.image)}" alt="">`:''}
      <span>${esc(v.title)}<small>${esc(v.creator)}</small></span></label>`).join('')||tr('no_matches_compare')
}
function updateComparison(){
  const button=$('[data-action="compare"]')
  if(!button)return
  $('[data-action="selection"]').disabled=!chosen.size
  button.disabled=chosen.size<2
  button.innerHTML=icon('ChartNoAxesCombined')+`${tr('compare')} (${chosen.size})`
}
const durationLabels={0:tr("disabled"),1:tr("24_hours"),7:tr("7_days"),15:tr("15_days"),30:tr("1_month_30_days")}
function launchPanel(){
  if(data.demo)return ''
  const c=channel()
  return `<section class="card panel"><div class="between"><div><h2>${tr('new_releases')} · ${durationLabels[c.launch_days]}</h2>
    <p>${c.launch_days?tr("hourly_checks_from_each_video_s_publicatio"):tr("new_videos_follow_only_the_channel_rule")}</p></div>
    ${btn('launch',tr("edit_duration"),'CalendarClock','compact',c.id)}</div></section>`
}
function launchForm(id){
  const c=data.channels.find(c=>c.id===id)
  dialog(tr("track_new_releases"),`<p>${esc(c.title)} · ${tr('check_for_new_videos_every_hour')}</p>
    <label class="field">${tr('duration_from_publication')}<select class="select" name="days">
    ${Object.entries(durationLabels).map(([n,t])=>`<option value="${n}" ${+n===c.launch_days?'selected':''}>${t}</option>`).join('')}</select></label>
    <p>${tr('applies_to_active_and_future_releases_trac')}</p>
    <p>${tr('disabling_ends_active_windows_channel_rule')}</p>`,
    tr("save_duration"),async x=>{
      await api('channels/'+id,'PATCH',{launch_days:+x.days})
      await load();notify(tr("release_rule_updated"))
    })
}
function variants(){
  const versions=data.variants||[], total=versions.reduce((sum,a)=>sum+a.hits,0)
  return `<section class="card panel"><div class="between"><h2>${tr('thumbnail_history')}</h2>
    <small>${fmt(total)} ${tr('observations_in_period')}</small></div>
    <p>${tr('frequency_in_channelfy_checks_youtube_measu')}</p>
    <div class="variants">${versions.map((a,i)=>`<div>
      <img loading="lazy" alt="${tr('thumbnail')} ${i+1}" src="/api/thumbnail/${a.id}">
      <div class="between"><strong>${tr('version')} ${i+1}</strong><b>${(100*a.hits/total).toLocaleString(locale,{maximumFractionDigits:1})}%</b></div>
      <progress aria-label="${tr('frequency')}" value="${a.hits}" max="${total}"></progress>
      <p>${fmt(a.hits)} ${tr('of')} ${fmt(total)} ${tr('checks')}</p>
      <small>${tr('first')} · ${stamp(a.first)}<br>${tr('last')} · ${stamp(a.last)}</small>
    </div>`).join('')||`<small>${tr('no_images_in_this_period_comparison_begins')}</small>`}</div></section>`
}
async function backup(b){
  b.disabled=true
  try{
    notify(tr("creating_and_verifying_backup"))
    const res=await fetch('/api/backup',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})
    if(!res.ok)throw Error(tr("backup_failed"))
    const a=document.createElement('a')
    a.href=URL.createObjectURL(await res.blob())
    a.download=res.headers.get('Content-Disposition')?.match(/channelfy-[0-9-]+\.dump/)?.[0]||'channelfy.dump'
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    notify(tr("backup_created_and_verified"))
  }finally{b.disabled=false}
}
function compare(){
  const rows=candidates.filter(v=>chosen.has(v.id))
  if(rows.length<2)return notify(tr("compare_hint"))
  const params=new URLSearchParams({channel:data.channel,start:data.start,end:data.end})
  for(const v of rows){
    params.append('id',v.id)
    if(v.external)params.append('external',v.id)
  }
  modal.innerHTML=`<div class="comparison"><div class="between"><h2>${tr('compare_videos')}</h2>${ibtn('close','X',tr("close"))}</div>
    <p>${rows.some(v=>v.external)?tr('compare_live'):`${tr('last_snapshot_from')} ${date(data.start)} ${tr('to')} ${date(data.end)}`}</p>
    <div class="matrix"><table style="min-width:${144+rows.length*210}px"><thead><tr><th>${tr('video')}</th>${rows.map(v=>`<th>${v.image?`<img src="${v.thumbnail_id?`/api/thumbnail/${v.thumbnail_id}`:esc(v.image)}" alt="">`:''}${esc(v.title)}<small>${esc(v.creator)}</small></th>`).join('')}</tr></thead>
    <tbody><tr><td>${tr('published')}</td>${rows.map(v=>`<td>${date(v.published)}</td>`).join('')}</tr>
    <tr><td>${tr('snapshot')}</td>${rows.map(v=>`<td>${stamp(v.at)}</td>`).join('')}</tr>
    ${['views','likes','comments'].map(k=>`<tr><td>${tr(k)}</td>${rows.map(v=>`<td><strong>${fmt(v[k])}</strong>
      <progress aria-label="${tr(k)}" value="${v[k]||0}" max="${Math.max(1,...rows.map(x=>x[k]||0))}"></progress></td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <div class="comparison-footer between">${btn('pickVideos',tr('edit_selection'),'ListVideo','compact')}
      <div class="export-links inline"><strong>${tr('export_comparison')}</strong>${Object.entries(formats).map(([fmt,[label,i]])=>`<a class="btn compact" download href="/api/compare/${fmt}?${params}">${icon(i)}${label}</a>`).join('')}</div></div></div>`
  modal.showModal()
}
