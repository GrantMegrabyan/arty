// This classic script runs before the stylesheet, including on sign-in.
const themes = (() => {
    const choices = new Map([
        ["automatic", "arty · System"],
        ["light", "arty · Light"],
        ["dark", "arty · Dark"],
        ["catppuccin", "Catppuccin · System"],
        ["latte", "Catppuccin · Latte"],
        ["frappe", "Catppuccin · Frappé"],
        ["macchiato", "Catppuccin · Macchiato"],
        ["mocha", "Catppuccin · Mocha"]
    ])
    const dark = matchMedia("(prefers-color-scheme: dark)")
    const root = document.documentElement
    let current
    function apply(value) {
        current = choices.has(value) ? value : "automatic"
        root.dataset.theme = current === "catppuccin" ? (dark.matches ? "mocha" : "latte") : current
        document.dispatchEvent(new Event("themechange"))
    }
    function read() {
        try { return localStorage.getItem("theme") } catch { return null }
    }
    apply(read())
    dark.addEventListener("change", () => {
        if (current === "catppuccin") apply(current)
    })
    window.addEventListener("storage", e => {
        if ((e.key === "theme" || e.key === null) && e.storageArea === localStorage) apply(read())
    })
    return {
        choices,
        get current() { return current },
        choose(value) {
            apply(value)
            try { localStorage.setItem("theme", current) } catch { /* Keep this page's choice. */ }
        }
    }
})()
