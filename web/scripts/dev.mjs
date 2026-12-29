import { startStack } from "./stack.mjs"

const { server, close } = await startStack()
server.printUrls()
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.once(signal, () => void close())
}
