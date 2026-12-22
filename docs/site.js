const english = document.documentElement.lang === 'en'
const languageKey = 'channelfy.site.language'
try {
  if (location.pathname.endsWith('/') && localStorage.getItem(languageKey) === 'en') {
    location.replace('en.html' + location.search + location.hash)
  }
} catch {}

for (const link of document.querySelectorAll('.languages a')) {
  link.addEventListener('click', () => {
    link.hash = location.hash
    try { localStorage.setItem(languageKey, link.lang) } catch {}
  })
}

const theme = document.querySelector('#theme')
const preview = document.querySelector('.preview')
const caption = document.querySelector('figcaption a')
const dialog = document.querySelector('dialog')

function setTheme(dark) {
  document.documentElement.classList.toggle('dark', dark)
  theme.setAttribute('aria-label', dark
    ? (english ? 'Switch to light mode' : 'Ativar tema claro')
    : (english ? 'Switch to dark mode' : 'Ativar tema escuro'))
  theme.querySelector('use').setAttribute('href', 'assets/icons.svg#' + (dark ? 'Sun' : 'Moon'))
  const image = `assets/${english ? 'en-' : ''}${dark ? 'dark' : 'light'}.png`
  preview.href = caption.href = preview.querySelector('img').src = image
}

try { setTheme(localStorage.getItem('channelfy.site.theme') === 'dark') } catch {}
theme.addEventListener('click', () => {
  const dark = !document.documentElement.classList.contains('dark')
  setTheme(dark)
  try { localStorage.setItem('channelfy.site.theme', dark ? 'dark' : 'light') } catch {}
})

const menu = document.querySelector('#menu')
const nav = document.querySelector('#nav')
function showMenu(open) {
  menu.setAttribute('aria-expanded', String(open))
  menu.querySelector('use').setAttribute('href', 'assets/icons.svg#' + (open ? 'X' : 'Menu'))
  nav.classList.toggle('open', open)
}
document.addEventListener('click', event => showMenu(menu.contains(event.target) && !nav.classList.contains('open')))
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    showMenu(false)
    menu.focus()
  }
})

for (const link of [preview, caption]) {
  link.addEventListener('click', event => {
    if (!dialog.showModal || event.ctrlKey || event.metaKey) return
    event.preventDefault()
    dialog.querySelector('img').src = link.href
    dialog.showModal()
    dialog.scrollTo(0, 0)
  })
}
dialog.addEventListener('click', event => {
  if (event.target === dialog) dialog.close()
})

for (const pre of document.querySelectorAll('pre')) {
  const group = document.createElement('div')
  group.className = 'command'
  const button = document.createElement('button')
  button.title = english ? 'Copy command' : 'Copiar comando'
  button.setAttribute('aria-label', button.title)
  button.innerHTML = '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v10a1 1 0 0 0 1 1h1"/></svg>'
  const status = document.createElement('span')
  status.setAttribute('role', 'status')
  status.hidden = true
  pre.replaceWith(group)
  group.append(pre, button, status)
  let timer
  button.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(pre.textContent)
      status.textContent = english ? 'Copied!' : 'Copiado!'
    } catch {
      window.getSelection().selectAllChildren(pre)
      status.textContent = english ? 'Use Ctrl+C or ⌘C' : 'Use Ctrl+C ou ⌘C'
    }
    status.hidden = false
    clearTimeout(timer)
    timer = setTimeout(() => { status.hidden = true }, 2000)
  })
}
