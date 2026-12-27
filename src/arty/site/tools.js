import {el, link, button, main} from "./app.js"

const paths = {
    palette: "M12 3a9 9 0 1 0 0 18c4 0-2-6 3-6h2c7 0 4-12-5-12ZM7 12h.5M10 8h.5M15 8h.5M17 11h.5",
    full: "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5",
    window: "M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5",
    panel: "M3 4h18v16H3zM15 4v16",
    grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
    beside: "M3 5h8v14H3zM13 5h8v14h-8z",
    home: "M15 5l-7 7 7 7",
    source: "M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
    rendered: "M3 5h18v14H3zM7 9h10M7 12h10M7 15h5",
    done: "M5 12l5 5 9-11",
    copy: "M8 8h12v13H8zM4 16V3h12",
    link: "M10 14l4-4m-5 0 5-5a4 4 0 0 1 6 6l-4 4m-1-1-5 5a4 4 0 0 1-6-6l4-4",
    raw: "M14 3H5v18h14V8zM14 3v5h5M9 12h6m-6 4h6",
    download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
    light: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
    dark: "M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z",
    automatic: "M3 4h18v13H3zM12 17v3m-4 0h8",
    help: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 4 3q-1 .5-1 2m0 3v.1",
    more: "M5 12h.5M12 12h.5M19 12h.5",
    delete: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
    drop: "M3 4h18v4H3zM5 8v12h14V8M9.5 11.5l5 5m0-5-5 5",
    prev: "M6 15l6-6 6 6",
    next: "M6 9l6 6 6-6",
    resolved: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
    comment: "M3 4h18v13H9l-6 4zM12 7v7m-3.5-3.5h7"
}

export function icon(node, name, label, key) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg")
    svg.setAttribute("viewBox", "0 0 24 24")
    svg.setAttribute("aria-hidden", "true")
    const path = document.createElementNS(svg.namespaceURI, "path")
    path.setAttribute("d", paths[name])
    svg.append(path)
    node.replaceChildren(svg)
    node.classList.add("icon")
    node.ariaLabel = label
    node.title = label + (key ? " (" + key + ")" : "")
    return node
}

export function themePicker() {
    const existing = main.querySelector(".picker")
    if (existing) return existing
    const picker = icon(el("label", "picker"), "palette", "Theme")
    const select = el("select")
    select.ariaLabel = "Theme"
    for (const [value, name] of themes.choices) select.add(new Option(name, value))
    select.onchange = () => themes.choose(select.value)
    function sync() {
        select.value = themes.current
        picker.title = "Theme · " + themes.choices.get(themes.current)
    }
    sync()
    document.addEventListener("themechange", sync)
    picker.append(select)
    return picker
}

let status, timer
export async function copyText(text) {
    let copied = true
    try {
        await navigator.clipboard.writeText(text)
    } catch {
        copied = false
    }
    status.textContent = copied ? "Copied" : "Clipboard unavailable"
    clearTimeout(timer)
    timer = setTimeout(() => status.replaceChildren(), 1800)
    return copied
}

export function tools(doc, change, remove, drop) {
    status = el("div", "toast")
    status.role = "status"
    const page = doc.kind === "page"
    const wide = page || doc.kind === "pictures"
    const dropped = doc.files && !Object.keys(doc.files).length
    const noSource = wide && (dropped || !page)
    const view = button("", change)
    const markdown = icon(button("", () => copyText(doc.markdown)), "copy", "Copy Markdown", "c")
    const address = icon(button("", () => copyText(location.href)), "link", "Copy link", "l")
    const url = "/api/v1/docs/" + doc.id + "?version=" + doc.version + "&format="
    const raw = icon(link("", url + "raw"), "raw", page ? "Open HTML source" : "Open plain text", "r")
    raw.target = "_blank"
    raw.rel = "noopener"
    const download = icon(link("", url + "download"), "download", page ? "Download HTML" : "Download Markdown", "d")
    // A normal navigation can be suppressed when the shortcut follows a tap.
    // Let the server supply the filename through Content-Disposition.
    download.download = ""
    // Keep the original quick toggle and its keyboard shortcut.
    const modes = ["automatic", "light", "dark"]
    const theme = button("", () => {
        themes.choose(modes[(modes.indexOf(themes.current) + 1) % modes.length])
    })
    function showTheme() {
        const mode = themes.current
        icon(theme, modes.includes(mode) ? mode : "automatic", "Change theme · " + themes.choices.get(mode), "t")
    }
    showTheme()
    document.addEventListener("themechange", showTheme)
    const help = el("dialog", "help", el("h2", "", "Keyboard shortcuts"))
    const show = icon(button("", () => help.showModal()), "help", "Keyboard shortcuts", "?")
    const keys = {...(wide ? {} : {m:view, c:markdown}), l:address,
        ...(noSource ? {} : {r:raw, d:download}), t:theme, "?":show}
    view.hidden = markdown.hidden = wide
    raw.hidden = download.hidden = noSource
    for (const [key, control] of Object.entries(keys)) {
        help.append(el("div", "row", {m:"Switch view", t:"Change theme"}[key] || control.ariaLabel,
            el("kbd", "", key)))
    }
    help.append(el("div", "row", "Send comment or reply", el("kbd", "", "⌘/Ctrl + Enter")))
    help.append(button("Close", () => help.close()))
    const extra = el("div", "extra", raw, download, theme, themePicker(), show,
        ...(drop && !dropped ? [icon(drop, "drop", "Drop the files of this version")] : []),
        icon(remove, "delete", "Delete document"))
    const more = icon(button("", () => {
        more.ariaExpanded = String(extra.classList.toggle("expanded"))
    }), "more", "Document menu")
    more.ariaExpanded = "false"
    // Opening the mobile menu must leave selected document text intact.
    more.onmousedown = e => e.preventDefault()
    theme.onmousedown = e => e.preventDefault()
    function dismiss() {
        extra.classList.remove("expanded")
        more.ariaExpanded = "false"
    }
    document.addEventListener("click", e => {
        if (!more.contains(e.target) && !e.target.closest(".picker")) dismiss()
    })
    document.addEventListener("keydown", e => {
        if (e.key === "Escape" && extra.classList.contains("expanded")) {
            e.stopImmediatePropagation()
            dismiss()
            more.focus({preventScroll:true})
            return
        }
        if (!main.contains(view) || help.open || e.ctrlKey || e.altKey || e.metaKey ||
            e.repeat || e.isComposing || e.target.isContentEditable ||
            e.target.closest("input, textarea, select")) return
        const control = keys[e.key]
        if (control) {
            e.preventDefault()
            control.click()
        }
    })
    main.append(help, status)
    const controls = el("div", "tools", view, markdown, address, more, extra)
    if (wide) extra.prepend(address)
    return controls
}
