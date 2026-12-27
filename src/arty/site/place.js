(() => {
    // arty shows this beside a comment. An address it would refuse is left out.
    const tell = () => {
        const hash = /^#[!-~]{0,199}$/.test(location.hash) ? location.hash : ""
        parent.postMessage({arty: "place", file: "NAME", hash}, "*")
    }
    for (const name of ["pushState", "replaceState"]) {
        const own = history[name]
        history[name] = function (...given) {
            own.apply(this, given)
            tell()
        }
    }
    addEventListener("hashchange", tell)
    tell()
})()
