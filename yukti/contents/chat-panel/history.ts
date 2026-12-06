import type { ChatMessage } from "./types"

// Conversation history lives in chrome.storage.local, which is shared across
// tabs and survives reloads, tab closes, and browser restarts — unlike the
// per-tab sessionStorage that held the single thread before. Only the *active*
// conversation id is kept in sessionStorage, so two tabs opened at once each
// work on their own thread instead of overwriting each other.

const CONV_KEY = "yukti.conversations.v1"
const ACTIVE_KEY = "yukti.activeConv.v1"
const MAX_CONVERSATIONS = 50
const MAX_TITLE_LEN = 60

export interface Conversation {
  id: string
  title: string
  createdAt: number
  updatedAt: number
  messages: ChatMessage[]
}

export interface ConversationSummary {
  id: string
  title: string
  createdAt: number
  updatedAt: number
}

export function newConversationId(): string {
  try {
    return crypto.randomUUID()
  } catch {
    return `c-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  }
}

/** A conversation's display name — the opening line of the first user turn. */
export function deriveTitle(messages: ChatMessage[]): string {
  const firstUser = messages.find((m) => m.role === "user" && m.content.trim())
  const text = firstUser?.content.trim() || "New conversation"
  return text.length > MAX_TITLE_LEN
    ? text.slice(0, MAX_TITLE_LEN - 1) + "…"
    : text
}

export function summarize(list: Conversation[]): ConversationSummary[] {
  return list.map((c) => ({
    id: c.id,
    title: c.title,
    createdAt: c.createdAt,
    updatedAt: c.updatedAt,
  }))
}

export async function loadConversations(): Promise<Conversation[]> {
  try {
    const r = await chrome.storage.local.get([CONV_KEY])
    const list = r[CONV_KEY]
    return Array.isArray(list) ? (list as Conversation[]) : []
  } catch {
    return []
  }
}

/** Insert or update a conversation, newest first, capped at MAX_CONVERSATIONS. */
export async function saveConversation(conv: Conversation): Promise<void> {
  const list = await loadConversations()
  const next = [conv, ...list.filter((c) => c.id !== conv.id)]
    .sort((a, b) => b.updatedAt - a.updatedAt)
    .slice(0, MAX_CONVERSATIONS)
  try {
    await chrome.storage.local.set({ [CONV_KEY]: next })
  } catch {
    // Quota or unavailable — history is best-effort.
  }
}

export async function deleteConversation(id: string): Promise<void> {
  const list = await loadConversations()
  try {
    await chrome.storage.local.set({
      [CONV_KEY]: list.filter((c) => c.id !== id),
    })
  } catch {
    // ignore
  }
}

export function readActiveId(): string {
  try {
    return sessionStorage.getItem(ACTIVE_KEY) || ""
  } catch {
    return ""
  }
}

export function writeActiveId(id: string): void {
  try {
    sessionStorage.setItem(ACTIVE_KEY, id)
  } catch {
    // ignore
  }
}
