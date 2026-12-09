import { formatTime } from '../lib/format'
import { AlertIcon, AssistantAvatar, ImageIcon } from './Icons'
import MessageContent from './MessageContent'

const ROUTE_LABELS = {
  symptom_triage: 'Triage clinique',
  breed_identification: 'Identification morphologique',
  nutrition_advice: 'Conseil nutritionnel',
  info_gathering: 'Collecte d’informations',
  final_report: 'Rapport de synthèse',
}

export default function MessageBubble({ message, onImageClick, onRetry }) {
  const isUser = message.role === 'user'
  const meta = !isUser ? message.meta : null
  const routeLabel = meta?.route ? ROUTE_LABELS[meta.route] || meta.route : null

  return (
    <div className={`flex animate-message-in gap-3 ${isUser ? 'flex-row-reverse' : ''}`}>
      {!isUser && <AssistantAvatar className="mt-1 h-8 w-8" />}

      <div className={`flex min-w-0 max-w-[85%] flex-col ${isUser ? 'items-end' : 'items-start'}`}>
        <div
          className={`max-w-full rounded-2xl px-4 py-3 text-[15px] leading-relaxed shadow-sm ${
            isUser
              ? message.error
                ? 'rounded-br-md border border-rose-300 bg-teal-800/90 text-white'
                : 'rounded-br-md bg-teal-700 text-white'
              : 'rounded-bl-md border border-slate-200 bg-white text-slate-700'
          }`}
        >
          {!isUser && (routeLabel || meta?.urgencyFlag) && (
            <div className="mb-2 flex flex-wrap items-center gap-1.5">
              {routeLabel && (
                <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[11px] font-medium text-teal-800">
                  {routeLabel}
                </span>
              )}
              {meta?.urgencyFlag && (
                <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
                  Urgence potentielle
                </span>
              )}
            </div>
          )}

          {message.images.length > 0 && (
            <div className={`grid grid-cols-2 gap-2 ${message.content ? 'mb-3' : ''} sm:grid-cols-3`}>
              {message.images.map((image) => (
                <div key={image.id} className="group relative overflow-hidden rounded-xl bg-slate-100">
                  {image.src ? (
                    <button
                      type="button"
                      onClick={() => onImageClick(image)}
                      className="block h-full w-full focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
                      title={image.name}
                    >
                      <img
                        src={image.src}
                        alt={image.name}
                        className="h-28 w-28 object-cover transition-transform group-hover:scale-105"
                      />
                    </button>
                  ) : (
                    <div className="flex h-28 w-28 flex-col items-center justify-center gap-1 text-slate-400">
                      <ImageIcon className="h-6 w-6" />
                      <span className="max-w-[6rem] truncate px-1 text-center text-[10px]">
                        {image.name}
                      </span>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {message.content && <MessageContent content={message.content} />}

          {!isUser && meta?.sources?.length > 0 && (
            <div className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-400">
              Sources RAG : {meta.sources.join(', ')}
            </div>
          )}

          {message.error && (
            <div className="mt-2 flex items-center gap-2 text-xs text-rose-200">
              <AlertIcon className="h-3.5 w-3.5 shrink-0" />
              <span>Message non envoyé</span>
              {onRetry && (
                <button
                  type="button"
                  onClick={onRetry}
                  className="underline hover:text-white"
                >
                  Réessayer
                </button>
              )}
            </div>
          )}
        </div>

        <span className="mt-1 px-1 text-[11px] text-slate-400">{formatTime(message.createdAt)}</span>
      </div>
    </div>
  )
}
