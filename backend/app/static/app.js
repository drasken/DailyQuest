// All page JavaScript lives here: the Content-Security-Policy forbids inline
// scripts and on*= attributes. Loaded synchronously in <head>, so the first
// block runs before the page paints.

(function () {
  // Theme: apply the stored choice before paint to avoid a flash.
  try {
    var stored = localStorage.getItem('dq_theme')
    if (stored) document.documentElement.setAttribute('data-theme', stored)
  } catch (e) {}

  // Timezone: the server decides "today" (a page can't be closed before its date) in the
  // user's own timezone. IANA names are cookie-safe as-is.
  try {
    var tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    if (tz) document.cookie = 'dq_tz=' + tz + '; path=/; max-age=31536000; samesite=lax'
  } catch (e) {}
})()

// Settings: theme radio buttons.
document.addEventListener('DOMContentLoaded', function () {
  var radios = document.querySelectorAll('input[name="theme"]')
  if (!radios.length) return
  var current = localStorage.getItem('dq_theme') || 'system'
  radios.forEach(function (radio) {
    radio.checked = radio.value === current
    radio.addEventListener('change', function () {
      if (radio.value === 'system') {
        localStorage.removeItem('dq_theme')
        document.documentElement.removeAttribute('data-theme')
      } else {
        localStorage.setItem('dq_theme', radio.value)
        document.documentElement.setAttribute('data-theme', radio.value)
      }
    })
  })
})

// Quest page: surface failed autosaves / Close Day instead of failing silently.
;(function () {
  function reportsErrors(el) {
    return !!(el && el.classList && (el.classList.contains('autosave') || el.classList.contains('reports-errors')))
  }
  function showError(e) {
    if (!reportsErrors(e.target)) return
    var el = document.getElementById('autosave-error')
    if (el) el.hidden = false
  }
  document.addEventListener('htmx:responseError', showError)
  document.addEventListener('htmx:sendError', showError)
})()

// Quest page: the tally under the tasks (slots 8-10 earn Gold). The server
// renders it; this keeps it current as tasks are ticked. Wording matches
// templates/partials/tally_text.html.
;(function () {
  function tallyText(done) {
    if (done === 10) return 'All 10 done: 3 Gold Coins when you close the day!'
    if (done === 9) return '9 of 10: 2 Gold Coins so far, one more for 3.'
    if (done === 8) return '8 of 10: 1 Gold Coin so far, one more for 2.'
    return done + ' of 10: ' + (8 - done) + ' more to earn Gold. Fewer than 8 costs a heart.'
  }
  function updateTally() {
    var tally = document.querySelector('[data-tally]')
    if (!tally) return
    var done = document.querySelectorAll('.task-row input[type="checkbox"]:checked').length
    tally.querySelectorAll('.tally-slot').forEach(function (slot, i) {
      slot.classList.toggle('is-done', i < done)
    })
    var text = tally.querySelector('[data-tally-text]')
    var next = tallyText(done)
    if (text && text.textContent !== next) text.textContent = next
  }
  document.addEventListener('change', function (e) {
    if (e.target.matches && e.target.matches('.task-row input[type="checkbox"]')) updateTally()
  })
  document.addEventListener('htmx:afterSettle', updateTally)
})()
