import { createId } from './format'

const STORAGE_KEY = 'virtualvet.conversations.v1'

function sanitizeMessage(message) {
  return {
    id: message.id || createId(),
    role: message.role === 'assistant' ? 'assistant' : 'user',
    content: typeof message.content === 'string' ? message.content : '',
    createdAt: message.createdAt || Date.now(),
    error: Boolean(message.error),
    meta: message.meta && typeof message.meta === 'object' ? message.meta : null,
    images: Array.isArray(message.images)
      ? message.images.map((image) => ({
          id: image.id || createId(),
          name: image.name || 'image',
          size: image.size || 0,
          // Les images lourdes ne sont pas conservées pour éviter de saturer le stockage local.
          src: typeof image.src === 'string' && image.src.length < 400_000 ? image.src : null,
        }))
      : [],
  }
}

function sanitizeConversation(conversation) {
  return {
    id: conversation.id || createId(),
    title: typeof conversation.title === 'string' ? conversation.title : 'Conversation',
    createdAt: conversation.createdAt || Date.now(),
    updatedAt: conversation.updatedAt || Date.now(),
    messages: Array.isArray(conversation.messages)
      ? conversation.messages.map(sanitizeMessage)
      : [],
  }
}

export function loadConversations() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.map(sanitizeConversation)
  } catch {
    return []
  }
}

export function saveConversations(conversations) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(conversations.map(sanitizeConversation)))
  } catch {
    // Stockage indisponible ou plein : la session reste utilisable en mémoire.
  }
}
