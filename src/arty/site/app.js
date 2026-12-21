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

export async function api(path, method = "GET", data = {}) {
    const response = await fetch("/api/v1/" + path, {
        method, cache: "no-store", redirect: "error",
        headers: {"Content-Type": "application/json"},
        body: method === "GET" ? undefined : JSON.stringify(data)
    })
    if (response.status === 204) return
    if (response.status === 401 && path !== "session") {
        signIn()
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
    main.replaceChildren(el("section", "login", el("strong", "logo", "arty"),
        el("h1", "", "Sign in"), form("Sign in", async password => {
            await api("session", "POST", {password})
            location.reload()
        }, true)))
}

function library() {
    const input = el("input")
    input.type = "search"
    input.name = "q"
    input.placeholder = "Search titles and text"
    input.ariaLabel = "Search documents"
    input.value = params.get("q") || ""
    const search = el("form", "search", input, el("button", "", "Search"))
    const rows = el("div")
    const error = alertBox()
    const more = button("Load more", load)
    main.append(el("h1", "", "Documents"), search, rows, error, more)
    let before
    async function load() {
        await run(more, error, async () => {
            const query = new URLSearchParams({q: params.get("q") || ""})
            if (before) query.set("before", before)
            more.textContent = "Loading…"
            const {docs, next} = await api("docs?" + query)
            more.textContent = "Load more"
            for (const d of docs) {
                const row = link("", "/d/" + encodeURIComponent(d.id), "row")
                const counts = el("span", "counts", d.open + " open")
                if (d.waiting_for_you) counts.prepend(el("b", "waiting",
                    d.waiting_for_you + " waiting"))
                row.append(el("div", "", el("h2", "", d.title),
                    el("div", "meta", author(d.by), date(d.updated_at))), counts)
                rows.append(row)
            }
            before = next
            more.hidden = !next
            if (!rows.childElementCount) rows.append(el("p", "empty",
                input.value ? "No matches. Try fewer words." : "No documents yet."))
        })
        if (error.textContent) more.textContent = "Retry"
    }
    load()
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
    main.replaceChildren(el("nav", "", home ? link("arty", "/", "logo") :
        link("‹  Documents", "/"), link("Settings", "/settings")))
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
    if (!main.querySelector(".login")) main.replaceChildren(link("‹ Documents", "/"),
        el("p", "error", e.message), button("Retry", () => location.reload()))
})
