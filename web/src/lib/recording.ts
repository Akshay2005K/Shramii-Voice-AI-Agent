// The microphone is released before the transcript request begins.
export function recordReply(language: "hi" | "en", step: string, done: (text: string) => void,
  fail: (message: string) => void, uploading: () => void, ready: () => void) {
  let recorder: MediaRecorder | undefined
  let timer: number | undefined
  const controller = new AbortController()
  const chunks: Blob[] = []

  function release() {
    window.clearTimeout(timer)
    recorder?.stream.getTracks().forEach(track => track.stop())
  }

  function cancel() {
    controller.abort()
    release()
  }

  function finish() {
    if (recorder?.state === "recording") {
      recorder.stop()
      uploading()
    }
  }

  async function upload() {
    release()
    if (controller.signal.aborted || !recorder) return
    const type = recorder.mimeType.split(";")[0]
    try {
      timer = window.setTimeout(() => { controller.abort(); fail("Transcription timed out. Try again.") }, 20000)
      const query = new URLSearchParams({ language, step })
      const response = await fetch("/api/speech/transcribe?" + query, {
        method: "POST", signal: controller.signal, body: new Blob(chunks, { type }),
      })
      const result = await response.json()
      if (!response.ok) fail(typeof result.detail === "string" ? result.detail : "Invalid recording.")
      else done(result.text)
    } catch {
      if (!controller.signal.aborted) fail("Speech server unavailable. Type a reply or retry.")
    } finally {
      window.clearTimeout(timer)
    }
  }

  async function start() {
    let stream: MediaStream | undefined
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (controller.signal.aborted) {
        stream.getTracks().forEach(track => track.stop())
        return
      }
      const mimeType = ["audio/webm", "audio/mp4", "audio/ogg"].find(t => MediaRecorder.isTypeSupported(t))
      recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 64000 })
      recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      recorder.onstop = () => void upload()
      recorder.onerror = () => {
        if (!controller.signal.aborted) fail("Recording interrupted. Please try again.")
        cancel()
      }
      recorder.start()
      ready()
      timer = window.setTimeout(finish, 20000)
    } catch {
      stream?.getTracks().forEach(track => track.stop())
      if (!controller.signal.aborted) fail("Cannot record. Check microphone permissions and input device.")
    }
  }

  void start()
  return { finish, cancel }
}
