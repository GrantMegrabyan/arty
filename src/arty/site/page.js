// A page is loaded unasked only when the browser enforces Connection-Allowlist. The header of
// the first frame allows one address and refuses another, and the frame asks for them in turn.
// A lost connection cannot fail every second request and no other. The control has no header.
// WebRTC only counts against the browser: a frame under the header must not find an address.
export async function holds() {
    const [tested, control] = await Promise.all([ask("index"), ask("control")])
    return tested?.answers === "10101010" && !tested.found &&
        control?.answers === "11111111" && control.found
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
                typeof data.answers === "string" && typeof data.found === "boolean" &&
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

const MOST_IN_A_SECOND = 500
const LONGEST_IN_A_SECOND = 300

// The page may be hostile, so arty takes one kind of message, which says where the page is, and
// does no more with it than remember the last. Files are those of the version shown.
export function hearPlace(frame, files, remember, stop) {
    let since = -Infinity, count, spent
    function hear(message) {
        if (message.source !== frame.contentWindow || message.origin !== "null") return
        const began = performance.now()
        if (began - since > 1000) {
            since = began
            count = spent = 0
        }
        const place = placeIn(message.data, files)
        if (place) remember(place)
        spent += performance.now() - began
        if (++count > MOST_IN_A_SECOND || spent > LONGEST_IN_A_SECOND) stop()
    }
    window.addEventListener("message", hear)
    return () => window.removeEventListener("message", hear)
}

function placeIn(data, files) {
    const valid = data && Object.getPrototypeOf(data) === Object.prototype && data.arty === "place" &&
        typeof data.file === "string" && Object.hasOwn(files, data.file) && data.file.endsWith(".html") &&
        typeof data.hash === "string" && /^(#[!-~]{0,199})?$/.test(data.hash) &&
        Object.keys(data).length === 3
    return valid ? {file: data.file, place: data.hash || null} : null
}
