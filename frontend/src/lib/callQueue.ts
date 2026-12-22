/**
 * A queue that runs one request at a time, where no request can hold up the
 * ones behind it for longer than a fixed time.
 *
 * Strategy Builder sends its broker requests through one queue so the server
 * sees them one at a time. A request that never got an answer used to block
 * every request queued after it for as long as the tab stayed open: the
 * Expiry list stayed empty and the page showed no error until a full reload.
 */

/** Raised to the caller whose request took longer than the queue allows. */
export class CallTimedOutError extends Error {
  constructor(timeoutMs: number) {
    super(`No answer within ${Math.round(timeoutMs / 1000)} seconds`)
    this.name = 'CallTimedOutError'
  }
}

/** Runs `call` and rejects with CallTimedOutError if it has not settled within `timeoutMs`. */
function withTimeLimit<T>(call: () => Promise<T>, timeoutMs: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new CallTimedOutError(timeoutMs)), timeoutMs)
    let pending: Promise<T>
    try {
      pending = call()
    } catch (error) {
      clearTimeout(timer)
      reject(error)
      return
    }
    pending.then(
      (value) => {
        clearTimeout(timer)
        resolve(value)
      },
      (error: unknown) => {
        clearTimeout(timer)
        reject(error)
      }
    )
  })
}

/**
 * Builds a queue: each call starts after the one before it has settled or run
 * out of time, and each caller sees its own result or error.
 *
 * @param timeoutMs - The longest one call may hold the queue.
 * @returns The function that queues a call.
 */
export function createCallQueue(timeoutMs: number): <T>(call: () => Promise<T>) => Promise<T> {
  let tail: Promise<unknown> = Promise.resolve()
  return <T>(call: () => Promise<T>): Promise<T> => {
    const run = (): Promise<T> => withTimeLimit(call, timeoutMs)
    const next = tail.then(run, run)
    // One caller's failure must not stop the next caller.
    tail = next.catch(() => undefined)
    return next
  }
}
