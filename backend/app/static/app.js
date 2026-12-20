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

// Quest page: failed saves and Close Day. A save that failed for a passing
// reason (no connection, server busy or restarting) is tried again after a
// growing pause, and at once when the connection comes back; the notice goes
// away when every failed field has been saved. A refusal that trying again
// can't fix (the day was closed, e.g. on another device) gets its own message
// and no retry. Close Day is never retried by itself.
;(function () {
  var MESSAGES = {
    retrying: "Couldn't save your last change. Trying again…",
    closed: 'This day has already been closed, maybe on another device. Reload the page to continue.',
    refused: "Couldn't save your last change. Reload the page and try again.",
    close: "Couldn't close the day. Check your connection and try again.",
  }
  var PAUSES = [2, 5, 10, 20, 30] // seconds; then every 30 s
  var failing = new Map() // field -> { attempts, timer }
  var final = false // a message only a reload can fix is showing

  function show(text) {
    var el = document.getElementById('autosave-error')
    if (!el) return
    if (text) el.textContent = text
    el.hidden = !text
  }
  function hasClass(el, name) {
    return !!(el && el.classList && el.classList.contains(name))
  }
  function rowFields(el) {
    var row = el.closest('.task-row')
    return row ? Array.prototype.slice.call(row.querySelectorAll('.autosave')) : [el]
  }
  function stopAll() {
    failing.forEach(function (state) { clearTimeout(state.timer) })
    failing.clear()
  }
  function retry(el) {
    var state = failing.get(el)
    if (state) clearTimeout(state.timer)
    if (!document.body.contains(el)) return failing.delete(el) // the page changed meanwhile
    htmx.trigger(el, 'change') // saves the field (with its row) again, in the normal queue
  }
  function failed(el, status) {
    var passing = !status || status === 408 || status === 429 || status >= 500
    if (hasClass(el, 'reports-errors')) return show(status === 409 ? MESSAGES.closed : MESSAGES.close)
    if (!passing) {
      final = true
      stopAll()
      return show(status === 409 ? MESSAGES.closed : MESSAGES.refused)
    }
    if (final) return
    var state = failing.get(el) || { attempts: 0, timer: null }
    clearTimeout(state.timer)
    var pause = PAUSES[Math.min(state.attempts, PAUSES.length - 1)]
    state.attempts += 1
    state.timer = setTimeout(function () { retry(el) }, pause * 1000)
    failing.set(el, state)
    show(MESSAGES.retrying)
  }

  document.addEventListener('htmx:sendError', function (e) {
    var el = e.detail.elt
    if (hasClass(el, 'autosave') || hasClass(el, 'reports-errors')) failed(el, 0)
  })
  document.addEventListener('htmx:responseError', function (e) {
    var el = e.detail.elt
    if (hasClass(el, 'autosave') || hasClass(el, 'reports-errors')) failed(el, e.detail.xhr.status)
  })
  document.addEventListener('htmx:afterRequest', function (e) {
    var el = e.detail.elt
    if (!e.detail.successful || !hasClass(el, 'autosave')) return
    rowFields(el).forEach(function (field) { // a save sends the whole row
      var state = failing.get(field)
      if (state) clearTimeout(state.timer)
      failing.delete(field)
    })
    if (failing.size === 0 && !final) show(null)
  })
  window.addEventListener('online', function () {
    Array.from(failing.keys()).forEach(retry)
  })
  document.addEventListener('htmx:afterSwap', function (e) {
    if (e.detail.target && e.detail.target.id === 'quest-content') { // Close Day showed a new page
      stopAll()
      final = false
    }
  })
})()

// Quest page: don't lose the last change when the page goes away. Text saves
// about a second after typing stops (hx-trigger in the templates), and a save
// that's still queued or running is cancelled by the browser when you follow
// a link, reload, or the phone closes the app. So when the page is hidden or
// left, every field the server hasn't confirmed yet is sent once more with
// fetch(keepalive), which the browser finishes even after the page is gone.
// Saves are idempotent (they store the whole row), so a duplicate is harmless.
;(function () {
  var confirmed = new WeakMap() // field -> value the server last accepted
  var pending = new WeakMap() // xhr -> [[field, value sent], ...]

  function current(el) {
    return el.type === 'checkbox' ? el.checked : el.value
  }
  function saved(el) {
    if (confirmed.has(el)) return confirmed.get(el)
    return el.type === 'checkbox' ? el.defaultChecked : el.defaultValue // as the server rendered it
  }
  function fieldsOf(el) {
    var row = el.closest('.task-row')
    return row ? Array.prototype.slice.call(row.querySelectorAll('.autosave')) : [el]
  }

  document.addEventListener('htmx:beforeRequest', function (e) {
    var el = e.detail.elt
    if (!el.classList || !el.classList.contains('autosave')) return
    pending.set(e.detail.xhr, fieldsOf(el).map(function (f) { return [f, current(f)] }))
  })
  document.addEventListener('htmx:afterRequest', function (e) {
    var sent = pending.get(e.detail.xhr)
    if (!sent || !e.detail.successful) return
    sent.forEach(function (pair) { confirmed.set(pair[0], pair[1]) })
  })

  function send(url, fields) {
    try {
      fetch(url, { method: 'PATCH', body: new URLSearchParams(fields), keepalive: true, credentials: 'same-origin' })
        .catch(function () {})
    } catch (err) {}
  }
  function flush() {
    var rows = []
    document.querySelectorAll('.autosave').forEach(function (el) {
      if (current(el) === saved(el)) return
      var row = el.closest('.task-row')
      if (!row) {
        send(el.getAttribute('hx-patch'), { mission_text: el.value })
        confirmed.set(el, el.value)
      } else if (rows.indexOf(row) < 0) {
        rows.push(row)
      }
    })
    rows.forEach(function (row) {
      var text = row.querySelector('input[type="text"]')
      var box = row.querySelector('input[type="checkbox"]')
      var fields = { text: text.value }
      if (box.checked) fields.completed = 'on' // as the form would send it
      send(text.getAttribute('hx-patch'), fields)
      confirmed.set(text, text.value)
      confirmed.set(box, box.checked)
    })
  }
  window.addEventListener('pagehide', flush)
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') flush()
  })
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
