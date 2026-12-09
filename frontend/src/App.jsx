import { useEffect, useState } from 'react'
import ChatHeader from './components/ChatHeader'
import Composer from './components/Composer'
import { AlertIcon, CloseIcon } from './components/Icons'
import MessageList from './components/MessageList'
import Sidebar from './components/Sidebar'
import { useChat } from './hooks/useChat'
import { isDemoMode } from './lib/api'

export default function App() {
  const chat = useChat()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return window.localStorage.getItem('virtualvet.sidebarCollapsed') === 'true'
    } catch {
      return false
    }
  })
  const [lightbox, setLightbox] = useState(null)

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === 'Escape') setLightbox(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    try {
      window.localStorage.setItem('virtualvet.sidebarCollapsed', String(sidebarCollapsed))
    } catch {
      // État conservé en mémoire si le stockage est indisponible.
    }
  }, [sidebarCollapsed])

  const closeSidebar = () => setSidebarOpen(false)
  const openSidebar = () => setSidebarOpen(true)
  const handleMenu = () => {
    if (window.matchMedia('(min-width: 1024px)').matches) {
      setSidebarCollapsed((value) => !value)
    } else {
      openSidebar()
    }
  }

  const sidebarProps = {
    conversations: chat.conversations,
    activeId: chat.activeId,
    backendHealth: chat.backendHealth,
    onSelect: (id) => {
      chat.selectConversation(id)
      closeSidebar()
    },
    onNew: () => {
      chat.newConversation()
      closeSidebar()
    },
    onDelete: chat.deleteConversation,
  }

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-[#f5f7f6] text-slate-800">
      {!sidebarCollapsed && (
        <aside className="hidden w-[300px] shrink-0 border-r border-slate-200 lg:block">
          <Sidebar {...sidebarProps} onClose={() => setSidebarCollapsed(true)} />
        </aside>
      )}

      {sidebarOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <button
            type="button"
            className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm"
            onClick={closeSidebar}
            aria-label="Fermer le menu"
          />
          <div className="absolute inset-y-0 left-0 w-[300px] max-w-[85vw] shadow-xl">
            <Sidebar {...sidebarProps} onClose={closeSidebar} />
          </div>
        </div>
      )}

      <main className="flex min-w-0 flex-1 flex-col">
        <ChatHeader
          conversation={chat.activeConversation}
          loading={chat.loading}
          demo={isDemoMode()}
          backendStatus={chat.backendHealth.status}
          onMenu={handleMenu}
          sidebarCollapsed={sidebarCollapsed}
          onClear={chat.clearActiveConversation}
        />

        {chat.error && (
          <div
            role="alert"
            className="mx-auto mt-3 flex w-full max-w-3xl items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700 sm:px-6"
          >
            <AlertIcon className="h-4 w-4 shrink-0" />
            <span className="flex-1">{chat.error}</span>
            {chat.canRetry && (
              <button
                type="button"
                onClick={chat.retryLast}
                className="rounded-md bg-rose-100 px-2.5 py-1 text-xs font-medium text-rose-800 hover:bg-rose-200"
              >
                Réessayer
              </button>
            )}
            <button
              type="button"
              onClick={chat.dismissError}
              className="rounded-md p-1 text-rose-500 hover:bg-rose-100"
              aria-label="Masquer l’erreur"
            >
              <CloseIcon className="h-4 w-4" />
            </button>
          </div>
        )}

        <MessageList
          messages={chat.activeConversation?.messages || []}
          loading={chat.loading}
          onSuggestion={(prompt) => chat.send(prompt, [])}
          onImageClick={setLightbox}
          onCancel={chat.cancel}
          onRetry={chat.retryLast}
          backendHealth={chat.backendHealth}
          onRetryHealth={chat.refreshHealth}
        />

        <div className="shrink-0 border-t border-slate-200 bg-white/95 px-3 pb-3 pt-3 backdrop-blur sm:px-6 sm:pb-4">
          <div className="mx-auto max-w-3xl">
            <Composer onSend={chat.send} disabled={chat.loading} />
            <p className="mt-2 text-center text-[11px] text-slate-400">
              VirtualVet donne des informations indicatives et ne remplace pas l’avis d’un
              vétérinaire.
            </p>
          </div>
        </div>
      </main>

      {lightbox && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/80 p-4"
          onClick={() => setLightbox(null)}
          role="presentation"
        >
          <button
            type="button"
            onClick={() => setLightbox(null)}
            className="absolute right-4 top-4 flex h-10 w-10 items-center justify-center rounded-full bg-white/10 text-white hover:bg-white/20"
            aria-label="Fermer l’image"
          >
            <CloseIcon />
          </button>
          <img
            src={lightbox.src}
            alt={lightbox.name}
            onClick={(event) => event.stopPropagation()}
            className="max-h-[85vh] max-w-[90vw] rounded-xl object-contain shadow-2xl"
          />
        </div>
      )}
    </div>
  )
}
