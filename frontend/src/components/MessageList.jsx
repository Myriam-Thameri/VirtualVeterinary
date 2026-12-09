import { useEffect, useRef, useState } from 'react'
import { SUGGESTIONS } from '../lib/constants'
import { formatDay, isSameDay } from '../lib/format'
import { AssistantAvatar, PawIcon, SparklesIcon } from './Icons'
import MessageBubble from './MessageBubble'

function TypingIndicator({ onCancel }) {
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    const id = setInterval(() => setElapsed((prev) => prev + 1), 1000)
    return () => clearInterval(id)
  }, [])

  return (
    <div className="flex animate-message-in gap-3">
      <AssistantAvatar className="mt-1 h-8 w-8" />
      <div className="flex flex-col gap-1.5 rounded-2xl rounded-bl-md border border-slate-200 bg-white px-4 py-3 shadow-sm">
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1.5 py-1">
            {[0, 1, 2].map((index) => (
              <span
                key={index}
                className="typing-dot h-2 w-2 rounded-full bg-teal-600"
                style={{ animationDelay: `${index * 160}ms` }}
              />
            ))}
          </div>
          <span className="text-xs text-slate-500">
            {elapsed >= 8
              ? `Inférence IA en cours (${elapsed} s)…`
              : 'Analyse en cours…'}
          </span>
          {onCancel && (
            <button
              type="button"
              onClick={onCancel}
              className="ml-2 rounded-md px-2 py-0.5 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-700"
            >
              Annuler
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

function EmptyState({ onSuggestion, disabled, backendHealth, onRetryHealth }) {
  return (
    <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center px-2 py-10 text-center">
      <span className="mb-5 flex h-16 w-16 items-center justify-center rounded-2xl bg-teal-700 text-white shadow-lg shadow-teal-700/20">
        <PawIcon className="h-9 w-9" />
      </span>
      <h2 className="text-2xl font-semibold tracking-tight text-slate-900 sm:text-3xl">
        Bonjour, je suis VirtualVet
      </h2>
      <p className="mt-3 max-w-lg text-[15px] leading-relaxed text-slate-500">
        Votre assistant vétérinaire francophone. Décrivez la situation de votre animal, posez vos
        questions et joignez des photos pour m’aider à mieux comprendre.
      </p>

      {backendHealth?.status === 'offline' && (
        <div className="mt-5 flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
          <span>Le serveur backend semble hors ligne. Vérifiez qu’il est démarré.</span>
          {onRetryHealth && (
            <button
              type="button"
              onClick={onRetryHealth}
              className="rounded-md bg-amber-100 px-2.5 py-1 font-medium hover:bg-amber-200"
            >
              Vérifier
            </button>
          )}
        </div>
      )}

      <div className="mt-8 grid w-full gap-2 sm:grid-cols-2">
        {SUGGESTIONS.map((suggestion) => (
          <button
            key={suggestion.label}
            type="button"
            disabled={disabled}
            onClick={() => onSuggestion(suggestion.prompt)}
            className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left text-sm text-slate-600 shadow-sm transition hover:border-teal-300 hover:bg-teal-50/60 hover:text-teal-900 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
          >
            <SparklesIcon className="h-4 w-4 shrink-0 text-teal-600" />
            {suggestion.label}
          </button>
        ))}
      </div>

      <p className="mt-8 text-xs text-slate-400">
        Les réponses sont indicatives et ne remplacent pas une consultation vétérinaire.
      </p>
    </div>
  )
}

export default function MessageList({
  messages,
  loading,
  onSuggestion,
  onImageClick,
  onCancel,
  onRetry,
  backendHealth,
  onRetryHealth,
}) {
  const endRef = useRef(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, loading])

  if (messages.length === 0 && !loading) {
    return (
      <div className="chat-scroll flex-1 overflow-y-auto">
        <EmptyState
          onSuggestion={onSuggestion}
          disabled={loading}
          backendHealth={backendHealth}
          onRetryHealth={onRetryHealth}
        />
      </div>
    )
  }

  return (
    <div className="chat-scroll flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-3xl flex-col gap-5 px-4 py-6 sm:px-6">
        {messages.map((message, index) => {
          const previous = messages[index - 1]
          const showDay = !previous || !isSameDay(previous.createdAt, message.createdAt)
          return (
            <div key={message.id} className="flex flex-col gap-5">
              {showDay && (
                <div className="flex items-center gap-3 py-1">
                  <span className="h-px flex-1 bg-slate-200" />
                  <span className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
                    {formatDay(message.createdAt)}
                  </span>
                  <span className="h-px flex-1 bg-slate-200" />
                </div>
              )}
              <MessageBubble
                message={message}
                onImageClick={onImageClick}
                onRetry={message.error ? onRetry : undefined}
              />
            </div>
          )
        })}
        {loading && <TypingIndicator onCancel={onCancel} />}
        <div ref={endRef} className="h-1" />
      </div>
    </div>
  )
}
