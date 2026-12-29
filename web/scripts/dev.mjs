import { startStack } from "./stack.mjs"

const { server, close, target } = await startStack()
console.log("  API docs: " + target + "/docs")
server.printUrls()
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.once(signal, () => void close())
}
