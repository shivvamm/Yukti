import type { ConversationSummary } from "./history"

interface Props {
  conversations: ConversationSummary[]
  activeId: string
  onSelect: (id: string) => void
  onDelete: (id: string) => void
}

/** Compact relative timestamp: "5m ago", "3h ago", "2d ago", then a date. */
function relativeTime(ts: number): string {
  const min = Math.floor((Date.now() - ts) / 60_000)
  if (min < 1) return "just now"
  if (min < 60) return `${min}m ago`
  const hr = Math.floor(min / 60)
  if (hr < 24) return `${hr}h ago`
  const day = Math.floor(hr / 24)
  if (day < 7) return `${day}d ago`
  return new Date(ts).toLocaleDateString()
}

export default function ConversationList({
  conversations,
  activeId,
  onSelect,
  onDelete,
}: Props) {
  if (conversations.length === 0) {
    return (
      <div className="yk-history">
        <p className="yk-history-empty">
          No saved conversations yet. Start chatting and your history shows up
          here — it stays on this device.
        </p>
      </div>
    )
  }

  return (
    <div className="yk-history">
      {conversations.map((c) => (
        <div
          key={c.id}
          className={`yk-history-item ${c.id === activeId ? "is-active" : ""}`}>
          <button
            className="yk-history-open"
            onClick={() => onSelect(c.id)}
            title={c.title}>
            <span className="yk-history-title">{c.title}</span>
            <span className="yk-history-time">{relativeTime(c.updatedAt)}</span>
          </button>
          <button
            className="yk-history-del"
            title="Delete conversation"
            aria-label="Delete conversation"
            onClick={(e) => {
              e.stopPropagation()
              onDelete(c.id)
            }}>
            ×
          </button>
        </div>
      ))}
    </div>
  )
}
