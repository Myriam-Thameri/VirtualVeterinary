import { Fragment } from 'react'

function renderInline(text, keyPrefix) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, index) => {
    const key = `${keyPrefix}-${index}`
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return (
        <strong key={key} className="font-semibold text-slate-900">
          {part.slice(2, -2)}
        </strong>
      )
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={key} className="rounded bg-slate-100 px-1 py-0.5 text-[0.9em] text-teal-800">
          {part.slice(1, -1)}
        </code>
      )
    }
    return <Fragment key={key}>{part}</Fragment>
  })
}

export default function MessageContent({ content }) {
  const blocks = []
  let listItems = []

  const flushList = () => {
    if (listItems.length === 0) return
    const items = listItems
    listItems = []
    blocks.push(
      <ul key={`list-${blocks.length}`} className="ml-5 list-disc space-y-1">
        {items.map((item, index) => (
          <li key={index}>{renderInline(item, `li-${blocks.length}-${index}`)}</li>
        ))}
      </ul>,
    )
  }

  content.split('\n').forEach((line, index) => {
    const trimmed = line.trim()
    if (/^[-*]\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^[-*]\s+/, ''))
      return
    }
    flushList()

    if (/^###\s+/.test(trimmed)) {
      blocks.push(
        <h3 key={`h3-${index}`} className="pt-1 text-sm font-semibold text-slate-900">
          {renderInline(trimmed.replace(/^###\s+/, ''), `h3-${index}`)}
        </h3>,
      )
      return
    }
    if (/^##\s+/.test(trimmed)) {
      blocks.push(
        <h2 key={`h2-${index}`} className="pt-1.5 text-[15px] font-semibold text-teal-900">
          {renderInline(trimmed.replace(/^##\s+/, ''), `h2-${index}`)}
        </h2>,
      )
      return
    }
    if (/^#\s+/.test(trimmed)) {
      blocks.push(
        <h1 key={`h1-${index}`} className="text-base font-bold text-slate-900">
          {renderInline(trimmed.replace(/^#\s+/, ''), `h1-${index}`)}
        </h1>,
      )
      return
    }
    if (/^>\s+/.test(trimmed)) {
      blocks.push(
        <blockquote
          key={`bq-${index}`}
          className="border-l-2 border-teal-400 bg-slate-50 px-3 py-1.5 text-xs italic text-slate-600"
        >
          {renderInline(trimmed.replace(/^>\s+/, ''), `bq-${index}`)}
        </blockquote>,
      )
      return
    }

    if (trimmed) {
      blocks.push(
        <p key={`p-${index}`} className="whitespace-pre-wrap">
          {renderInline(line, `p-${index}`)}
        </p>,
      )
    }
  })
  flushList()

  return <div className="space-y-2">{blocks}</div>
}
