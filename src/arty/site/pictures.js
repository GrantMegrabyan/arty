import {el, link, button, reconcile} from "./app.js"
import {icon} from "./tools.js"

export function pictureFolder(doc) {
    return "/picture/" + doc.id + "/" + doc.version + "/"
}
function pictureAddress(doc, name) {
    return pictureFolder(doc) + doc.files[name].sha256 + "/" + name
}

// A picture set: a grid of all, and an enlarged view of one or two. Place is called with the spot
// the owner picks for a comment, and is missing in an older version. Read is called with a thread.
export function pictureSet(doc, place, read) {
    const names = Object.keys(doc.files)
    function picture(name) {
        const img = el("img")
        img.alt = name
        return img
    }
    const large = names.map(picture)
    const failure = "Cannot display this picture."
    let origin, revision = 0
    let shown = null, beside = null
    const grid = el("div", "grid", ...names.map((name, i) => {
        const img = el("img")
        img.alt = ""
        img.loading = "lazy"
        const preview = el("span", "preview", img)
        img.onerror = () => preview.replaceChildren(failure)
        img.src = pictureAddress(doc, name)
        const thumb = button(el("span", "", preview, el("span", "filename", name)), () => show(i), "thumb")
        thumb.append(el("span", "commented"))
        return thumb
    }))
    const count = el("span", "count")
    const back = icon(button("", () => show(null)), "grid", "All pictures", "Esc")
    const prev = icon(button("", () => step(-1)), "prev", "Previous picture", "←")
    const next = icon(button("", () => step(1)), "next", "Next picture", "→")
    const pair = icon(button("", () => {
        beside = beside === null ? picture(names[shown]) : null
        if (beside !== null) shown = (shown + 1) % names.length
        update()
    }), "beside", "Side by side", "s")
    // Only after this button does a click on a picture start a comment.
    let placing = false
    const spot = icon(button("", () => setPlacing(!placing)), "comment", "Comment on a spot")
    spot.append(el("span", "", "Comment on a spot"))
    spot.hidden = !place
    const save = icon(link("", ""), "download", "Download this picture")
    save.download = ""
    function pane() {
        const caption = el("figcaption"), frame = el("div", "frame"), canvas = el("div", "canvas")
        return {caption, frame, canvas, marks: new Map(), figure: el("figure", "", caption, frame)}
    }
    const left = pane(), right = pane()
    const sides = el("div", "sides", left.figure, right.figure)
    const hint = el("div", "placingHint")
    hint.role = "status"
    const enlarged = el("div", "enlarged",
        el("div", "strip", back, el("div", "steps", prev, count, next), spot, pair, save), hint, sides)
    prev.disabled = next.disabled = pair.disabled = names.length < 2
    count.ariaLive = "polite"
    back.append(el("span", "", "All pictures"))
    pair.append(el("span", "", "Side by side"))

    function show(i) {
        if (i !== null) origin = i
        shown = i
        if (i === null) {
            beside = null
            setPlacing(false)
        }
        update()
        if (i === null) grid.children[origin].focus()
        else back.focus({preventScroll: true})
    }
    function step(by) {
        shown = (shown + by + names.length) % names.length
        update()
    }
    async function decode(img) {
        if (!img.src) img.src = pictureAddress(doc, img.alt)
        try {
            await img.decode()
            return img
        } catch {
            return null
        }
    }
    function fit() {
        const images = sides.querySelectorAll("img")
        let scale = Infinity
        for (const img of images) {
            const frame = img.closest(".frame")
            scale = Math.min(scale, frame.clientWidth / img.naturalWidth,
                frame.clientHeight / img.naturalHeight)
        }
        for (const img of images) img.style.width = img.naturalWidth * scale + "px"
    }
    new ResizeObserver(fit).observe(right.frame)

    function display(pane, img, name, label) {
        pane.caption.textContent = name
        pane.caption.title = name
        if (label) pane.caption.prepend(el("b", "", label))
        pane.name = name
        pane.canvas.replaceChildren(img || "")
        pane.marks.clear()
        pane.frame.replaceChildren(img ? pane.canvas : failure)
    }
    async function update() {
        const request = ++revision
        grid.hidden = shown !== null
        enlarged.hidden = shown === null
        if (shown === null) return
        const current = decode(large[shown])
        const fixed = beside && decode(beside)
        if (names.length > 1) {
            for (const offset of new Set([1, names.length - 1])) {
                decode(large[(shown + offset) % names.length])
            }
        }
        const [img, pinned] = await Promise.all([current, fixed])
        // A later keypress can finish decoding first.
        if (request !== revision) return
        count.textContent = shown + 1 + " of " + names.length
        pair.ariaPressed = String(beside !== null)
        save.href = "/api/v1/docs/" + doc.id + "?version=" + doc.version +
            "&format=download&file=" + names[shown] + "&sha256=" + doc.files[names[shown]].sha256
        left.figure.hidden = beside === null
        if (beside) display(left, pinned, beside.alt, "Fixed")
        else left.frame.replaceChildren()
        display(right, img, names[shown], beside && "Active")
        drawMarks()
        fit()
    }

    // The comments on spots, as {file, x, y, label, thread}. The one being written has no thread.
    let spots = [], active = null
    function drawMarks() {
        for (const pane of [left, right]) {
            const img = pane.canvas.querySelector("img")
            if (!img) continue
            const marks = spots.filter(s => s.file === pane.name).map(s => {
                const known = s.thread && pane.marks.get(s.thread.id)
                const mark = known || (s.thread ? button(s.label, () => read(s.thread), "spot") :
                    el("span", "spot new"))
                if (s.thread) {
                    mark.ariaLabel = "Comment " + s.label + " on " + s.file
                    mark.classList.toggle("active", s.thread === active)
                    mark.classList.toggle("resolved", s.thread.resolved)
                    pane.marks.set(s.thread.id, mark)
                }
                mark.style.left = s.x * 100 + "%"
                mark.style.top = s.y * 100 + "%"
                return mark
            })
            reconcile(pane.canvas, [img, ...marks])
        }
    }
    function mark(newSpots, thread, counts) {
        spots = newSpots
        active = thread
        drawMarks()
        names.forEach((name, i) => {
            const n = counts.get(name) || 0
            grid.children[i].lastChild.textContent = n ? n + (n === 1 ? " comment" : " comments") : ""
        })
    }
    function setPlacing(on) {
        placing = on
        spot.ariaPressed = String(on)
        sides.classList.toggle("placing", on)
        const action = matchMedia("(pointer: coarse)").matches ? "Tap" : "Click"
        hint.textContent = on ? action + " the picture where the comment belongs. " +
            "Press Esc or use the comment button again to cancel." : ""
    }
    setPlacing(false)
    // Before the marks get it, so that a new spot can be on an old one. A key has no position.
    sides.addEventListener("click", e => {
        const img = placing && e.detail && e.target.closest(".canvas")?.querySelector("img")
        if (!img) return
        e.preventDefault()
        e.stopPropagation()
        const box = img.getBoundingClientRect()
        const part = (at, from, size) => Number(Math.min(1, Math.max(0, (at - from) / size)).toFixed(4))
        setPlacing(false)
        place({file: img.alt, x: part(e.clientX, box.left, box.width), y: part(e.clientY, box.top, box.height)})
    }, true)
    // Enlarges the picture of a thread, unless it is already there.
    function open(name) {
        if (shown !== null && (names[shown] === name || beside?.alt === name)) return
        shown = origin = names.indexOf(name)
        update()
    }
    let start
    sides.addEventListener("touchstart", e => {
        start = e.touches.length === 1 && visualViewport.scale === 1 ? e.touches[0] : null
    }, {passive: true})
    sides.addEventListener("touchend", e => {
        if (!start) return
        const dx = e.changedTouches[0].clientX - start.clientX
        const dy = e.changedTouches[0].clientY - start.clientY
        start = null
        if (names.length > 1 && Math.abs(dx) > Math.max(45, 2 * Math.abs(dy))) step(dx < 0 ? 1 : -1)
    })
    document.addEventListener("keydown", e => {
        if (placing && e.key === "Escape") {
            e.stopImmediatePropagation()
            return setPlacing(false)
        }
        if (shown === null || e.ctrlKey || e.altKey || e.metaKey || e.isComposing ||
            document.querySelector("dialog[open], aside:not([hidden])") ||
            e.target.closest("input, textarea, select, .panel")) return
        const act = {ArrowLeft: () => step(-1), ArrowRight: () => step(1),
            Escape: () => show(null), s: () => pair.click()}[e.key]
        if (!act || (names.length < 2 && e.key !== "Escape")) return
        e.preventDefault()
        act()
    })
    update()
    const view = el("div", "set", grid, enlarged)
    // A phone keyboard can move the discussion up without resizing the page.
    function keyboard() {
        view.style.setProperty("--visible", visualViewport.height + "px")
        view.style.setProperty("--keyboard", Math.max(0,
            innerHeight - visualViewport.height - visualViewport.offsetTop) + "px")
    }
    visualViewport.addEventListener("resize", keyboard)
    visualViewport.addEventListener("scroll", keyboard)
    keyboard()
    return {view, mark, open}
}
