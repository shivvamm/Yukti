import RobotIcon from "~components/RobotIcon"
import type { ChatMessage } from "./types"
import type { ConversationSummary } from "./history"
import MessageList from "./MessageList"
import ChatInput from "./ChatInput"
import ConversationList from "./ConversationList"

interface Props {
  messages: ChatMessage[]
  isLoading: boolean
  view: "chat" | "history"
  conversations: ConversationSummary[]
  activeId: string
  onSend: (text: string) => void
  onRegenerate: () => void
  onNew: () => void
  onToggleHistory: () => void
  onSelectConversation: (id: string) => void
  onDeleteConversation: (id: string) => void
  onSummarize: () => void
  onClose: () => void
}

export default function ChatPanel({
  messages,
  isLoading,
  view,
  conversations,
  activeId,
  onSend,
  onRegenerate,
  onNew,
  onToggleHistory,
  onSelectConversation,
  onDeleteConversation,
  onSummarize,
  onClose,
}: Props) {
  // Host pages like GitHub bind global keydown listeners (e.g. `/` opens search).
  // Stop key events at the panel boundary so the host never sees keystrokes
  // typed inside the chat. stopPropagation() is enough — we don't preventDefault,
  // so our own inputs still receive the events normally.
  const stopKey = (e: React.KeyboardEvent) => e.stopPropagation()

  const inHistory = view === "history"

  return (
    <div
      className="yk-panel"
      onKeyDown={stopKey}
      onKeyUp={stopKey}
      onKeyPress={stopKey}>
      <header className="yk-header">
        <div className="yk-brand">
          {inHistory && (
            <button
              className="yk-back"
              onClick={onToggleHistory}
              title="Back to chat"
              aria-label="Back to chat">
              ‹
            </button>
          )}
          <RobotIcon size={30} />
          <span className="yk-wordmark">{inHistory ? "History" : "Yukti"}</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6, position: "relative" }}>
          {!inHistory && (
            <>
              <button
                className="yk-action"
                onClick={onSummarize}
                disabled={isLoading}
                title="Summarize this page"
                aria-label="Summarize this page">
                Summarize
              </button>
              <button
                className="yk-action"
                onClick={onToggleHistory}
                disabled={isLoading}
                title="Conversation history"
                aria-label="Conversation history">
                History
              </button>
              <button
                className="yk-action"
                onClick={onNew}
                disabled={isLoading}
                title="New conversation"
                aria-label="New conversation">
                New
              </button>
            </>
          )}
          <button className="yk-close" onClick={onClose} aria-label="Close chat">
            ✕
          </button>
        </div>
      </header>

      {inHistory ? (
        <ConversationList
          conversations={conversations}
          activeId={activeId}
          onSelect={onSelectConversation}
          onDelete={onDeleteConversation}
        />
      ) : (
        <>
          <MessageList
            messages={messages}
            isLoading={isLoading}
            onPrompt={onSend}
            onRegenerate={onRegenerate}
          />
          <ChatInput disabled={isLoading} onSend={onSend} />
        </>
      )}
    </div>
  )
}
