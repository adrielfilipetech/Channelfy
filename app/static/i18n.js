const catalog = await fetch('/static/interface.json').then(response => response.json())
const locales = {pt:'pt-BR', en:'en-US', es:'es-ES', fr:'fr-FR'}
const storageKey = 'channelfy.language'
let language = 'pt'
try {
  const saved = localStorage.getItem(storageKey) ?? localStorage.getItem('youtrack.language')
  if (Object.hasOwn(locales, saved)) language = saved
} catch { /* Private browsing may disable local storage. */ }

export const locale = locales[language]
export const tr = key => catalog[key]?.[language] ?? catalog[key]?.pt ?? key
const messages = new Map(Object.values(catalog).map(entry => [entry.pt, entry[language]]))
export function translate(text) {
  if (!text) return text
  const prefix = catalog.channel_saved_video_check_failed.pt
  if (text.startsWith(prefix+' ')) {
    return tr('channel_saved_video_check_failed')+' '+translate(text.slice(prefix.length+1))
  }
  return messages.get(text) ?? text
}

const dateFormat = options => {
  const formatter = new Intl.DateTimeFormat(locale, {...options, timeZone:'UTC'})
  return s => s ? formatter.format(new Date(s.slice(0,10)+'T12:00:00Z')) : '—'
}
export const shortDate = dateFormat({day:'2-digit',month:'short'})
export const longDate = dateFormat({day:'2-digit',month:'short',year:'numeric'})
const elapsed = new Intl.RelativeTimeFormat(locale, {style:'short'})
export const relative = (n,unit) => elapsed.format(-n,unit)

document.documentElement.lang = locale
document.querySelector('#nav').setAttribute('aria-label',tr('main_navigation'))
document.querySelector('.loading').textContent = tr('loading_dashboard')
export function languagePicker(){
  const choices = Object.keys(locales).map(code =>
    `<option value="${code}" lang="${code}" ${language===code?'selected':''}>${catalog.language_name[code]}</option>`)
  return `<section class="card panel"><div class="between">
    <label for="language"><strong>${tr('interface_language')}</strong></label>
    <select class="select" id="language">${choices.join('')}</select>
  </div></section>`
}
document.addEventListener('change', event => {
  if (event.target.id !== 'language') return
  localStorage.setItem(storageKey,event.target.value)
  location.reload()
})
