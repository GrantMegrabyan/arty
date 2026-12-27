// A page is loaded unasked only when Connection-Allowlist stops both a request and
// WebRTC in a test frame, and the same frame without it can do both. A request alone
// may fail by chance. WebRTC finds its own address without a server.
export async function holds() {
    const [tested, control] = await Promise.all([ask("index"), ask("control")])
    return tested?.sent === false && tested.found === false &&
        control?.sent === true && control.found === true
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
                typeof data.sent === "boolean" && typeof data.found === "boolean" &&
                Object.keys(data).length === 3
            done(valid ? data : undefined)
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
