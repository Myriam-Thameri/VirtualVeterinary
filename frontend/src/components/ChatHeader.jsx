import { AssistantAvatar, MenuIcon, TrashIcon } from './Icons'

export default function ChatHeader({
  conversation,
  loading,
  demo,
  backendStatus,
  onMenu,
  onClear,
  sidebarCollapsed,
}) {
  const hasMessages = Boolean(conversation?.messages?.length)
  const isOffline = !demo && backendStatus === 'offline'
  const isChecking = !demo && backendStatus === 'checking'

  const statusDot = loading
    ? 'bg-amber-400'
    : isOffline
      ? 'bg-rose-500'
      : isChecking
        ? 'bg-slate-400'
        : 'bg-emerald-500'

  const statusText = loading
    ? 'VirtualVet rédige…'
    : isOffline
      ? 'Backend hors ligne'
      : isChecking
        ? 'Vérification du backend…'
        : 'Assistant vétérinaire · en ligne'

  return (
    <header className="flex h-16 shrink-0 items-center gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur sm:px-6">
      <button
        type="button"
        onClick={onMenu}
        className={`flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 ${
          sidebarCollapsed ? '' : 'lg:hidden'
        }`}
        aria-label={sidebarCollapsed ? 'Afficher le panneau des discussions' : 'Ouvrir le menu'}
        title={sidebarCollapsed ? 'Afficher le panneau des discussions' : 'Ouvrir le menu'}
      >
        <MenuIcon />
      </button>

      <AssistantAvatar className="h-9 w-9" />

      <div className="min-w-0 flex-1">
        <h1 className="truncate text-sm font-semibold text-slate-900 sm:text-base">
          {conversation?.title || 'Nouvelle conversation'}
        </h1>
        <div className="mt-0.5 flex items-center gap-1.5 text-xs text-slate-500">
          <span className={`h-1.5 w-1.5 rounded-full ${statusDot}`} />
          {statusText}
        </div>
      </div>

      {demo && (
        <span className="hidden rounded-full bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-700 sm:inline-block">
          Mode démo
        </span>
      )}

      <button
        type="button"
        onClick={onClear}
        disabled={!hasMessages}
        className="flex h-9 w-9 items-center justify-center rounded-lg text-slate-400 transition hover:bg-rose-50 hover:text-rose-600 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-slate-400"
        title="Effacer la conversation"
        aria-label="Effacer la conversation"
      >
        <TrashIcon className="h-4 w-4" />
      </button>
    </header>
  )
}
