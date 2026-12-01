import { useConnectionState, type ConnectionState } from '../services/realtime'

const LOOK: Record<ConnectionState, { dot: string; text: string; label: string }> = {
  connected: { dot: 'bg-moss-500', text: 'text-ink-soft', label: 'Live' },
  connecting: {
    dot: 'bg-moss-300 animate-pulse motion-reduce:animate-none',
    text: 'text-ink-soft',
    label: 'Connecting…',
  },
  down: { dot: 'bg-clay-500', text: 'text-clay-500', label: 'Live down · retrying' },
}

/** Header badge for the dashboard WebSocket: connected, connecting or down. */
export default function LiveStatus() {
  const state = useConnectionState()
  const look = LOOK[state]

  return (
    <div
      role="status"
      aria-live="polite"
      title="Live updates over WS /api/ws"
      className="flex items-center gap-1.5 rounded-full border border-line bg-white px-3 py-1.5 text-sm"
    >
      <span aria-hidden className={`size-2 rounded-full ${look.dot}`} />
      <span className={look.text}>{look.label}</span>
    </div>
  )
}