import { useCallback, useEffect, useRef, useState } from 'react'
import { checkBackendHealth, isDemoMode, sendChatMessage } from '../lib/api'
import { createId, titleFromMessage } from '../lib/format'
import { loadConversations, saveConversations } from '../lib/storage'

export function useChat() {
  const [conversations, setConversations] = useState(loadConversations)
  const [activeId, setActiveId] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [backendHealth, setBackendHealth] = useState(() =>
    isDemoMode() ? { status: 'demo', demo: true } : { status: 'checking', demo: false },
  )
  const [lastFailed, setLastFailed] = useState(null)
  const abortRef = useRef(null)

  const refreshHealth = useCallback(async () => {
    if (isDemoMode()) {
      setBackendHealth({ status: 'demo', demo: true })
      return
    }
    setBackendHealth((prev) => ({ ...prev, status: 'checking' }))
    const info = await checkBackendHealth()
    setBackendHealth(info)
  }, [])

  useEffect(() => {
    refreshHealth()
  }, [refreshHealth])

  useEffect(() => {
    saveConversations(conversations)
  }, [conversations])

  useEffect(() => {
    if (activeId === null && conversations.length > 0) {
      setActiveId(conversations[0].id)
    }
  }, [activeId, conversations])

  const activeConversation = conversations.find((conversation) => conversation.id === activeId) || null

  const updateMessage = useCallback((conversationId, messageId, updater) => {
    setConversations((previous) =>
      previous.map((conversation) =>
        conversation.id === conversationId
          ? {
              ...conversation,
              updatedAt: Date.now(),
              messages: conversation.messages.map((msg) =>
                msg.id === messageId ? updater(msg) : msg,
              ),
            }
          : conversation,
      ),
    )
  }, [])

  const appendMessage = useCallback((conversationId, message) => {
    setConversations((previous) =>
      previous.map((conversation) =>
        conversation.id === conversationId
          ? {
              ...conversation,
              updatedAt: Date.now(),
              messages: [...conversation.messages, message],
            }
          : conversation,
      ),
    )
  }, [])

  const executeSend = useCallback(
    async ({ conversationId, userMessageId, text, images, history }) => {
      abortRef.current?.abort()
      const controller = new AbortController()
      abortRef.current = controller

      setError(null)
      setLastFailed(null)
      setLoading(true)

      try {
        const result = await sendChatMessage({
          message: text,
          images,
          conversationId,
          history,
          signal: controller.signal,
        })
        if (!result.demo) {
          setBackendHealth((prev) => ({ ...prev, status: 'online', demo: false }))
        }
        appendMessage(conversationId, {
          id: createId(),
          role: 'assistant',
          content: result.reply,
          images: [],
          meta: result.meta,
          createdAt: Date.now(),
          error: false,
        })
      } catch (err) {
        const cancelled = err?.name === 'AbortError'
        updateMessage(conversationId, userMessageId, (msg) => ({ ...msg, error: true }))
        setLastFailed({ conversationId, messageId: userMessageId, text, images })
        if (cancelled) {
          setError('Envoi annulé.')
        } else {
          const message = err?.message || 'Une erreur est survenue lors de l’envoi du message.'
          setError(message)
          if (message.includes('Impossible de contacter le serveur')) {
            setBackendHealth((prev) => ({ ...prev, status: 'offline' }))
          }
        }
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null
        }
        setLoading(false)
      }
    },
    [appendMessage, updateMessage],
  )

  const send = useCallback(
    async (text, images = []) => {
      const content = (text || '').trim()
      if (loading || (!content && images.length === 0)) return

      const now = Date.now()
      const exists = conversations.some((conversation) => conversation.id === activeId)
      const conversationId = exists ? activeId : createId()
      const userMessageId = createId()

      const userMessage = {
        id: userMessageId,
        role: 'user',
        content,
        images,
        createdAt: now,
        error: false,
      }

      const history = (activeConversation?.messages || [])
        .filter((item) => !item.error && typeof item.content === 'string' && item.content.trim())
        .slice(-20)
        .map((item) => ({
          role: item.role,
          content: item.content,
        }))

      setConversations((previous) => {
        if (!exists) {
          return [
            {
              id: conversationId,
              title: titleFromMessage(content || 'Photos envoyées'),
              createdAt: now,
              updatedAt: now,
              messages: [userMessage],
            },
            ...previous,
          ]
        }

        return previous.map((conversation) => {
          if (conversation.id !== conversationId) return conversation
          return {
            ...conversation,
            updatedAt: now,
            title:
              conversation.messages.length === 0
                ? titleFromMessage(content || 'Photos envoyées')
                : conversation.title,
            messages: [...conversation.messages, userMessage],
          }
        })
      })

      setActiveId(conversationId)
      await executeSend({ conversationId, userMessageId, text: content, images, history })
    },
    [activeConversation, activeId, conversations, executeSend, loading],
  )

  const retryLast = useCallback(async () => {
    if (loading || !lastFailed) return
    const targetConv = conversations.find((c) => c.id === lastFailed.conversationId)
    const history = (targetConv?.messages || [])
      .filter(
        (item) =>
          item.id !== lastFailed.messageId &&
          !item.error &&
          typeof item.content === 'string' &&
          item.content.trim(),
      )
      .slice(-20)
      .map((item) => ({ role: item.role, content: item.content }))

    updateMessage(lastFailed.conversationId, lastFailed.messageId, (msg) => ({
      ...msg,
      error: false,
    }))
    await executeSend({
      conversationId: lastFailed.conversationId,
      userMessageId: lastFailed.messageId,
      text: lastFailed.text,
      images: lastFailed.images,
      history,
    })
  }, [conversations, executeSend, lastFailed, loading, updateMessage])

  const cancel = useCallback(() => {
    abortRef.current?.abort()
  }, [])

  const newConversation = useCallback(() => {
    setActiveId('draft')
    setError(null)
    setLastFailed(null)
  }, [])

  const selectConversation = useCallback((id) => {
    setActiveId(id)
    setError(null)
    setLastFailed(null)
  }, [])

  const deleteConversation = useCallback((id) => {
    setConversations((previous) => previous.filter((conversation) => conversation.id !== id))
    setActiveId((current) => (current === id ? 'draft' : current))
  }, [])

  const clearActiveConversation = useCallback(() => {
    if (!activeConversation) return
    setConversations((previous) =>
      previous.map((conversation) =>
        conversation.id === activeConversation.id
          ? { ...conversation, messages: [], title: 'Conversation', updatedAt: Date.now() }
          : conversation,
      ),
    )
    setError(null)
    setLastFailed(null)
  }, [activeConversation])

  return {
    conversations,
    activeId,
    activeConversation,
    loading,
    error,
    backendHealth,
    canRetry: Boolean(lastFailed) && !loading,
    send,
    retryLast,
    cancel,
    refreshHealth,
    newConversation,
    selectConversation,
    deleteConversation,
    clearActiveConversation,
    dismissError: () => setError(null),
  }
}
