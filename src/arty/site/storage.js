(() => {
    for (const name of ["localStorage", "sessionStorage"]) {
        const items = new Map
        const methods = {
            getItem: key => items.get(String(key)) ?? null,
            setItem: (key, value) => { items.set(String(key), String(value)) },
            removeItem: key => { items.delete(String(key)) },
            clear: () => items.clear(),
            key: n => [...items.keys()][n] ?? null
        }
        const value = new Proxy({}, {
            get: (_, key) => key === "length" ? items.size : methods[key] ?? items.get(key),
            set: (_, key, value) => (items.set(String(key), String(value)), true),
            has: (_, key) => key === "length" || key in methods || items.has(key),
            deleteProperty: (_, key) => (items.delete(key), true),
            ownKeys: () => [...items.keys()],
            getOwnPropertyDescriptor: (_, key) => items.has(key) ?
                {value: items.get(key), writable: true, enumerable: true, configurable: true} : undefined
        })
        Object.defineProperty(window, name, {value, enumerable: true, configurable: true})
    }
})()
