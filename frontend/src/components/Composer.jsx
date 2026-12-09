import { useEffect, useRef, useState } from 'react'
import { ACCEPTED_IMAGE_TYPES, MAX_IMAGE_SIZE, MAX_IMAGES } from '../lib/constants'
import { createId, formatBytes } from '../lib/format'
import { CloseIcon, ImageIcon, PaperclipIcon, SendIcon } from './Icons'

function readImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () =>
      resolve({
        id: createId(),
        name: file.name,
        size: file.size,
        src: String(reader.result),
        file,
      })
    reader.onerror = () => reject(new Error(`Lecture de « ${file.name} » impossible.`))
    reader.readAsDataURL(file)
  })
}

export default function Composer({ onSend, disabled }) {
  const [text, setText] = useState('')
  const [images, setImages] = useState([])
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const fileInputRef = useRef(null)
  const textareaRef = useRef(null)

  useEffect(() => {
    const element = textareaRef.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${Math.min(element.scrollHeight, 160)}px`
  }, [text])

  const addFiles = async (fileList) => {
    const files = Array.from(fileList || [])
    if (files.length === 0) return

    const remaining = MAX_IMAGES - images.length
    const issues = []
    if (remaining <= 0) {
      setError(`Vous pouvez joindre au maximum ${MAX_IMAGES} images.`)
      return
    }
    if (files.length > remaining) {
      issues.push(`Seules ${remaining} image(s) supplémentaire(s) peuvent être ajoutées.`)
    }

    const accepted = []
    files.slice(0, remaining).forEach((file) => {
      if (!ACCEPTED_IMAGE_TYPES.includes(file.type)) {
        issues.push(`« ${file.name} » : format non pris en charge.`)
      } else if (file.size > MAX_IMAGE_SIZE) {
        issues.push(`« ${file.name} » : taille supérieure à 5 Mo.`)
      } else {
        accepted.push(file)
      }
    })

    setError(issues.join(' '))
    if (accepted.length === 0) return

    try {
      const loaded = await Promise.all(accepted.map(readImage))
      setImages((previous) => [...previous, ...loaded].slice(0, MAX_IMAGES))
    } catch (err) {
      setError(err.message)
    }
  }

  const handleSubmit = (event) => {
    event.preventDefault()
    if (disabled || (!text.trim() && images.length === 0)) return
    onSend(text, images)
    setText('')
    setImages([])
    setError('')
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  const handleKeyDown = (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      handleSubmit(event)
    }
  }

  const canSend = !disabled && (Boolean(text.trim()) || images.length > 0)

  return (
    <div>
      <form
        onSubmit={handleSubmit}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false)
        }}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          addFiles(event.dataTransfer.files)
        }}
        className={`rounded-2xl border bg-white p-2 shadow-sm transition ${
          dragging ? 'border-teal-500 ring-2 ring-teal-500/20' : 'border-slate-200'
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp,image/gif"
          multiple
          className="hidden"
          onChange={(event) => {
            addFiles(event.target.files)
            event.target.value = ''
          }}
        />

        {error && (
          <p role="alert" className="px-2 pb-2 pt-1 text-xs text-rose-600">
            {error}
          </p>
        )}

        {images.length > 0 && (
          <div className="flex flex-wrap gap-2 px-1 pb-2 pt-1">
            {images.map((image) => (
              <div key={image.id} className="relative h-16 w-16 overflow-visible rounded-lg">
                <img
                  src={image.src}
                  alt={image.name}
                  title={`${image.name} · ${formatBytes(image.size)}`}
                  className="h-16 w-16 rounded-lg object-cover"
                />
                <button
                  type="button"
                  onClick={() => setImages((previous) => previous.filter((item) => item.id !== image.id))}
                  className="absolute -right-1.5 -top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-slate-700 text-white shadow transition hover:bg-rose-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
                  aria-label={`Retirer ${image.name}`}
                >
                  <CloseIcon className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
        )}

        <div className="flex items-end gap-1.5">
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={disabled || images.length >= MAX_IMAGES}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-slate-500 transition hover:bg-teal-50 hover:text-teal-700 disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
            title="Joindre des images"
            aria-label="Joindre des images"
          >
            {images.length > 0 ? <ImageIcon /> : <PaperclipIcon />}
          </button>

          <textarea
            ref={textareaRef}
            rows={1}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={handleKeyDown}
            onPaste={(event) => {
              const files = Array.from(event.clipboardData?.files || [])
              if (files.length > 0) {
                event.preventDefault()
                addFiles(files)
              }
            }}
            placeholder="Écrivez votre message à VirtualVet…"
            aria-label="Votre message"
            className="max-h-40 min-h-[40px] flex-1 resize-none bg-transparent px-1 py-2.5 text-[15px] leading-relaxed text-slate-800 outline-none placeholder:text-slate-400"
          />

          <button
            type="submit"
            disabled={!canSend}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-teal-700 text-white shadow-sm transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400 disabled:shadow-none focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 focus-visible:ring-offset-2"
            title="Envoyer le message"
            aria-label="Envoyer le message"
          >
            <SendIcon />
          </button>
        </div>
      </form>

      <p className="mt-2 text-center text-[11px] text-slate-400">
        Entrée pour envoyer · Maj + Entrée pour un retour à la ligne · JPG, PNG, WEBP, GIF · 5 images
        max (5 Mo chacune)
      </p>
    </div>
  )
}
