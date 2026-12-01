/**
 * Live events from the backend, over one WebSocket: WS /api/ws.
 *
 * The whole app shares ONE socket. Components call subscribeRealtime() to get
 * messages, and useConnectionState() to know if the socket is up.
 *
 * - The socket opens when the first component subscribes.
 * - If it closes (backend stopped), it tries again after 1 s, 2 s, 4 s ... up
 *   to 10 s, until the backend is back.
 * - While it is down, components fall back to their old polling.
 *
 * This is the dashboard's channel only. Devices never connect here.
 */

import { useSyncExternalStore } from 'react'

import { API_BASE_URL } from './api'

/** One message, e.g. { type: 'reading.created', payload: {...} }. */
export type RealtimeEvent = {
  type: string
  payload: unknown
}

/** What the header badge shows. */
export type ConnectionState = 'connected' | 'connecting' | 'down'

type EventHandler = (event: RealtimeEvent) => void
type StateListener = () => void

/** http://localhost:8000 -> ws://localhost:8000/api/ws (https -> wss). */
export const REALTIME_URL = `${API_BASE_URL.replace(/^http/, 'ws')}/api/ws`

const MAX_RETRY_MS = 10_000

const handlers = new Set<EventHandler>()
const stateListeners = new Set<StateListener>()

let socket: WebSocket | null = null
let state: ConnectionState = 'connecting'
let retryMs = 1_000
let retryTimer: number | undefined
let closeTimer: number | undefined

function setState(next: ConnectionState) {
  if (next === state) return
  state = next
  for (const listener of stateListeners) listener()
}

function open() {
  retryTimer = undefined
  if (socket !== null) return

  const ws = new WebSocket(REALTIME_URL)
  socket = ws

  ws.onopen = () => {
    retryMs = 1_000 // a good connection resets the wait
    setState('connected')
  }

  ws.onmessage = (message) => {
    let event: RealtimeEvent
    try {
      event = JSON.parse(String(message.data)) as RealtimeEvent
    } catch {
      return // not JSON: ignore it
    }
    for (const handler of handlers) handler(event)
  }

  ws.onclose = () => {
    if (socket !== ws) return // an old socket we closed on purpose
    socket = null
    setState('down')
    if (!someoneListening()) return
    // Try again later, waiting a bit longer each time.
    retryTimer = window.setTimeout(open, retryMs)
    retryMs = Math.min(retryMs * 2, MAX_RETRY_MS)
  }
}

function someoneListening(): boolean {
  return handlers.size > 0 || stateListeners.size > 0
}

/** Called whenever someone starts listening. */
function start() {
  window.clearTimeout(closeTimer)
  if (socket === null && retryTimer === undefined) open()
}

/** Called whenever someone stops listening. Close when nobody is left. */
function stop() {
  if (someoneListening()) return
  // Wait a moment: React StrictMode unmounts and mounts again straight away,
  // and we do not want to close and reopen the socket for that.
  closeTimer = window.setTimeout(() => {
    if (someoneListening()) return
    window.clearTimeout(retryTimer)
    retryTimer = undefined
    const old = socket
    socket = null
    state = 'connecting' // the next subscriber starts from scratch
    old?.close()
  }, 1_000)
}

/** Start receiving messages. Returns a function that stops. */
export function subscribeRealtime(handler: EventHandler): () => void {
  handlers.add(handler)
  start()
  return () => {
    handlers.delete(handler)
    stop()
  }
}

function subscribeState(listener: StateListener): () => void {
  stateListeners.add(listener)
  start()
  return () => {
    stateListeners.delete(listener)
    stop()
  }
}

function getState(): ConnectionState {
  return state
}

/** React hook: 'connected', 'connecting' or 'down'. Re-renders when it changes. */
export function useConnectionState(): ConnectionState {
  return useSyncExternalStore(subscribeState, getState)
}