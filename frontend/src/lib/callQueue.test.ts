import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CallTimedOutError, createCallQueue } from './callQueue'

describe('createCallQueue', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('runs the next call after one that never answers runs out of time', async () => {
    const queued = createCallQueue(15_000)
    const stuck = queued(() => new Promise<string>(() => {}))
    const stuckResult = stuck.catch((error: unknown) => error)
    const expiries = vi.fn(() => Promise.resolve(['24DEC26']))
    const next = queued(expiries)

    await vi.advanceTimersByTimeAsync(14_999)
    expect(expiries).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1)
    expect(await stuckResult).toBeInstanceOf(CallTimedOutError)
    await expect(next).resolves.toEqual(['24DEC26'])
    expect(expiries).toHaveBeenCalledTimes(1)
  })

  it('runs calls one at a time, in order', async () => {
    const queued = createCallQueue(15_000)
    const order: string[] = []
    let finishFirst: () => void = () => {}
    const first = queued(
      () =>
        new Promise<void>((resolve) => {
          order.push('first started')
          finishFirst = () => {
            order.push('first finished')
            resolve()
          }
        })
    )
    const second = queued(async () => {
      order.push('second started')
    })

    await vi.advanceTimersByTimeAsync(0)
    expect(order).toEqual(['first started'])
    finishFirst()
    await first
    await second
    expect(order).toEqual(['first started', 'first finished', 'second started'])
  })

  it('gives each caller its own error and keeps the queue running', async () => {
    const queued = createCallQueue(15_000)
    const failed = queued(() => Promise.reject(new Error('refused')))
    const next = queued(() => Promise.resolve('ok'))

    await expect(failed).rejects.toThrow('refused')
    await expect(next).resolves.toBe('ok')
  })

  it('keeps the queue running when a call throws before it returns a promise', async () => {
    const queued = createCallQueue(15_000)
    const failed = queued((): Promise<string> => {
      throw new Error('bad input')
    })
    const next = queued(() => Promise.resolve('ok'))

    await expect(failed).rejects.toThrow('bad input')
    await expect(next).resolves.toBe('ok')
  })
})
