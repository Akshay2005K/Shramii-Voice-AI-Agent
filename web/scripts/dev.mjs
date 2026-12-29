import { startStack } from "./stack.mjs"

if (process.argv.includes("--database")) process.env.SHRAMII_STORAGE = "database"

const { server, close, target } = await startStack()
console.log("  API docs: " + target + "/docs")
server.printUrls()
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.once(signal, () => void close())
}
