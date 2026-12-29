import {copyText, icon, tools} from "./tools.js"
import {hearPlace, holds, pageFrame} from "./page.js"
import {boxOf, characters, findWords, overlap, paint, pointOf, sameWords, smallestAt, topOf} from "./highlight.js"
import {pictureFolder, pictureSet} from "./pictures.js"
import {main, params, el, link, button, author, date, api, alertBox, run, watch, reconcile} from "./app.js"

// Only the renderer's HTML fields pass through here. Parse in an inert template,
// then copy the Markdown vocabulary without styles, handlers, IDs or form controls.
// Own is where the pictures of a document are. A comment has none.
function markdown(html, blocks = false, own = null) {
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
                if (/^data:image\/(png|jpeg|gif|webp|avif);base64,/i.test(src) ||
                    (own && src.startsWith(own))) node.src = src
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

function addCopyButtons(content) {
    for (const pre of content.querySelectorAll("pre")) {
        // The newline before the closing fence is not part of the code.
        const code = pre.textContent.replace(/\n$/, "")
        const reset = () => icon(copy, "copy", "Copy code")
        let timer
        const copy = button("", async () => {
            const copied = await copyText(code)
            clearTimeout(timer)
            if (!copied) return reset()
            icon(copy, "done", "Copied")
            timer = setTimeout(reset, 1800)
        }, "copy")
        reset()
        const box = el("div", "code", copy)
        pre.replaceWith(box)
        box.append(pre)
    }
    return content
}

// As many as the server takes.
const MOST_CHARACTERS = 10_000

export async function reader(id) {
    const path = "docs/" + id
    const query = new URLSearchParams({html: "1"})
    if (params.has("version")) query.set("version", params.get("version"))
    const url = path + "?" + query
    // Settle the reading metrics before measuring notes or restoring scroll.
    const [doc, revisions] = await Promise.all([
        api(url), api(path + "/versions"),
        document.fonts.load('15px "JetBrains Mono"').catch(() => {}),
        document.fonts.load('bold 15px "JetBrains Mono"').catch(() => {})
    ])
    const old = doc.version !== doc.latest
    document.title = doc.title + " · arty"
    const versions = el("select")
    versions.ariaLabel = "Version"
    for (const v of revisions.versions) {
        versions.add(new Option("v" + v.n, v.n, false, v.n === doc.version))
    }
    const page = doc.kind === "page"
    // A page and a picture set fill the window, and comments open over them.
    const wide = page || doc.kind === "pictures"
    let source = !wide && params.get("view") === "source"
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
    const drop = button("", () => {
        if (confirm("Drop the files of version " + doc.version + "? " +
            (wide ? "It" : "Its pictures") + " can then no longer be shown. " +
            "Its comments stay. This cannot be undone.")) {
            run(drop, error, async () => {
                await api(path + "/versions/" + doc.version + "/files", "DELETE")
                location.reload()
            })
        }
    }, "danger")
    const article = addCopyButtons(markdown(doc.html, true, pictureFolder(doc)))
    const blocks = new Map([...article.querySelectorAll("[data-line]")].map(b =>
        [Number(b.dataset.line), b]))
    const gutter = el("div", "gutter")
    const end = el("footer")
    const sheet = el("aside")
    sheet.hidden = true
    const count = el("span")
    const toggle = icon(button("", () => {
        toggle.ariaPressed = String(!resolved())
        if (current?.resolved) close()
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
    const actions = tools(doc, changeView, remove, old && doc.files && drop)
    const view = actions.firstChild
    const activeView = el("span", "view")
    activeView.ariaCurrent = "true"
    activeView.hidden = wide
    actions.insertBefore(activeView, view.nextSibling)
    const back = icon(link("", "/"), "home", "Documents")
    back.append(el("span", "", "Documents"))
    const header = el("header", "", back, title, actions)
    actions.insertBefore(versions, actions.querySelector(".extra"))
    actions.insertBefore(bar, actions.querySelector(".extra"))
    const totals = el("span")
    const kicker = el("div", "meta kicker", author(doc.by),
        "· version " + doc.version + " of " + doc.latest + " ·", date(doc.at), totals)
    const latest = link("Read the latest", address())
    const rendered = el("article", "", article, gutter)
    const plain = el("pre", "source")
    plain.tabIndex = 0
    main.className = "reader"
    main.querySelector("nav").replaceWith(header)
    const notices = el("div", "notices", error)
    header.append(notices)
    const dropped = doc.files && !Object.keys(doc.files).length
    if (old && !wide) {
        main.append(el("p", "notice", "Older version · Read only. ",
            dropped ? "Its pictures were dropped. " : "", latest))
    }
    const drafts = el("div")
    const panel = el("div", "panel")
    const stage = el("div", "stage")
    // Where the page says it is, and the pictures of a set.
    let said = null, set
    if (wide) showWide()
    else main.append(drafts, kicker, rendered, plain, end, sheet)
    function display() {
        icon(view, source ? "rendered" : "source",
            source ? "Show rendered document" : "Show Markdown source", "m")
        view.append(el("span", "", source ? "Text" : "Markdown"))
        activeView.textContent = source ? "Markdown" : "Text"
        activeView.classList.toggle("second", source)
        latest.href = address()
        kicker.hidden = rendered.hidden = bar.hidden = end.hidden = drafts.hidden = source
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

    // The document is an HTML page in a locked frame, or a picture set.
    function showWide() {
        main.className = "reader page"
        const caution = el("span", "caution", "By ", el("b", "", doc.by.name),
            page ? ". arty never asks for your password here." : "")
        const warning = el("strong", "", " Do not type anything private into this page.")
        warning.hidden = true
        const unheld = el("span", "unheld", "This page could send out what you type. ",
            button("Ask again", e => run(e.target, error, async () => {
                await api("pages-unasked", "DELETE")
                check()
            })))
        unheld.hidden = true
        caution.append(warning, unheld)
        const comments = icon(button("", () => showPanel(panel.hidden)), "panel", "Comments")
        comments.ariaExpanded = "false"
        panel.showing = shown => { comments.ariaExpanded = String(shown) }
        const full = icon(button("", () => {
            if (document.fullscreenElement) document.exitFullscreen()
            else document.documentElement.requestFullscreen().catch(() => {})
        }), "full", "Full screen")
        full.hidden = !document.fullscreenEnabled
        document.addEventListener("fullscreenchange", () => {
            const on = !!document.fullscreenElement
            icon(full, on ? "window" : "full", on ? "Leave full screen" : "Full screen")
        })
        title.after(caution)
        const navigation = el("div", "head", el("strong", "", "Comments"), prev, next, toggle)
        bar.append(comments, full)
        panel.hidden = true
        panel.append(navigation, drafts, end, el("p", "empty", "No open comments."), sheet)
        if (old) caution.append(el("span", "older", "Older version · Read only. ", latest))
        main.append(stage, panel)
        if (dropped) return showDropped()
        if (!page) {
            set = pictureSet(doc, old ? null : spot => open(null, null, null, false, spot), openThread)
            return stage.append(set.view)
        }
        // A page can take the focus, and with it what someone types into a comment. While they
        // are in the panel the frame is inert, so no click or key of theirs can lead into it.
        // If it has the focus even so, the page took it, and arty closes the page.
        let field, deafen
        const shut = reason => {
            deafen?.()
            said = null
            stage.replaceChildren(el("div", "ask", el("h2", "", "arty closed this page"),
                el("p", "", reason),
                button("Show it again", () => {
                    load().catch(e => { error.textContent = e.message })
                }, "primary")))
        }
        const guard = () => {
            // Firefox names the body, not the frame. In another window or tab, nothing has the focus.
            if (!stage.inert || !document.hasFocus() || panel.contains(document.activeElement)) return
            shut("It took the keyboard while you were in the comments. Check what you wrote.")
            setTimeout(() => field?.focus({preventScroll:true}))
        }
        document.addEventListener("focusin", e => {
            if (stage.contains(e.target)) return guard()
            stage.inert = panel.contains(e.target)
            if (stage.inert) field = e.target
        })
        window.addEventListener("blur", () => {
            guard()
            setTimeout(guard)
        })
        document.addEventListener("pointerdown", e => {
            if (!panel.contains(e.target)) stage.inert = false
        }, true)
        let turn = 0
        const load = async () => {
            const mine = ++turn
            // The key in the address ends after some hours, so take a new one.
            const fresh = await api(path + "?html=comments&version=" + doc.version)
            if (mine !== turn) return
            if (!fresh.page_url) return showDropped()
            const frame = pageFrame(fresh.page_url, doc.title)
            deafen?.()
            said = null
            stage.replaceChildren(frame)
            deafen = hearPlace(frame, fresh.files, place => { said = place },
                () => shut("It sent arty too many messages. What you wrote is still there."))
        }
        const failed = e => { error.textContent = e.message }
        const ask = () => {
            const choice = (label, line, answer, cls) => {
                const b = button(label, () => run(b, error, async () => {
                    await answer?.()
                    line.hidden = false
                    await load()
                }), cls)
                return b
            }
            stage.replaceChildren(el("div", "ask", el("h2", "", "Show this page?"),
                el("p", "", "An agent made this page. It cannot get at your documents or your sign-in. " +
                    "But in this browser it could send what you type into it to somebody else, " +
                    "so type nothing private there."),
                el("div", "choices", choice("Show this page", warning, null, "primary"),
                    choice("Show all pages in this browser", unheld, () => api("pages-unasked", "PUT")))))
        }
        const check = () => {
            const mine = ++turn
            deafen?.()
            said = null
            warning.hidden = unheld.hidden = true
            stage.replaceChildren(el("p", "ask", "Checking what this browser can hold back…"))
            holds().then(held => {
                if (mine !== turn) return
                if (held) load().catch(failed)
                else ask()
            })
        }
        // The server says whether the owner answered for good here, from a cookie no script can read.
        if (doc.page_unasked) {
            unheld.hidden = false
            load().catch(failed)
            holds().then(held => { if (held) unheld.hidden = true })
        } else check()
    }
    function showDropped() {
        stage.replaceChildren(el("div", "ask", el("h2", "", "The files of this version were dropped"),
            el("p", "", "The version can no longer be shown. Its comments are still here.")))
    }
    // For one comment on a picture, the panel goes away with it and uncovers the picture.
    function showPanel(shown, forOne = false) {
        if (!shown && !sheet.hidden) close()
        if (busy) return
        if (!shown && panel.contains(document.activeElement)) document.activeElement.blur()
        panel.hidden = !shown
        panel.forOne = forOne
        if (!shown) stage.inert = false
        panel.showing(shown)
    }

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
        hideOffer()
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
    // Nobody selects the same words twice by chance, so such a draft gets a button too.
    function offerDrafts() {
        if (old) return
        drafts.replaceChildren()
        for (const name of Object.keys(sessionStorage)) {
            if (!name.startsWith(key)) continue
            const draft = JSON.parse(sessionStorage.getItem(name))
            const here = draft.version === doc.version
            if (!draft.version || (here && !draft.selection)) continue
            drafts.append(button(here ? "Resume draft on \"" + short(draft.selection.quote) + "\"" :
                "Resume draft from v" + draft.version, () => {
                if (!sessionStorage.getItem(name)) return offerDrafts()
                if (here) open(draft.selection.start.line, null, name, false, null, draft.selection)
                else open(null, null, name)
            }))
        }
    }
    function short(quote) {
        const text = quote.replace(/\s+/g, " ")
        return text.length > 40 ? text.slice(0, 39) + "…" : text
    }
    offerDrafts()
    function clearDrafts() {
        for (const k of Object.keys(sessionStorage)) {
            if (k.startsWith(key)) sessionStorage.removeItem(k)
        }
    }
    // The comment button for the selection, and the passage it stands for.
    const offer = icon(button("", comment, "offer"), "comment", "Comment on selection")
    offer.hidden = true
    main.append(offer)
    let chosen, declined, passed, pressed = false, dragging = false, touch = false
    let opening, endsSelection = false
    // The spot or place of the comment that is being written.
    let pending = null
    let current, selected, returnTo, visible, busy = false
    // The exact words that a new comment is on, and the thread whose note has the focus.
    let picked = null, pointed = null
    let updateSheet, generation = 0
    // Where the words of a comment are in the version shown here, if it is on exact words
    // and they are still there.
    const found = new WeakMap()
    function wordsOf(t) {
        const place = old ? t.written_on.selection : t.now.selection
        if (!place?.start) return null
        if (found.get(t)?.place !== place) {
            const words = findWords(blocks, place)
            found.set(t, {place, words: words && sameWords(words.quote, t.written_on.selection.quote) ? words : null})
        }
        return found.get(t).words
    }
    function lineOf(t) {
        return wordsOf(t)?.parts[0].line ?? (old ? t.written_on.line : t.now.line)
    }
    function quoteOf(t) {
        return t.written_on.selection?.quote ?? t.written_on.quote
    }
    function hasChanged(t) {
        if (old || t.written_on.file) return false
        return t.written_on.selection && t.now.state !== "earlier" ? !wordsOf(t) && t.now.line !== null :
            t.now.state === "changed"
    }
    // In the margin, only threads that share words with the open one need a way there from it.
    function together(other, t) {
        const a = wordsOf(other), b = t ? wordsOf(t) : picked
        return !margin.matches || !a || !b || overlap(a, b)
    }
    function asWritten(t) {
        const {line, selection} = t.written_on
        return {line, state: "same", selection: selection &&
            {state: "same", start: selection.start, end: selection.end}}
    }
    function elsewhere(t) {
        return {line: null, state: "earlier", selection: t.written_on.selection &&
            {state: "changed", start: null, end: null}}
    }
    function drawHighlights() {
        const active = pointed || (sheet.hidden ? null : current)
        const normal = visible.filter(t => !t.resolved && t !== active).map(wordsOf).filter(Boolean)
        const strong = [visible.includes(active) && wordsOf(active), !sheet.hidden && picked].filter(Boolean)
        paint(normal, strong)
        for (const note of main.querySelectorAll(".note")) {
            note.classList.toggle("linked", !!active && note.firstChild.dataset.thread === active.id)
        }
    }
    function step(direction) {
        const i = visible.indexOf(current)
        openThread(visible[i < 0 ? (direction > 0 ? 0 : visible.length - 1) :
            (i + direction + visible.length) % visible.length])
        const control = direction > 0 ? next : prev
        control.focus({preventScroll:true})
    }
    function openThread(t) {
        if (set && t.written_on.file && inThisVersion(t)) set.open(t.written_on.file)
        open(lineOf(t), t)
    }
    // Whether the file that was commented on is the one shown here.
    function inThisVersion(t) {
        return old || t.now.state === "same"
    }
    function drawSpots() {
        if (!set) return
        const spots = [], counts = new Map()
        // The numbers count all spots, so that they stay when a thread is resolved.
        doc.threads.filter(t => t.written_on.x !== null).forEach((t, i) => { t.label = String(i + 1) })
        for (const t of visible) {
            const {file, x, y} = t.written_on
            if (!file || !inThisVersion(t)) continue
            counts.set(file, (counts.get(file) || 0) + 1)
            if (x !== null) spots.push({file, x, y, label: t.label, thread: t})
        }
        if (pending) spots.push(pending)
        set.mark(spots, sheet.hidden ? null : current, counts)
    }
    // A page says its own place, so arty shows it only as text and never as an address.
    function placeText({file, place, x, y}) {
        const text = place ? file + " " + place : file
        const words = el("code", "", text)
        const at = part => Math.round(part * 100) + "%"
        return el("span", "place", words, x === null || x === undefined ? "" :
            el("span", "coordinates", at(x) + " from the left, " + at(y) + " from the top"))
    }
    function writtenOn(t) {
        const {version} = t.written_on
        const location = el("span", "", placeText(t.written_on))
        if (page && t.comments[0].by.kind === "person") location.append(", as the page said")
        const line = el("p", "where", t.label ? el("b", "", t.label) : "", location)
        if (old || version === doc.version) return line
        const state = {same: "The same file as in ", changed: "The file has changed since ",
            removed: "The file was removed after ", earlier: "Written on "}[t.now.state]
        location.append(el("span", "fileState " + t.now.state, state, original(t)))
        return line
    }
    const margin = matchMedia("(min-width: 1140px)")
    const notes = new Map()
    const observer = new ResizeObserver(position)
    observer.observe(article)
    margin.addEventListener("change", () => {
        const focused = document.activeElement
        markers()
        if (sheet.contains(focused)) focused.focus({preventScroll:true})
        fit()
    })

    function preview(t) {
        const last = t.comments.at(-1)
        const waiting = !t.resolved && last.by.kind === "agent"
        const status = t.resolved ? "Resolved" : waiting ? "Waiting for you" :
            "Waiting for " + doc.by.name
        const n = t.comments.length
        const head = button("", () => openThread(t), "note-title")
        head.dataset.thread = t.id
        head.append(el("span", "", status), el("span", "", n + (n === 1 ? " note" : " notes")))
        const note = el("div", waiting ? "note await" : "note", head)
        note.onclick = e => {
            if (!e.target.closest("button, a, pre, .scroll") && getSelection().isCollapsed) openThread(t)
        }
        if (t.resolved) {
            note.classList.add("resolved")
            return note
        }
        if (hasChanged(t)) {
            note.append(el("div", "change", "Text changed since ", original(t), ". It read:",
                el("div", "snippet", quoteOf(t))))
        } else if (t.written_on.selection) {
            note.append(el("div", "quote snippet", quoteOf(t)))
        }
        // Bound the preview even for a conversation with hundreds of replies.
        for (const c of n > 3 ? [t.comments[0], ...t.comments.slice(-2)] : t.comments) {
            const body = markdown(c.html)
            body.classList.add("snippet")
            // The full discussion contains the interactive copy, including any
            // links and scrollable tables that would be clipped in this excerpt.
            body.inert = true
            const who = c.by.kind === "person" ? el("b", "", "You") : author(c.by)
            note.append(el("div", "meta", who, "·", date(c.at, true)), body)
        }
        return note
    }

    function placeNotes(group, block) {
        if (margin.matches) {
            gutter.append(group)
        } else if (block.matches("tr")) {
            // A table row is a passage in its own right, even in a scrolling table.
            const cell = el("td", "", group)
            cell.colSpan = block.cells.length
            block.after(el("tr", "note-row", cell))
        } else if (block.matches("li")) block.append(group)
        else (block.closest(".code") || block).after(group)
    }

    function markers() {
        visible = doc.threads.filter(t => !t.resolved || resolved())
            .sort((a,b) => (lineOf(a) ?? Infinity) - (lineOf(b) ?? Infinity) ||
                (wordsOf(a)?.parts[0].from ?? -1) - (wordsOf(b)?.parts[0].from ?? -1))
        prev.disabled = next.disabled = !visible.length
        const label = doc.threads.filter(t => !t.resolved).length + " open"
        if (count.textContent !== label) count.textContent = label
        drawSpots()
        const waiting = visible.filter(t => !t.resolved && t.comments.at(-1).by.kind === "agent")
        totals.replaceChildren("· " + label)
        if (waiting.length) totals.append(el("b", "", ", " + waiting.length + " await you"))
        const footer = []
        // In the margin each selection has a note of its own beside it. Elsewhere, and for
        // comments on a whole passage, the notes of a passage are together.
        const groups = new Map(), annotated = new Set()
        const keyOf = t => margin.matches && wordsOf(t) ? t.id : lineOf(t)
        for (const t of visible) {
            const name = keyOf(t)
            if (!groups.has(name)) groups.set(name, {line: lineOf(t), words: wordsOf(t), threads: []})
            groups.get(name).threads.push(t)
            if (!wordsOf(t)) annotated.add(lineOf(t))
        }
        let activeKey = null
        if (selected && !sheet.hidden) {
            const line = Number(selected.dataset.line)
            const words = current ? wordsOf(current) : picked
            activeKey = !margin.matches || !words ? line : current ? current.id : "new"
            if (!groups.has(activeKey)) groups.set(activeKey, {line, words, threads: []})
            if (activeKey === "new") groups.get(activeKey).words = words
            if (!words) annotated.add(line)
        }
        for (const [name, group] of notes) {
            if (groups.has(name) && group.wide === margin.matches && group.line === groups.get(name).line) continue
            observer.unobserve(group)
            const container = group.closest(".note-row") || group
            container.remove()
            notes.delete(name)
        }
        for (const [line, block] of blocks) block.classList.toggle("annotated", annotated.has(line))
        for (const [name, {line, words, threads}] of groups) {
            const block = blocks.get(line)
            if (!block) continue
            let group = notes.get(name)
            if (!group) {
                group = el("div", "notes", el("div", "previews"))
                group.wide = margin.matches
                group.line = line
                notes.set(name, group)
                placeNotes(group, block)
                observer.observe(group)
            }
            group.words = margin.matches ? words : null
            const previews = group.firstChild
            if (!threads.length) {
                previews.replaceChildren()
                group.signature = null
                continue
            }
            const mark = previews.firstChild || button("", null, "mark")
            mark.onclick = () => openThread(threads[0])
            mark.textContent = threads.length
            mark.ariaLabel = threads.length + (threads.length === 1 ? " thread" : " threads") +
                " on line " + line
            mark.dataset.at = line
            const signature = JSON.stringify(threads.map(t => [t.id, t.resolved, t.comments.length]))
            if (group.signature !== signature) {
                group.signature = signature
                const focused = document.activeElement
                const id = previews.contains(focused) && focused.dataset.thread
                const items = threads.map(preview)
                reconcile(previews, [mark, ...items])
                if (id) {
                    const replacement = items.find(item => item.firstChild.dataset.thread === id)
                    const target = replacement?.firstChild || mark
                    target.focus({preventScroll:true})
                }
            }
        }
        const parent = notes.get(activeKey) || (wide ? panel : main)
        if (sheet.parentNode !== parent) parent.append(sheet)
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
                    button(quoteOf(t) || t.comments[0].body, () => openThread(t), "excerpt"),
                    t.written_on.file ? writtenOn(t) : "",
                    removed && (old || !t.written_on.file) ? original(t) : "", el("span", "counts"))
                row.key = t.id
                const text = t.comments.length + (t.comments.length === 1 ? " comment" : " comments")
                if (row.lastChild.textContent !== text) row.lastChild.textContent = text
                footer.push(row)
            }
        }
        reconcile(end, footer)
        updateSheet?.()
        drawHighlights()
        position()
    }
    function original(t) {
        return link("v" + t.written_on.version, "?version=" + t.written_on.version)
    }
    function position() {
        if (source) return
        let y = 0
        if (margin.matches) {
            const top = article.getBoundingClientRect().top
            const positions = [...notes.values()].map(group => ({
                group, height: group.offsetHeight,
                start: (group.words ? topOf(group.words) : blocks.get(group.line).getBoundingClientRect().top) - top
            }))
            // The open thread stays beside its text, and the notes above it make room. It comes
            // first on its line, so that a new note there does not move what someone is writing.
            const open = ({group}) => group.contains(sheet) && !sheet.hidden
            const order = one => one.start - (open(one) ? 8 : 0)
            positions.sort((a,b) => order(a) - order(b))
            const active = positions.findIndex(open)
            for (let i = active - 1; i >= 0; i--) {
                const next = positions[i+1]
                positions[i].start = Math.min(positions[i].start, next.start - positions[i].height - 14)
            }
            for (const {group, start, height} of positions) {
                y = Math.max(y, start + 4)
                group.style.top = y + "px"
                y += height + 14
            }
        }
        end.style.marginTop = Math.max(32, y - article.offsetHeight) + "px"
        placeOffer()
    }
    markers()

    function passageText(block) {
        const copy = block.cloneNode(true)
        for (const group of copy.querySelectorAll(".notes, .note-row, button")) group.remove()
        return copy.textContent
    }

    // The thread on the shortest words at this point, or the one on the whole passage.
    function threadAt({target, clientX, clientY}) {
        const block = target.closest("[data-line]")
        if (!block || target.closest("a, button, .notes")) return
        const line = Number(block.dataset.line)
        const shown = visible.filter(t => !t.resolved || t === current)
            .map(t => ({t, words: wordsOf(t)})).filter(({words}) => words)
        return smallestAt(shown, line, clientX, clientY)?.t || onPassage(line)
    }
    function onPassage(line) {
        return visible.find(t => lineOf(t) === line && !wordsOf(t))
    }
    article.onclick = e => {
        const t = threadAt(e)
        if (!t || e.detail > 1 || endsSelection || !getSelection().isCollapsed) return
        // Opening scrolls the page, so first see whether a double click follows.
        opening = setTimeout(() => {
            if (getSelection().isCollapsed) openThread(t)
        }, 300)
    }
    article.onkeydown = e => {
        const block = e.target.closest("[data-line]")
        if (e.key !== "Enter" || !block || e.target.closest("a, button, .notes") ||
            !getSelection().isCollapsed) return
        e.preventDefault()
        const line = Number(block.dataset.line)
        const t = onPassage(line) || (old && visible.find(other => lineOf(other) === line))
        if (!old || t) open(line, old ? t : undefined)
    }
    for (const name of ["focusin", "focusout"]) {
        main.addEventListener(name, e => {
            const at = (name === "focusin" ? e.target : e.relatedTarget)?.closest?.(".note")
            const t = at ? visible.find(other => other.id === at.firstChild.dataset.thread) : null
            if (t === pointed) return
            pointed = t
            drawHighlights()
        })
    }

    // A picture has no text to select, so its passage gets a button of its own.
    if (!old) {
        for (const block of new Set([...article.querySelectorAll("img")].map(i => i.closest("[data-line]")))) {
            if (!block) continue
            const own = block.cloneNode(true)
            for (const inner of own.querySelectorAll("[data-line]")) inner.remove()
            if (own.textContent.trim()) continue
            const image = [...block.querySelectorAll("img")].find(i => i.closest("[data-line]") === block)
            const add = icon(button("", () => open(Number(block.dataset.line), null), "picture"),
                "comment", "Comment on picture")
            const place = image.closest("a") || image
            place.after(add)
        }
    }

    // Find the first and last selected text or picture in the document.
    function selection() {
        const made = getSelection()
        if (old || source || !made.rangeCount || made.isCollapsed) return
        const range = made.getRangeAt(0)
        const walker = document.createTreeWalker(article, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
            node => {
                if (!range.intersectsNode(node)) return NodeFilter.FILTER_REJECT
                if (node.nodeType === Node.TEXT_NODE || node.localName === "img") return NodeFilter.FILTER_ACCEPT
                return node.matches(".notes, .note-row, button") ? NodeFilter.FILTER_REJECT :
                    NodeFilter.FILTER_SKIP
            })
        // In code, the spaces before the first word of a line and after the last one count too.
        let first, last, firstWord, lastWord, indent, tail
        while (walker.nextNode()) {
            const node = walker.currentNode
            const block = node.parentElement.closest("[data-line]")
            if (!block) continue
            let start = 0, end = 0
            if (node.nodeType === Node.TEXT_NODE) {
                start = node === range.startContainer ? range.startOffset : 0
                end = node === range.endContainer ? range.endOffset : node.length
                const text = node.data.slice(start, end)
                const code = block.matches("pre")
                const line = text.match(/^\s*/)[0].lastIndexOf("\n") + 1
                if (indent && (line || indent.block !== block)) indent = null
                if (code && !firstWord && line < text.length) indent ??= {node, start: start + line, end, block}
                if (!text.trim()) {
                    if (!code || !text || tail !== block) continue
                    const spaces = text.split("\n")[0].length
                    if (spaces) last = lastWord = {node, start, end: start + spaces, block}
                    if (spaces < text.length) tail = null
                    continue
                }
                const after = text.slice(text.trimEnd().length)
                const kept = code ? after.split("\n")[0].length : 0
                tail = code && kept === after.length ? block : null
                end = start + text.trimEnd().length + kept
                start += text.length - text.trimStart().length
            }
            last = {node, start, end, block}
            first ??= last
            if (node.nodeType === Node.TEXT_NODE) {
                lastWord = last
                if (!firstWord) firstWord = first = indent?.node === node ? {...last, start: indent.start} : indent || last
            }
        }
        if (!first) return
        const backward = range.startContainer === made.focusNode && range.startOffset === made.focusOffset
        return {first, last, firstWord, lastWord, backward, line: Number(first.block.dataset.line)}
    }
    function currentSelection() {
        const s = getSelection()
        return [s.anchorNode, s.anchorOffset, s.focusNode, s.focusOffset]
    }
    function sameSelection(a) {
        const b = currentSelection()
        return a?.every((value, i) => value === b[i])
    }
    function hideOffer() {
        chosen = null
        offer.hidden = true
    }
    function updateOffer() {
        if (pressed) return
        // The event can come late, so only another selection resets these.
        if (!sameSelection(passed)) passed = null
        if (!sameSelection(declined)) declined = null
        chosen = dragging || declined ? null : selection()
        if (!chosen) return hideOffer()
        offer.hidden = false
        placeOffer()
    }
    function declineOffer() {
        declined = currentSelection()
        const block = chosen.first.block
        const focused = document.activeElement === offer
        hideOffer()
        if (focused) block.focus({preventScroll:true})
    }
    function comment() {
        if (!chosen || busy) return
        // A tap may have cleared the selection, and a key can come before its event.
        const {line, firstWord, lastWord} = selection() || chosen
        const place = firstWord && {
            start: pointOf(firstWord.block, firstWord.node, firstWord.start),
            end: pointOf(lastWord.block, lastWord.node, lastWord.end)
        }
        pressed = false
        hideOffer()
        getSelection().removeAllRanges()
        // Pictures have no words, so a selection of nothing else is on their passage.
        if (place) open(place.start.line, null, null, false, null, {...place, quote: findWords(blocks, place).quote})
        else open(line, null)
    }

    function edge({node, start, end}, atStart) {
        if (node.nodeType !== Node.TEXT_NODE) return node.getBoundingClientRect()
        const range = document.createRange()
        range.setStart(node, atStart ? start : end - 1)
        range.setEnd(node, atStart ? start + 1 : end)
        const rects = range.getClientRects()
        return rects[atStart ? 0 : rects.length - 1] || node.parentElement.getBoundingClientRect()
    }
    function placeOffer() {
        if (!chosen) return
        const {first, last, backward} = chosen
        if (!first.node.isConnected || !last.node.isConnected) return hideOffer()
        const range = document.createRange()
        if (first.node.nodeType === Node.TEXT_NODE) range.setStart(first.node, first.start)
        else range.setStartBefore(first.node)
        if (last.node.nodeType === Node.TEXT_NODE) range.setEnd(last.node, last.end)
        else range.setEndAfter(last.node)
        const target = backward ? first : last
        const clip = target.node.parentElement.closest("pre, .scroll")?.getBoundingClientRect()
        const rects = [...range.getClientRects()].filter(r => r.width && r.height).map(r => {
            const shared = clip && first.node.parentElement.closest("pre, .scroll") ===
                last.node.parentElement.closest("pre, .scroll")
            return {left: shared ? Math.max(r.left, clip.left) : r.left,
                right: shared ? Math.min(r.right, clip.right) : r.right, top: r.top, bottom: r.bottom}
        }).filter(r => r.right > r.left)
        // Pinch zoom can show a part of the window, and the header covers its top.
        const gap = 6, width = offer.offsetWidth, height = offer.offsetHeight
        const bounds = {
            left: viewport.offsetLeft + gap, right: viewport.offsetLeft + viewport.width - gap,
            top: Math.max(header.getBoundingClientRect().bottom, viewport.offsetTop) + gap,
            bottom: viewport.offsetTop + viewport.height - gap
        }
        const seen = rects.some(r => r.bottom > bounds.top && r.top < bounds.bottom)
        // Keep its box while it has the focus, or the focus would be lost.
        offer.style.visibility = seen || document.activeElement === offer ? "" : "hidden"
        const at = edge(target, backward)
        const left = clip ? Math.max(at.left, clip.left) : at.left
        const right = clip ? Math.min(at.right, clip.right) : at.right
        const all = {left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity}
        for (const r of rects) {
            all.left = Math.min(all.left, r.left)
            all.right = Math.max(all.right, r.right)
            all.top = Math.min(all.top, r.top)
            all.bottom = Math.max(all.bottom, r.bottom)
        }
        if (!sheet.hidden && getComputedStyle(sheet).position === "fixed") {
            const panel = sheet.getBoundingClientRect()
            if (margin.matches) rects.push(panel)
            else bounds.bottom = Math.min(bounds.bottom, panel.top - gap)
        }
        const middle = (at.top + at.bottom - height) / 2
        const before = [[left - width - gap, at.top - height - gap], [left - width - gap, middle]]
        const after = [[right + gap, at.bottom + gap], [right + gap, middle]]
        // On a touch screen the browser's menu and handles are next to the
        // selection, so the button keeps to a corner of the window.
        const places = touch ? [[bounds.right, bounds.bottom], [bounds.right, bounds.top]] : [
            ...(backward ? [...before, ...after] : [...after, ...before]),
            [all.right + gap, middle], [all.left - width - gap, middle],
            [left, all.top - height - gap], [left, all.bottom + gap]
        ]
        let best, least = Infinity
        for (const [x, y] of places) {
            const l = Math.max(bounds.left, Math.min(x, bounds.right - width))
            const t = Math.max(bounds.top, Math.min(y, bounds.bottom - height))
            let covered = 0
            for (const r of rects) {
                covered += Math.max(0, Math.min(l + width, r.right) - Math.max(l, r.left)) *
                    Math.max(0, Math.min(t + height, r.bottom) - Math.max(t, r.top))
            }
            if (covered < least) {
                best = [l, t]
                least = covered
            }
        }
        offer.style.left = best[0] + "px"
        offer.style.top = best[1] + "px"
    }

    document.addEventListener("selectionchange", updateOffer)
    document.addEventListener("pointerdown", e => {
        clearTimeout(opening)
        endsSelection = !getSelection().isCollapsed
        touch = e.pointerType === "touch"
        pressed = offer.contains(e.target)
        // Touch selections have their own handles and send no pointer events.
        dragging = !pressed && !touch && e.button === 0
        if (dragging) hideOffer()
    }, true)
    for (const name of ["pointerup", "pointercancel"]) {
        document.addEventListener(name, () => {
            dragging = false
            // A tap can clear the selection before the click arrives.
            if (pressed) setTimeout(() => {
                pressed = false
                updateOffer()
            }, 500)
            else updateOffer()
        }, true)
    }
    offer.onmousedown = e => e.preventDefault()
    let frame
    function followOffer() {
        if (chosen) frame ||= requestAnimationFrame(() => {
            frame = 0
            placeOffer()
        })
    }
    document.addEventListener("scroll", followOffer, true)
    addEventListener("resize", followOffer)
    document.addEventListener("keydown", e => {
        clearTimeout(opening)
        if (e.key !== "Tab" || e.ctrlKey || e.altKey || e.metaKey) return
        // The event for a new selection can come after the next key.
        if (!chosen) updateOffer()
        if (!chosen) return
        const focused = document.activeElement
        if (focused === offer) {
            // Go on from the passage, as if the button came after it.
            chosen.first.block.focus({preventScroll:true})
            if (e.shiftKey) e.preventDefault()
            else passed = currentSelection()
        } else if (!sameSelection(passed) && !e.shiftKey && (focused === document.body || article.contains(focused))) {
            e.preventDefault()
            offer.style.visibility = ""
            offer.focus({preventScroll:true})
        }
    })
    function close() {
        if (busy) return
        sheet.hidden = true
        selected?.classList.remove("selected", "beside")
        main.classList.remove("reading")
        updateSheet = null
        current = selected = pending = picked = null
        offerDrafts()
        markers()
        if (panel.forOne) showPanel(false)
        returnTo?.focus({preventScroll:true})
    }
    document.addEventListener("keydown", e => {
        if (e.key === "Escape" && !main.querySelector("dialog[open]")) {
            if (!chosen) updateOffer()
            if (chosen) declineOffer()
            else if (!sheet.hidden && main.contains(sheet)) close()
        }
    })

    const phone = matchMedia("(max-width: 600px)")
    const viewport = window.visualViewport
    function dock() {
        if (sheet.hidden || margin.matches || (selected && !sheet.classList.contains("pinned"))) return
        // A software keyboard can pan the visual viewport without resizing it.
        const inset = Math.max(0, innerHeight - viewport.height - viewport.offsetTop)
        sheet.style.bottom = inset + "px"
        sheet.style.setProperty("--underlay", inset + "px")
    }

    function atBottom(body) {
        return body.scrollHeight - body.scrollTop <= body.clientHeight + 1
    }

    function grow(field) {
        if (!field || !phone.matches) return
        const scroll = field.scrollTop
        field.style.setProperty("--draft", "0px")
        field.style.setProperty("--draft", field.scrollHeight + 2 + "px")
        field.scrollTop = scroll
    }

    function passageBox() {
        const words = current ? wordsOf(current) : picked
        if (!words) return selected.getBoundingClientRect()
        const box = boxOf(words)
        // Of a long selection, the first line leads to the rest.
        return box.height < viewport.height * .4 ? box : words.parts[0].first.getBoundingClientRect()
    }

    function fit() {
        if (sheet.hidden) return
        const body = sheet.querySelector(".conversation")
        const atEnd = atBottom(body)
        const narrow = !margin.matches
        // Crowded margins can push a note far below its passage. Pin the
        // discussion while editing there or when a phone keyboard is up.
        sheet.classList.remove("pinned")
        if (selected) {
            const passage = passageBox()
            const gap = sheet.getBoundingClientRect().top - passage.top
            sheet.classList.toggle("pinned", viewport.height < 550 ||
                gap > viewport.height * .45 || (narrow && selected.matches("li")))
        }
        const height = Math.round(viewport.height * (viewport.height < 500 ? .68 : .52))
        const compact = phone.matches && (viewport.height < 550 || innerHeight - viewport.height > 150)
        if (compact && selected) sheet.classList.add("pinned")
        const inline = selected && !sheet.classList.contains("pinned")
        sheet.classList.toggle("compact", compact)
        sheet.style.setProperty("--panel-height", narrow && !inline ? height + "px" : "auto")
        sheet.style.setProperty("--visible", viewport.height + "px")
        sheet.style.bottom = ""
        dock()
        grow(sheet.querySelector("textarea"))
        if (phone.matches && atEnd && current) body.scrollTop = body.scrollHeight
        if (selected) {
            if (inline) {
                position()
                const start = passageBox().top
                const bottom = sheet.getBoundingClientRect().bottom
                const room = viewport.height - header.offsetHeight - 20
                scrollBy(0, start - header.offsetHeight - 10 - Math.max(0, room - (bottom - start)) / 2)
                return
            }
            const space = narrow ? sheet.getBoundingClientRect().top : innerHeight
            const rect = passageBox()
            const top = header.offsetHeight
            scrollBy(0, rect.top - Math.max(top + 6, (space - rect.height + top) / 2))
        }
    }
    viewport.addEventListener("resize", fit)
    viewport.addEventListener("scroll", dock)
    viewport.addEventListener("resize", followOffer)
    viewport.addEventListener("scroll", followOffer)

    // The place has the exact words that a new comment is on. Without one it is on the passage.
    function open(line, t, saved, keepPlace = false, spot = null, place = null) {
        if (busy) return
        pending = null
        if (!keepPlace) sheet.classList.remove("pinned")
        if (sheet.hidden) returnTo = blocks.get(line) || document.activeElement
        selected?.classList.remove("selected", "beside")
        current = t
        pointed = null
        picked = !t && place ? findWords(blocks, place) : null
        selected = blocks.get(line)
        // Only a comment on the whole passage marks it. Beside is where words were that have changed.
        if (!(t ? wordsOf(t) : picked)) {
            selected?.classList.add(!old && t?.written_on.selection ? "beside" : "selected")
        }
        main.classList.add("reading")
        if (wide) showPanel(true, !!set && (panel.hidden || panel.forOne))
        sheet.hidden = false
        const body = el("div", "conversation")
        const dismiss = button("×", close)
        dismiss.ariaLabel = "Close discussion"
        const heading = t ? (t.resolved ? "Resolved" : "Discussion") :
            spot ? "Comment on a spot" : line === null ? "Comment on document" :
            picked ? "Comment on selection" : "Comment on passage"
        const header = el("div", "head", el("strong", "", heading), dismiss)
        sheet.replaceChildren(header, body)
        const tabs = el("div", "tabs")
        if (!t && selected) {
            tabs.dataset.passage = "Line " + line
            header.firstChild.append(el("span", "line", " · Line " + line))
        }
        body.append(tabs)
        if (t) {
            if (!old && selected) header.insertBefore(button("New thread", () => {
                if (busy) return
                const words = wordsOf(t)
                open(line, null, null, true, null, words && {...t.now.selection, quote: words.quote})
            }), dismiss)
            const changed = hasChanged(t)
            if (changed || (!old && !t.written_on.file && !wordsOf(t) && ["removed", "earlier"].includes(t.now.state))) {
                body.append(el("p", "notice", changed ?
                    "The text has changed since " : t.now.state === "earlier" ?
                    "Written on " : "Text removed since ", original(t)),
                    el("blockquote", "", quoteOf(t)))
            } else if (t.written_on.selection) body.append(el("blockquote", "quote", quoteOf(t)))
            if (t.written_on.file) body.append(writtenOn(t))
        } else if (selected) body.append(el("blockquote", "passage", picked ? picked.quote : passageText(selected)))
        const controls = !old && compose(line, t, header, saved, body, spot, picked && place)
        const buttons = new Map()
        let shown = 0
        updateSheet = () => {
            const related = visible.filter(other => lineOf(other) === line && line !== null && together(other, t))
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
            const follow = phone.matches && shown < t.comments.length && atBottom(body)
            while (shown < t.comments.length) {
                const c = t.comments[shown++]
                body.append(el("section", "", el("div", "meta", author(c.by), date(c.at)),
                    addCopyButtons(markdown(c.html))))
            }
            if (follow) body.scrollTop = body.scrollHeight
        }
        markers()
        if (keepPlace) {
            grow(sheet.querySelector("textarea"))
            if (phone.matches && t) body.scrollTop = body.scrollHeight
            sheet.querySelector("textarea").focus({preventScroll:true})
            return
        }
        fit()
        if (phone.matches && t) body.scrollTop = body.scrollHeight
        dismiss.focus({preventScroll:true})
    }

    function compose(line, t, header, saved, body, spot, place) {
        if (place && characters(place.quote) > MOST_CHARACTERS) {
            body.append(el("p", "notice", "Select up to " + MOST_CHARACTERS.toLocaleString("en") +
                " characters to comment on them."))
            return
        }
        const target = t ? "threads/" + encodeURIComponent(t.id) : path
        const storage = saved || key + (t ? target : doc.version + ":" + (spot ? "spot" :
            place ? [place.start.line, place.start.offset, place.end.line, place.end.offset].join("-") : line))
        const field = el("textarea")
        field.placeholder = t ? "Write a reply…" : "Write a comment…"
        field.ariaLabel = field.placeholder
        field.rows = 2
        field.autocomplete = "off"
        const warning = alertBox()
        const send = button(t ? "Reply" : "Comment", post, "primary")
        let draft = JSON.parse(sessionStorage.getItem(storage) || "null")
        if (saved) {
            header.firstChild.textContent = "Draft on v" + draft.version +
                (draft.line ? ", line " + draft.line : "")
            if (draft.selection && !place) body.append(el("blockquote", "quote", draft.selection.quote))
        }
        field.value = draft?.body || ""
        // What the page says is taken once, here, so that nothing it sends later changes the comment.
        const earlier = draft?.file && !spot && {file: draft.file, place: draft.place, x: draft.x, y: draft.y}
        const on = !t && (spot || earlier || (page && !saved && said)) || null
        let included = !!(spot || earlier || (on && !draft))
        if (on) {
            const choice = el("input")
            choice.type = "checkbox"
            choice.checked = included
            choice.onchange = () => {
                if (busy) return void (choice.checked = included)
                included = choice.checked
                showPending()
                if (field.value) keep()
                drawSpots()
            }
            const from = on.x === null || on.x === undefined ? "The page says it is at " : "On "
            body.append(el("label", "where", choice, el("span", "", from, placeText(on))))
            showPending()
        }
        function showPending() {
            pending = included && on.x !== null && on.x !== undefined &&
                (!saved || draft.version === doc.version) ? on : null
        }
        function keep() {
            const {version, line: was, selection = place && {quote: place.quote, start: place.start, end: place.end}} =
                draft || {}
            draft = {body: field.value, request_id: crypto.randomUUID()}
            if (!t) {
                draft.version = version ?? doc.version
                draft.line = line ?? was
                if (selection) draft.selection = selection
                if (included) Object.assign(draft, on)
            }
            sessionStorage.setItem(storage, JSON.stringify(draft))
        }
        // On the same spot it is the same comment, which may have arrived although no answer came.
        if (spot && draft && ["file", "x", "y"].some(part => draft[part] !== spot[part])) keep()
        send.disabled = !field.value.trim()
        field.oninput = () => {
            const follow = phone.matches && t && atBottom(body)
            grow(field)
            if (follow) body.scrollTop = body.scrollHeight
            keep()
            send.disabled = !field.value.trim()
            if (!field.value) sessionStorage.removeItem(storage)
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
                        const {version, line: was, file} = result.written_on
                        result.now = version !== doc.version && (was !== null || file) ? elsewhere(result) : asWritten(result)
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
                    offerDrafts()
                    field.value = ""
                    grow(field)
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
                else if (thread.written_on.version === doc.version) thread.now = asWritten(thread)
                else if (thread.written_on.line !== null) continue
                else if (thread.written_on.file) thread.now = elsewhere(thread)
            }
            if (existing) Object.assign(existing, thread)
            else doc.threads.push(thread)
        }
        markers()
    }, id)
}
