import {el, link, button} from "./app.js"
import {icon} from "./tools.js"

export function pictureFolder(doc) {
    return "/picture/" + doc.id + "/" + doc.version + "/"
}
function pictureAddress(doc, name) {
    return pictureFolder(doc) + doc.files[name].sha256 + "/" + name
}

// A picture set: a grid of all, and an enlarged view of one or two.
export function pictureSet(doc) {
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
        return button(el("span", "", preview, el("span", "filename", name)), () => show(i), "thumb")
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
    const save = icon(link("", ""), "download", "Download this picture")
    save.download = ""
    function pane() {
        const caption = el("figcaption"), frame = el("div", "frame")
        return {caption, frame, figure: el("figure", "", caption, frame)}
    }
    const left = pane(), right = pane()
    const sides = el("div", "sides", left.figure, right.figure)
    const enlarged = el("div", "enlarged",
        el("div", "strip", back, el("div", "steps", prev, count, next), pair, save), sides)
    prev.disabled = next.disabled = pair.disabled = names.length < 2
    count.ariaLive = "polite"
    back.append(el("span", "", "All pictures"))
    pair.append(el("span", "", "Side by side"))

    function show(i) {
        if (i !== null) origin = i
        shown = i
        if (i === null) beside = null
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
            scale = Math.min(scale, img.parentNode.clientWidth / img.naturalWidth,
                img.parentNode.clientHeight / img.naturalHeight)
        }
        for (const img of images) img.style.width = img.naturalWidth * scale + "px"
    }
    new ResizeObserver(fit).observe(right.frame)

    function display(pane, img, name, label) {
        pane.caption.textContent = name
        pane.caption.title = name
        if (label) pane.caption.prepend(el("b", "", label))
        pane.frame.replaceChildren(img || failure)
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
        fit()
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
    return el("div", "set", grid, enlarged)
}
