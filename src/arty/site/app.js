import {themePicker} from "./tools.js"
import {reader} from "./reader.js"

export const main = document.querySelector("main")
export const params = new URLSearchParams(location.search)

export function el(tag, cls = "", ...children) {
    const node = document.createElement(tag)
    node.className = cls
    node.append(...children)
    return node
}

export function link(text, href, cls) {
    const a = el("a", cls, text)
    a.href = href
    return a
}

export function button(text, click, cls) {
    const b = el("button", cls, text)
    b.type = "button"
    b.onclick = click
    return b
}

export function author(by) {
    return el("span", "author", by.name, el("small", "", by.kind))
}

export function date(at, compact = false) {
    const d = new Date(at)
    const time = el("time", "", d.toLocaleDateString(undefined, {
        month: "short", day: "numeric", year: compact && d.getFullYear() === new Date().getFullYear() ? undefined : "numeric"
    }))
    time.dateTime = at
    time.title = d.toLocaleString()
    return time
}

let ended = false

export async function api(path, method = "GET", data = {}) {
    if (ended) throw Error("Sign-in ended.")
    const response = await fetch("/api/v1/" + path, {
        method, signal: AbortSignal.timeout(20000), cache: "no-store", redirect: "error",
        headers: {"Content-Type": "application/json"},
        body: method === "GET" ? undefined : JSON.stringify(data)
    })
    if (response.status === 204) return
    if (response.status === 401 && path !== "session") {
        if (main.querySelector("nav, header")) {
            if (ended) throw Error("Sign-in ended.")
            ended = true
            const notice = alertBox()
            notice.classList.add("offline")
            notice.append("Sign-in ended. Updates stopped. ", button("Sign in again", () => location.reload()))
            main.append(notice)
        } else signIn()
        throw Error("Please sign in.")
    }
    const result = await response.json().catch(() => null)
    if (!response.ok || !result) {
        throw Error(result?.error?.message || "The server couldn’t complete this request. Please try again.")
    }
    return result
}

export function alertBox() {
    const box = el("div", "error")
    box.role = "alert"
    return box
}

export async function run(control, error, action) {
    if (control.disabled) return
    control.disabled = true
    error.replaceChildren()
    try {
        await action()
    } catch (e) {
        error.textContent = e.message
    } finally {
        control.disabled = false
    }
}

function form(label, submit, password = false) {
    const input = el("input")
    input.required = true
    input.name = password ? "password" : "agent"
    input.type = password ? "password" : "text"
    input.autocomplete = password ? "current-password" : "off"
    const send = el("button", "primary", label)
    const error = alertBox()
    const f = el("form", "", el("label", "", password ? "Password" : "Agent name", input),
        send, error)
    f.method = "post"
    f.onsubmit = event => {
        event.preventDefault()
        run(send, error, () => submit(input.value))
    }
    return f
}

function signIn() {
    document.title = "Sign in · arty"
    main.replaceChildren(el("section", "login", themePicker(), el("strong", "logo", "arty"),
        el("h1", "", "Sign in"), form("Sign in", async password => {
            await api("session", "POST", {password})
            location.reload()
        }, true)))
}

// Keep controls in place when their neighbours change.
export function reconcile(parent, children) {
    const keep = new Set(children)
    for (const node of [...parent.children]) {
        if (!keep.has(node)) node.remove()
    }
    const focused = document.activeElement
    children.forEach((node, i) => {
        if (parent.children[i] !== node) parent.insertBefore(node, parent.children[i] || null)
    })
    if (keep.has(focused) && focused !== document.activeElement) focused.focus({preventScroll:true})
}

// Read the cursor before loading the page so a write during load is never missed.
let cursor
export function watch(error, refresh, id) {
    let timer, running, again, delay = 2000
    async function check() {
        clearTimeout(timer)
        if (document.hidden || ended) return
        if (running) {
            again = true
            return
        }
        running = true
        try {
            const feed = await api("events?after=" + encodeURIComponent(cursor || "now"))
            if (!cursor || feed.more || feed.events.some(e => !id || e.doc.id === id)) {
                if (await refresh() === false) return
            }
            cursor = feed.next
            again ||= feed.more
            error.replaceChildren()
            delay = 2000
        } catch (e) {
            // A restore invalidates the cursor. Resync the snapshot on recovery.
            cursor = null
            if (!ended) error.textContent = "Updates delayed. Retrying. " + e.message
            delay = Math.min(30000, delay * 2)
        } finally {
            running = false
            if (!ended && !document.hidden) timer = setTimeout(check, again ? 0 : delay)
            again = false
        }
    }
    document.addEventListener("visibilitychange", check)
    window.addEventListener("focus", check)
    window.addEventListener("online", check)
    if (!document.hidden) timer = setTimeout(check, cursor ? delay : 0)
}

function library() {
    const input = el("input")
    input.type = "search"
    input.name = "q"
    input.placeholder = innerWidth < 500 ? "Search" : "Search titles and text"
    input.ariaLabel = "Search documents"
    input.value = params.get("q") || ""
    const search = el("form", "search", input, el("button", "", "Search"))
    const rows = el("div")
    const empty = el("p", "empty", input.value ? "No matches. Try fewer words." : "No documents yet.")
    empty.hidden = true
    const error = alertBox()
    const update = el("div", "error")
    update.role = "status"
    update.classList.add("offline")
    const more = button("Load more", load)
    main.querySelector("nav .logo").after(search)
    const summary = el("span", "summary")
    const foot = el("p", "foot")
    const awaiting = el("h2", "group", "Awaiting you")
    const rest = el("h2", "group", "Nothing for you to do")
    main.append(el("div", "heading", el("h1", "", "Documents"), summary),
        rows, empty, error, more, foot, update)
    let pages = 0, loading = false
    async function refresh(count = pages) {
        if (loading || !count) return false
        loading = true
        try {
            const query = new URLSearchParams({q: params.get("q") || ""})
            const docs = []
            let before
            for (let i = 0; i < count; i++) {
                if (before) query.set("before", before)
                const result = await api("docs?" + query)
                docs.push(...result.docs)
                before = result.next
                if (!before) break
            }
            const existing = new Map([...rows.children].map(row => [row.id, row]))
            const first = [], others = []
            let total = 0
            for (const d of docs) {
                const key = "doc-" + d.id
                const row = existing.get(key) || link("", "/d/" + encodeURIComponent(d.id), "row")
                row.id = key
                const {open, waiting_for_you:waiting, ...info} = d
                if (row.info !== JSON.stringify(info)) {
                    row.info = JSON.stringify(info)
                    row.replaceChildren(el("div", "", el("h2", "", d.title),
                        el("div", "meta", d.by.name, " · v" + d.version + " ·",
                            date(d.updated_at, true))), el("span", "counts"))
                }
                const counts = row.lastChild
                if (counts.open !== open || counts.waiting !== waiting) {
                    counts.open = open
                    counts.waiting = waiting
                    counts.replaceChildren(open ? open + " open" : "No open notes")
                    if (waiting) counts.prepend(el("b", "waiting", waiting + " waiting"))
                }
                total += waiting
                if (waiting) first.push(row)
                else others.push(row)
            }
            reconcile(rows, [...(first.length ? [awaiting, ...first] : []),
                ...(others.length ? [rest, ...others] : [])])
            summary.textContent = total + (total === 1 ? " note awaits you" : " notes await you")
            foot.textContent = docs.length ? docs.length +
                (docs.length === 1 ? " document" : " documents") +
                (before ? " loaded." : ", all shown.") + " The list updates while the page is open." : ""
            pages = count
            empty.hidden = !!docs.length
            more.hidden = !before
        } finally {
            loading = false
        }
    }
    async function load() {
        if (loading) return
        await run(more, error, async () => {
            more.textContent = "Loading…"
            await refresh(pages + 1)
        })
        more.textContent = error.textContent ? "Retry" : "Load more"
    }
    load()
    watch(update, refresh)
}

async function settings(me) {
    const {tokens} = await api("tokens")
    const error = alertBox()
    document.title = "Settings · arty"
    const logout = button("Sign out", () => run(logout, error, async () => {
        await api("session", "DELETE")
        sessionStorage.clear()
        location.replace("/")
    }))
    const list = el("div")
    function show(t) {
        const revoke = button("Revoke", () => {
            if (confirm("Revoke this token for " + t.agent + "?")) {
                run(revoke, error, async () => {
                    await api("tokens/" + encodeURIComponent(t.id), "DELETE")
                    row.remove()
                })
            }
        }, "danger")
        const row = el("div", "row", el("div", "", author({name:t.agent, kind:"agent"}),
            el("div", "meta dates", el("span", "", "Made ", date(t.created_at)),
                el("span", "", "Last used ", t.last_used_at ? date(t.last_used_at) : "never"))), revoke)
        list.prepend(row)
    }
    tokens.filter(t => !t.revoked_at).forEach(show)
    const create = form("Create token", async agent => {
        const t = await api("tokens", "POST", {agent})
        show(t)
        create.reset()
        const copy = button("Copy", () => run(copy, warning, async () => {
            await navigator.clipboard.writeText(t.token)
            copy.textContent = "Copied"
        }), "primary")
        const warning = alertBox()
        const dialog = el("dialog", "", el("h2", "", "Token for " + t.agent),
            el("p", "", "Save it now. You won’t see it again."), el("pre", "", t.token),
            warning, copy, button("Done", () => dialog.close()))
        dialog.onclose = () => dialog.remove()
        main.append(dialog)
        dialog.showModal()
    })
    main.append(el("h1", "", "Settings"), el("div", "row", author(me), logout),
        el("h2", "", "Agent tokens"), el("p", "", "Agents can read, publish and comment on every document."),
        create, error, list)
}

async function start() {
    const me = await api("me")
    if (me.kind !== "person") throw Error("Owner sign-in required.")
    const home = location.pathname === "/"
    if (home || location.pathname.startsWith("/d/")) {
        try {
            cursor = (await api("events?after=now")).next
        } catch {
            if (main.querySelector(".login")) return
        }
    }
    main.replaceChildren(el("nav", "", home ? link("arty", "/", "logo") :
        link("‹  Documents", "/"), link("Settings", "/settings"), themePicker()))
    if (home) library()
    else if (location.pathname === "/settings") await settings(me)
    else if (/^\/d\/[a-z0-9][a-z0-9-]{0,79}$/.test(location.pathname))
        await reader(location.pathname.slice(3))
    else throw Error("Page not found.")
}

window.addEventListener("pageshow", e => {
    if (e.persisted) location.reload()
})
start().catch(e => {
    if (!main.querySelector(".login")) main.replaceChildren(themePicker(), link("‹ Documents", "/"),
        el("p", "error", e.message), button("Retry", () => location.reload()))
})
