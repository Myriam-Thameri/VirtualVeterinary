import { isDemoMode } from '../lib/api'
import { formatDay, isSameDay } from '../lib/format'
import { CloseIcon, PawIcon, PlusIcon, TrashIcon } from './Icons'

function conversationDate(timestamp) {
  const now = Date.now()
  if (isSameDay(timestamp, now)) return 'Aujourd’hui'
  const yesterday = now - 24 * 60 * 60 * 1000
  if (isSameDay(timestamp, yesterday)) return 'Hier'
  return new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'short' }).format(
    new Date(timestamp),
  )
}

export default function Sidebar({
  conversations,
  activeId,
  backendHealth,
  onSelect,
  onNew,
  onDelete,
  onClose,
}) {
  const sorted = [...conversations].sort((a, b) => b.updatedAt - a.updatedAt)
  const demo = isDemoMode()
  const status = backendHealth?.status

  const badgeDot = demo
    ? 'bg-amber-400'
    : status === 'online'
      ? 'bg-emerald-500'
      : status === 'offline'
        ? 'bg-rose-500'
        : 'bg-slate-400'

  const badgeText = demo
    ? 'Mode démo actif'
    : status === 'online'
      ? 'Backend connecté'
      : status === 'offline'
        ? 'Backend hors ligne'
        : 'Connexion au backend…'

  return (
    <div className="flex h-full w-full flex-col bg-white">
      <div className="flex items-center gap-3 border-b border-slate-100 px-4 py-4">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-teal-700 text-white shadow-sm">
          <PawIcon className="h-6 w-6" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-slate-900">VirtualVet</p>
          <p className="truncate text-xs text-slate-500">Assistant vétérinaire IA</p>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100"
            aria-label="Réduire le panneau des discussions"
            title="Réduire le panneau des discussions"
          >
            <CloseIcon />
          </button>
        )}
      </div>

      <div className="px-3 py-3">
        <button
          type="button"
          onClick={onNew}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-teal-700 px-3 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-teal-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 focus-visible:ring-offset-2"
        >
          <PlusIcon className="h-4 w-4" />
          Nouvelle conversation
        </button>
      </div>

      <div className="chat-scroll flex-1 overflow-y-auto px-3 pb-3">
        {sorted.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs leading-relaxed text-slate-400">
            Vos conversations apparaîtront ici.
          </p>
        ) : (
          <div className="space-y-1">
            <p className="px-2 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
              Historique
            </p>
            {sorted.map((conversation) => {
              const active = conversation.id === activeId
              return (
                <div
                  key={conversation.id}
                  className={`group flex items-center gap-1 rounded-xl px-2 transition ${
                    active ? 'bg-teal-50' : 'hover:bg-slate-50'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => onSelect(conversation.id)}
                    className={`min-w-0 flex-1 rounded-xl px-2 py-2.5 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
                      active ? 'text-teal-900' : 'text-slate-600'
                    }`}
                  >
                    <span className="block truncate text-sm font-medium">{conversation.title}</span>
                    <span className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-400">
                      <span>{conversationDate(conversation.updatedAt)}</span>
                      <span aria-hidden="true">·</span>
                      <span>
                        {conversation.messages.length} message
                        {conversation.messages.length > 1 ? 's' : ''}
                      </span>
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onDelete(conversation.id)}
                    className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-400 opacity-0 transition hover:bg-rose-50 hover:text-rose-600 focus:opacity-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 group-hover:opacity-100"
                    aria-label={`Supprimer « ${conversation.title} »`}
                    title="Supprimer la conversation"
                  >
                    <TrashIcon className="h-4 w-4" />
                  </button>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <div className="border-t border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2 text-xs text-slate-500">
          <span className={`h-2 w-2 rounded-full ${badgeDot}`} />
          {badgeText}
        </div>
        <p className="mt-1.5 text-[11px] leading-relaxed text-slate-400">
          Dernière mise à jour : {formatDay(Date.now())}
        </p>
      </div>
    </div>
  )
}
