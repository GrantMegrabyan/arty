// A page is loaded unasked only when the browser refuses a test frame a request
// under Connection-Allowlist, and lets the same frame make it without.
export async function holds() {
    return await ask("index") === false && await ask("control") === true
}

function ask(name) {
    return new Promise(resolve => {
        const test = document.createElement("iframe")
        test.sandbox = "allow-scripts"
        test.hidden = true
        test.src = "/page/check/" + name + ".html"
        const timer = setTimeout(done, 5000)
        function done(answer) {
            clearTimeout(timer)
            window.removeEventListener("message", hear)
            test.remove()
            resolve(answer)
        }
        function hear({source, origin, data}) {
            if (source !== test.contentWindow || origin !== "null") return
            const valid = data && typeof data === "object" && data.arty === "check" &&
                typeof data.sent === "boolean" && Object.keys(data).length === 2
            done(valid ? data.sent : undefined)
        }
        document.body.append(test)
        window.addEventListener("message", hear)
    })
}

export function pageFrame(url, title) {
    const page = document.createElement("iframe")
    page.sandbox = "allow-scripts allow-forms"
    page.referrerPolicy = "no-referrer"
    page.title = title
    page.src = url
    return page
}
