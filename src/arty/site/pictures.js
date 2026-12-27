import {el, link, button} from "./app.js"
import {icon} from "./tools.js"

export function pictureAddress(doc, name) {
    return "/picture/" + doc.id + "/" + doc.version + "/" + name
}

// A picture set: a grid of all, and an enlarged view of one or two.
export function pictureSet(doc) {
    const names = Object.keys(doc.files)
    const large = names.map(name => {
        const img = el("img")
        img.alt = name
        return img
    })
    let shown = null, beside = null
    const grid = el("div", "grid", ...names.map((name, i) => {
        const img = el("img")
        img.alt = ""
        img.loading = "lazy"
        img.src = pictureAddress(doc, name)
        return button(img, () => show(i), "thumb")
    }))
    grid.childNodes.forEach((thumb, i) => thumb.append(el("span", "", names[i])))
    const name = el("strong"), count = el("span", "count")
    const back = icon(button("", () => show(null)), "home", "All pictures", "Esc")
    const prev = icon(button("", () => step(-1)), "prev", "Previous picture", "←")
    const next = icon(button("", () => step(1)), "next", "Next picture", "→")
    const pair = icon(button("", () => {
        beside = beside === null ? shown : null
        if (beside !== null) shown = (shown + 1) % names.length
        update()
    }), "panel", "Side by side", "s")
    const save = icon(link("", ""), "download", "Download this picture")
    save.download = ""
    const left = el("figure"), right = el("figure")
    const enlarged = el("div", "enlarged",
        el("div", "strip", back, name, count, prev, next, pair, save), el("div", "sides", left, right))
    prev.disabled = next.disabled = pair.disabled = names.length < 2

    function load(i) {
        const img = large[(i + names.length) % names.length]
        if (!img.src) img.src = pictureAddress(doc, img.alt)
    }
    function show(i) {
        const from = shown
        shown = i
        if (i === null) beside = null
        update()
        if (i === null) grid.children[from]?.focus()
        else back.focus({preventScroll: true})
    }
    function step(by) {
        shown = (shown + by + names.length) % names.length
        update()
    }
    function update() {
        grid.hidden = shown !== null
        enlarged.hidden = shown === null
        if (shown === null) return
        // The neighbours are loaded ahead, so that a swap shows at once.
        for (const i of [shown, shown + 1, shown - 1]) load(i)
        name.textContent = names[shown]
        count.textContent = shown + 1 + " of " + names.length
        pair.ariaPressed = String(beside !== null)
        save.href = "/api/v1/docs/" + doc.id + "?version=" + doc.version +
            "&format=download&file=" + names[shown]
        left.hidden = beside === null
        if (beside !== null) left.replaceChildren(large[beside].cloneNode(), el("figcaption", "", names[beside]))
        right.replaceChildren(large[shown], el("figcaption", "", names[shown]))
    }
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
