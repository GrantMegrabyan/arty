// Highlights the exact words of a comment without changing the document's own nodes.
// Offsets count characters as the server does. A string here has two units for some of them.

const ADDED = ".notes, .note-row, button"
const NAMES = ["comment", "comment-overlap", "comment-active"]

export function textNodes(block) {
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, node =>
        node.nodeType === Node.TEXT_NODE ? NodeFilter.FILTER_ACCEPT :
            node.dataset.line || node.matches(ADDED) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP)
    const nodes = []
    while (walker.nextNode()) nodes.push(walker.currentNode)
    return nodes
}

export const characters = text => /[\ud800-\udfff]/.test(text) ? [...text].length : text.length

function units(text, offset) {
    if (!/[\ud800-\udfff]/.test(text)) return offset
    return [...text].slice(0, offset).join("").length
}

export function pointOf(block, node, offset) {
    let before = ""
    for (const other of textNodes(block)) {
        if (other === node) break
        before += other.data
    }
    return {line: Number(block.dataset.line), offset: characters(before + node.data.slice(0, offset))}
}

// The ends of a block without its empty lines, as the server has them. Code keeps its indentation.
const startOf = text => text.slice(0, text.length - text.trimStart().length).lastIndexOf("\n") + 1
function endOf(text) {
    const at = text.indexOf("\n", text.trimEnd().length)
    return at < 0 ? text.length : at
}

// The words between two points, as one part for each block. Null if the document has no such place.
export function findWords(blocks, {start, end}) {
    const parts = []
    for (const [line, block] of blocks) {
        if (line < start.line || line > end.line) continue
        const nodes = textNodes(block)
        const text = nodes.map(node => node.data).join("")
        const from = line === start.line ? units(text, start.offset) : startOf(text)
        const to = line === end.line ? units(text, end.offset) : endOf(text)
        if (from >= to) continue
        const range = document.createRange(), first = document.createRange()
        let at = 0, started = false
        for (const node of nodes) {
            const next = at + node.length
            if (!started && from < next) {
                range.setStart(node, from - at)
                first.setStart(node, from - at)
                first.setEnd(node, from - at + 1)
                started = true
            }
            if (to <= next) {
                range.setEnd(node, to - at)
                break
            }
            at = next
        }
        parts.push({line, from, to, range, first, text: text.slice(from, to)})
    }
    if (!parts.length || parts[0].line !== start.line || parts.at(-1).line !== end.line) return null
    const quote = parts.map(part => part.text).join("\n")
    return {parts, quote, size: characters(quote)}
}

const bare = text => text.replace(/\s+/g, "")
export const sameWords = (a, b) => bare(a) === bare(b)

export function boxOf(words) {
    const boxes = words.parts.map(part => part.range.getBoundingClientRect())
    const top = boxes[0].top, bottom = boxes.at(-1).bottom
    return {top, bottom, height: bottom - top}
}

export const topOf = words => words.parts[0].first.getBoundingClientRect().top

export function smallestAt(found, line, x, y) {
    return found.filter(({words}) => words.parts.some(part => part.line === line &&
        [...part.range.getClientRects()].some(r =>
            x >= r.left && x <= r.right && y >= r.top - 2 && y <= r.bottom + 2)))
        .sort((a, b) => a.words.size - b.words.size)[0]
}

export function overlap(a, b) {
    return a.parts.some(one => b.parts.some(other =>
        one.line === other.line && one.from < other.to && other.from < one.to))
}

function overlaps(all) {
    const edges = new Map()
    for (const {parts} of all) {
        for (const {line, from, to, range} of parts) {
            if (!edges.has(line)) edges.set(line, [])
            edges.get(line).push({at: from, step: 1, node: range.startContainer, offset: range.startOffset},
                {at: to, step: -1, node: range.endContainer, offset: range.endOffset})
        }
    }
    const ranges = []
    for (const list of edges.values()) {
        list.sort((a, b) => a.at - b.at || a.step - b.step)
        let depth = 0, begin
        for (const edge of list) {
            depth += edge.step
            if (edge.step === 1 && depth === 2) begin = edge
            if (edge.step === -1 && depth === 1) {
                const range = document.createRange()
                range.setStart(begin.node, begin.offset)
                range.setEnd(edge.node, edge.offset)
                ranges.push(range)
            }
        }
    }
    return ranges
}

export function paint(normal, active) {
    if (!globalThis.Highlight || !CSS.highlights) return
    const ranges = found => found.flatMap(words => words.parts.map(part => part.range))
    const drawn = [ranges(normal), overlaps([...normal, ...active]), ranges(active)]
    NAMES.forEach((name, priority) => {
        const highlight = new Highlight(...drawn[priority])
        highlight.priority = priority
        CSS.highlights.set(name, highlight)
    })
}
