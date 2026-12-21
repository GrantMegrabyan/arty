import {icon, tools} from "./tools.js"
import {main, params, el, link, button, author, date, api, alertBox, run, watch, reconcile} from "./app.js"

// Only the renderer's HTML fields pass through here. Parse in an inert template,
// then copy the Markdown vocabulary without styles, handlers, IDs or form controls.
function markdown(html, blocks = false) {
    const template = document.createElement("template")
    template.innerHTML = html
    const allowed = new Set(("p h1 h2 h3 h4 h5 h6 ul ol li blockquote pre code " +
        "table thead tbody tr th td hr br a img strong em s del span div").split(" "))
    function copy(parent, source) {
        for (const child of source.childNodes) {
            if (child.nodeType === Node.TEXT_NODE) {
                parent.append(child.data)
                continue
            }
            const tag = child.localName
            if (!allowed.has(tag)) continue
            const node = el(tag)
            if (tag === "a" && child.hasAttribute("href")) {
                try {
                    const url = new URL(child.getAttribute("href"), location.href)
                    if (["http:", "https:", "mailto:"].includes(url.protocol)) {
                        node.href = url.href
                        node.rel = "noopener noreferrer"
                    }
                } catch { /* Invalid links keep their text. */ }
            }
            if (tag === "img") {
                node.alt = child.getAttribute("alt") || ""
                const src = child.getAttribute("src") || ""
                if (/^data:image\/(png|jpeg|gif|webp|avif);base64,/i.test(src)) node.src = src
            }
            if (tag === "ol") node.start = child.start
            if (["span", "th", "td"].includes(tag)) {
                node.className = [...child.classList].filter(c =>
                    /^(align-(left|center|right)|[a-z][a-z0-9]?)$/.test(c)).join(" ")
            }
            if (blocks && /^\d+$/.test(child.dataset?.line)) {
                node.dataset.line = child.dataset.line
                node.tabIndex = 0
            }
            copy(node, child)
            parent.append(tag === "table" ? el("div", "scroll", node) : node)
        }
    }
    const content = el("div", "markdown")
    copy(content, template.content)
    for (const box of content.querySelectorAll(".scroll, pre")) box.tabIndex = 0
    return content
}

export async function reader(id) {
    const path = "docs/" + id
    const query = new URLSearchParams({html: "1"})
    if (params.has("version")) query.set("version", params.get("version"))
    const url = path + "?" + query
    const [doc, revisions] = await Promise.all([api(url), api(path + "/versions")])
    const old = doc.version !== doc.latest
    document.title = doc.title + " · arty"
    const versions = el("select")
    versions.ariaLabel = "Version"
    for (const v of revisions.versions) {
        versions.add(new Option("v" + v.n, v.n, false, v.n === doc.version))
    }
    let source = params.get("view") === "source"
    function address(version) {
        const query = new URLSearchParams()
        if (version) query.set("version", version)
        if (source) query.set("view", "source")
        return location.pathname + (query.size ? "?" + query : "")
    }
    versions.onchange = () => location.assign(address(versions.value))
    const error = alertBox()
    const remove = button("Delete document", () => {
        if (confirm("Delete this document, all versions and all comments? This cannot be undone.")) {
            run(remove, error, async () => {
                await api(path, "DELETE")
                clearDrafts()
                location.replace("/")
            })
        }
    }, "danger")
    const article = markdown(doc.html, true)
    const blocks = new Map([...article.querySelectorAll("[data-line]")].map(b =>
        [Number(b.dataset.line), b]))
    const gutter = el("div", "gutter")
    const end = el("footer")
    const sheet = el("aside")
    sheet.hidden = true
    const count = el("span")
    const toggle = icon(button("", () => {
        toggle.ariaPressed = String(!resolved())
        if (!resolved() && current?.resolved) close()
        markers()
    }), "resolved", "Show resolved threads")
    toggle.ariaPressed = "false"
    const resolved = () => toggle.ariaPressed === "true"
    const prev = icon(button("", () => step(-1)), "prev", "Previous thread")
    const next = icon(button("", () => step(1)), "next", "Next thread")
    const bar = el("div", "bar", count, prev, next, toggle)
    if (!old) bar.append(icon(button("", () => open(null)), "comment", "Comment"))
    const title = el("h1", "", doc.title)
    title.title = doc.title
    const actions = tools(doc, changeView, remove)
    const header = el("header", "", icon(link("", "/"), "home", "Documents"), title,
        el("div", "meta", author(doc.by), versions, date(doc.at, true)), bar, actions)
    const latest = link("Read the latest", address())
    const rendered = el("article", "", article, gutter)
    const plain = el("pre", "source")
    plain.tabIndex = 0
    main.className = "reader"
    main.querySelector("nav").replaceWith(header)
    const notices = el("div", "notices", error)
    header.append(notices)
    if (old) main.append(el("p", "notice", "Older version · Read only. ", latest))
    const drafts = el("div")
    main.append(drafts, rendered, plain, end, sheet)
    function display() {
        icon(actions.firstChild, source ? "rendered" : "source",
            source ? "Show rendered document" : "Show Markdown source", "m")
        latest.href = address()
        rendered.hidden = bar.hidden = end.hidden = drafts.hidden = source
        plain.hidden = !source
        if (source && !plain.childElementCount) {
            // Two text nodes instead of a DOM element for every line.
            const text = doc.markdown.replace(/\r\n?/g, "\n")
            const count = text.split("\n").length
            const numbers = el("span", "", Array.from({length:count}, (_, i) => i+1).join("\n"))
            numbers.ariaHidden = "true"
            plain.append(numbers, el("span", "", text))
        }
    }
    display()

    // Match the first visible passage to its source line, in either direction.
    let previous
    function changeView() {
        if (busy) return
        if (!sheet.hidden) close()
        const top = header.offsetHeight + 8
        const height = parseFloat(getComputedStyle(plain).lineHeight)
        let line = 1, target
        if (source) {
            line += Math.max(0, Math.floor((top - plain.getBoundingClientRect().top - 8) / height))
            for (const [n, block] of blocks) {
                if (n > line && target) break
                target = block
            }
        } else {
            for (const [n, block] of blocks) {
                line = n
                if (block.getBoundingClientRect().bottom > top) break
            }
        }
        const from = scrollY
        source = !source
        display()
        history.replaceState(null, "", address(params.get("version")))
        if (previous?.to === from && previous.width === innerWidth) scrollTo(0, previous.from)
        else if (!from) scrollTo(0, 0)
        else if (source) scrollBy(0, plain.getBoundingClientRect().top + (line-1)*height + 8 - top)
        else if (target) scrollBy(0, target.getBoundingClientRect().top - header.offsetHeight - 8)
        position()
        previous = {from, to:scrollY, width:innerWidth}
    }

    const key = "draft:" + id + ":"
    // If a publication moved the passage, keep the draft on its original
    // version. Only the server can carry it forward to the right block.
    if (!old) {
        for (const name of Object.keys(sessionStorage)) {
            if (!name.startsWith(key)) continue
            const draft = JSON.parse(sessionStorage.getItem(name))
            if (draft.version && draft.version !== doc.version) {
                const resume = button("Resume draft from v" + draft.version, () => {
                    if (sessionStorage.getItem(name)) open(null, null, name)
                    else resume.remove()
                })
                drafts.append(resume)
            }
        }
    }
    function clearDrafts() {
        for (const k of Object.keys(sessionStorage)) {
            if (k.startsWith(key)) sessionStorage.removeItem(k)
        }
    }
    let current, selected, returnTo, visible, busy = false
    let updateSheet, generation = 0
    function lineOf(t) {
        return old ? t.written_on.line : t.now.line
    }
    function step(direction) {
        const i = visible.indexOf(current)
        openThread(visible[i < 0 ? (direction > 0 ? 0 : visible.length - 1) :
            (i + direction + visible.length) % visible.length])
        const control = direction > 0 ? next : prev
        control.focus({preventScroll:true})
    }
    function openThread(t) {
        open(lineOf(t), t)
    }
    function markers() {
        visible = doc.threads.filter(t => !t.resolved || resolved())
            .sort((a,b) => (lineOf(a) ?? Infinity) - (lineOf(b) ?? Infinity))
        prev.disabled = next.disabled = !visible.length
        const label = doc.threads.filter(t => !t.resolved).length + " open"
        if (count.textContent !== label) count.textContent = label
        const marks = new Map([...gutter.children].map(m => [+m.dataset.at, m]))
        const bubbles = [], footer = []
        const groups = new Map()
        for (const t of visible) {
            const line = lineOf(t)
            if (!groups.has(line)) groups.set(line, [])
            groups.get(line).push(t)
        }
        for (const [line, threads] of groups) {
            const block = blocks.get(line)
            if (!block) continue
            const mark = marks.get(line) || button("", null, "mark")
            mark.onclick = () => openThread(threads[0])
            if (mark.textContent !== String(threads.length)) {
                mark.textContent = threads.length
                mark.ariaLabel = threads.length + (threads.length === 1 ? " thread" : " threads") +
                    " on line " + line
                mark.dataset.at = line
            }
            bubbles.push(mark)
        }
        reconcile(gutter, bubbles)
        const rows = new Map([...end.children].map(row => [row.key, row]))
        for (const removed of [false, true]) {
            const threads = visible.filter(t => !blocks.has(lineOf(t)) &&
                (t.written_on.line !== null) === removed)
            if (!threads.length) continue
            const heading = rows.get(removed) || el("h2")
            const label = removed ? (threads.some(t => t.now.state === "earlier") ?
                "On other versions" : "On text no longer here") : "On this document"
            if (heading.textContent !== label) heading.textContent = label
            heading.key = removed
            footer.push(heading)
            for (const t of threads) {
                const row = rows.get(t.id) || el("div", "row",
                    button(t.written_on.quote || t.comments[0].body, () => openThread(t), "excerpt"),
                    removed ? original(t) : "", el("span", "counts"))
                row.key = t.id
                const text = t.comments.length + (t.comments.length === 1 ? " comment" : " comments")
                if (row.lastChild.textContent !== text) row.lastChild.textContent = text
                footer.push(row)
            }
        }
        reconcile(end, footer)
        updateSheet?.()
        position()
    }
    function original(t) {
        return link("v" + t.written_on.version, "?version=" + t.written_on.version)
    }
    function position() {
        if (source) return
        let y = 0
        const top = article.getBoundingClientRect().top
        for (const mark of gutter.children) {
            y = Math.max(y, blocks.get(+mark.dataset.at).getBoundingClientRect().top - top)
            mark.style.top = y + "px"
            y += mark.offsetHeight
        }
        end.style.marginTop = Math.max(32, y - article.offsetHeight) + "px"
    }
    new ResizeObserver(position).observe(article)
    markers()

    function choose(event) {
        const block = event.target.closest("[data-line]")
        if (!block || event.target.closest("a") || !getSelection().isCollapsed) return
        if (event.type === "keydown" && event.key !== "Enter") return
        if (event.type === "keydown") event.preventDefault()
        const line = Number(block.dataset.line)
        const t = visible.find(t => lineOf(t) === line)
        if (!old || t) open(line, old ? t : undefined)
    }
    article.onclick = article.onkeydown = choose
    function close() {
        if (busy) return
        sheet.hidden = true
        selected?.classList.remove("selected")
        main.classList.remove("reading")
        updateSheet = null
        current = null
        returnTo?.focus({preventScroll:true})
    }
    document.addEventListener("keydown", e => {
        if (e.key === "Escape" && !main.querySelector("dialog[open]")) {
            if (!sheet.hidden && main.contains(sheet)) close()
        }
    })

    function fit() {
        if (sheet.hidden) return
        const view = window.visualViewport
        const narrow = matchMedia("(max-width: 1040px)").matches
        sheet.style.height = narrow ? Math.round(view.height * (view.height < 500 ? .68 : .52)) + "px" : ""
        sheet.style.bottom = narrow ? Math.max(0, innerHeight - view.height - view.offsetTop) + "px" : ""
        if (selected) {
            const space = narrow ? sheet.getBoundingClientRect().top : innerHeight
            const rect = selected.getBoundingClientRect()
            const top = header.offsetHeight
            scrollBy(0, rect.top - Math.max(top + 6, (space - rect.height + top) / 2))
        }
    }
    window.visualViewport.addEventListener("resize", fit)

    function open(line, t, saved, keepPlace = false) {
        if (busy) return
        if (sheet.hidden) returnTo = blocks.get(line) || document.activeElement
        selected?.classList.remove("selected")
        current = t
        selected = blocks.get(line)
        selected?.classList.add("selected")
        main.classList.add("reading")
        sheet.hidden = false
        const body = el("div", "conversation")
        const dismiss = button("×", close)
        dismiss.ariaLabel = "Close discussion"
        const heading = t ? (t.resolved ? "Resolved" : "Discussion") :
            line === null ? "Comment on document" : "Comment on passage"
        const header = el("div", "head", el("strong", "", heading), dismiss)
        sheet.replaceChildren(header, body)
        const tabs = el("div", "tabs")
        if (!t && selected) tabs.dataset.passage = "Line " + line
        body.append(tabs)
        if (t) {
            if (!old && selected) header.insertBefore(button("New thread", () => {
                if (busy) return
                open(line, null, null, true)
            }), dismiss)
            if (!old && ["changed", "removed", "earlier"].includes(t.now.state)) {
                body.append(el("p", "notice", t.now.state === "changed" ?
                    "The text has changed since " : t.now.state === "earlier" ?
                    "Written on " : "Text removed since ", original(t)),
                    el("blockquote", "", t.written_on.quote))
            }
        } else if (selected) body.append(el("blockquote", "", selected.innerText))
        const controls = !old && compose(line, t, header, saved, body)
        const buttons = new Map()
        let shown = 0
        updateSheet = () => {
            const related = visible.filter(other => lineOf(other) === line && line !== null)
            if (t && line !== null && !related.includes(t)) related.push(t)
            const show = related.length > 0
            reconcile(tabs, show ? related.map((other, i) => {
                if (!buttons.has(other)) buttons.set(other, button("", () => {
                    openThread(other)
                    sheet.querySelector(".active")?.focus({preventScroll:true})
                }, t === other ? "active" : ""))
                const tab = buttons.get(other)
                const label = "Thread " + (i+1)
                if (tab.textContent !== label) tab.textContent = label
                return tab
            }) : [])
            if (!t) return
            const title = t.resolved ? "Resolved" : "Discussion"
            if (header.firstChild.textContent !== title) header.firstChild.textContent = title
            if (controls) controls()
            while (shown < t.comments.length) {
                const c = t.comments[shown++]
                body.append(el("section", "", el("div", "meta", author(c.by), date(c.at)),
                    markdown(c.html)))
            }
        }
        updateSheet()
        if (keepPlace) {
            sheet.querySelector("textarea").focus({preventScroll:true})
            return
        }
        fit()
        dismiss.focus({preventScroll:true})
    }

    function compose(line, t, header, saved, body) {
        const target = t ? "threads/" + encodeURIComponent(t.id) : path
        const storage = saved || key + (t ? target : doc.version + ":" + line)
        const field = el("textarea")
        field.placeholder = t ? "Write a reply…" : "Write a comment…"
        field.ariaLabel = field.placeholder
        field.rows = 2
        const warning = alertBox()
        const send = button(t ? "Reply" : "Comment", post, "primary")
        let draft = JSON.parse(sessionStorage.getItem(storage) || "null")
        if (saved) {
            header.firstChild.textContent = "Draft on v" + draft.version +
                (draft.line ? ", line " + draft.line : "")
        }
        field.value = draft?.body || ""
        send.disabled = !field.value.trim()
        field.oninput = () => {
            draft = {...draft, body:field.value, request_id:crypto.randomUUID()}
            if (!t) {
                draft.version ??= doc.version
                if (line != null) draft.line = line
            }
            send.disabled = !field.value.trim()
            if (field.value) sessionStorage.setItem(storage, JSON.stringify(draft))
            else sessionStorage.removeItem(storage)
        }
        field.onkeydown = e => {
            if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey) || e.isComposing || e.keyCode === 229) return
            e.preventDefault()
            if (!e.repeat) post()
        }
        async function change(control, action) {
            if (busy) return
            generation++
            busy = field.readOnly = true
            warning.replaceChildren()
            try {
                const result = await action()
                if (t) Object.assign(t, result, {now:t.now})
                else {
                    if (result.latest !== doc.version) {
                        result.now = saved && result.written_on.line !== null ?
                            {line:null, state:"earlier"} : {line, state:"same"}
                    }
                    const found = doc.threads.find(other => other.id === result.id)
                    if (found) Object.assign(found, result)
                    else doc.threads.push(result)
                    busy = false
                    open(lineOf(result), found || result, null, true)
                }
                markers()
                if (control === send) body.scrollTop = body.scrollHeight
            } catch (e) {
                warning.textContent = e.message
                if (control === send) send.textContent = "Retry"
            } finally {
                busy = field.readOnly = false
                generation++
            }
        }
        function post() {
            if (busy || !field.value.trim()) return
            const pending = el("div", "pending", el("small", "", "Sending…"), draft.body)
            pending.role = "status"
            body.append(pending)
            body.scrollTop = body.scrollHeight
            change(send, async () => {
                try {
                    const result = await api(target + (t ? "/comments" : "/threads") + "?html=1", "POST", draft)
                    sessionStorage.removeItem(storage)
                    field.value = ""
                    send.textContent = t ? "Reply" : "Comment"
                    if (document.activeElement === send) field.focus({preventScroll:true})
                    send.disabled = true
                    return result
                } finally {
                    pending.remove()
                }
            })
        }
        const hint = el("span", "", "⌘/Ctrl + Enter")
        sheet.append(el("div", "composer", warning, field, el("div", "submit", send, hint)))
        if (t) {
            const resolve = button("", () => change(resolve,
                () => api(target + "?html=1", "PATCH", {resolved:!t.resolved})))
            header.insertBefore(resolve, header.lastChild)
            return () => {
                const label = t.resolved ? "Reopen" : "Resolve"
                if (resolve.textContent !== label) resolve.textContent = label
            }
        }
    }

    // The document arrives after load, too late for native scroll restoration.
    history.scrollRestoration = "manual"
    const place = "reading-place"
    window.addEventListener("pagehide", () => {
        sessionStorage.setItem(place, JSON.stringify({
            url, source, y: scrollY, resolved: resolved(),
            thread: sheet.hidden ? null : current?.id
        }))
    })
    const saved = JSON.parse(sessionStorage.getItem(place) || "null")
    sessionStorage.removeItem(place)
    if (saved?.url === url && saved.source === source &&
        performance.getEntriesByType("navigation")[0]?.type !== "navigate") {
        toggle.ariaPressed = String(saved.resolved)
        markers()
        scrollTo(0, saved.y)
        const thread = visible.find(t => t.id === saved.thread)
        if (thread) {
            openThread(thread)
            sheet.querySelector("section:last-child")?.scrollIntoView({block:"nearest"})
        }
    }

    const update = alertBox()
    notices.append(update)
    watch(update, async () => {
        if (busy) return false
        const started = generation
        const fresh = await api(path + "?html=comments" + (old ? "&version=" + doc.version : ""))
        // A slow read must never roll back a local write.
        if (started !== generation) return false
        if (fresh.latest > doc.latest && !title.childElementCount) {
            title.replaceChildren(button("Document updated · Read latest", () => {
                if (busy) return
                if (params.has("version")) location.assign(address())
                else location.reload()
            }, "revision"))
        }
        const known = new Map(doc.threads.map(t => [t.id, t]))
        for (const thread of fresh.threads) {
            const existing = known.get(thread.id)
            // Positions in the latest text may refer to entirely different passages.
            if (fresh.version !== doc.version) {
                if (existing) thread.now = existing.now
                else if (thread.written_on.version === doc.version) thread.now = {
                    line:thread.written_on.line, state:"same"
                }
                else if (thread.written_on.line !== null) continue
            }
            if (existing) Object.assign(existing, thread)
            else doc.threads.push(thread)
        }
        markers()
    }, id)
}
