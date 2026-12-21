// Run before the stylesheet and the first paint.
try {
    const theme = localStorage.getItem("theme")
    if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme
} catch { /* Follow the system if storage is unavailable. */ }
