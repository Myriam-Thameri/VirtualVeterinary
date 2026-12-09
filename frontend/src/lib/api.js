import { API_TIMEOUT_MS, ENDPOINTS, isDemoMode } from './env'

export { isDemoMode }

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

function extractReply(data) {
  if (typeof data === 'string') return data
  const candidates = [
    data?.reply,
    data?.response,
    data?.answer,
    data?.content,
    data?.message?.content,
    data?.message?.text,
    data?.data?.reply,
  ]
  const reply = candidates.find((value) => typeof value === 'string' && value.trim())
  if (!reply) throw new Error('Réponse inattendue du serveur.')
  return reply
}

function normalizeMeta(rawMeta) {
  if (!rawMeta || typeof rawMeta !== 'object') return null
  return {
    route: typeof rawMeta.route === 'string' ? rawMeta.route : null,
    urgencyFlag: Boolean(rawMeta.urgency_flag),
    sources: Array.isArray(rawMeta.sources) ? rawMeta.sources.filter(Boolean) : [],
    species: typeof rawMeta.species === 'string' ? rawMeta.species : 'unknown',
    symptoms: Array.isArray(rawMeta.symptoms) ? rawMeta.symptoms.filter(Boolean) : [],
  }
}

function extractError(response, body) {
  if (body && typeof body === 'object' && !Array.isArray(body)) {
    const detail = body.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => (typeof item?.msg === 'string' ? item.msg : ''))
        .filter(Boolean)
      if (messages.length) return messages.join(', ')
    }
  }
  if (typeof body === 'string' && body.trim()) return body

  const byStatus = {
    400: 'Requête invalide.',
    413: 'Fichier trop volumineux (5 Mo maximum par image).',
    415: 'Format de fichier non pris en charge.',
    422: 'Données invalides envoyées au serveur.',
    500: 'Une erreur interne est survenue sur le serveur.',
    502: 'Le service IA est momentanément indisponible.',
    504: 'Le serveur a mis trop de temps à répondre.',
  }
  return byStatus[response.status] || `Le serveur a renvoyé une erreur (${response.status}).`
}

function demoReply(message, imageCount) {
  const text = message.toLowerCase()

  if (imageCount > 0) {
    return [
      "J'ai bien reçu votre message et les images jointes.",
      '',
      'En mode démo, je ne peux pas encore analyser réellement les photos. Une fois le backend branché, je pourrai examiner les images et vous aider à repérer, par exemple, une irritation cutanée, une boiterie ou un problème dentaire.',
      '',
      'Décrivez entre-temps ce que vous observez : depuis quand, l’appétit, le comportement et l’évolution des symptômes.',
      '',
      '⚠️ Ces informations ne remplacent pas une consultation vétérinaire.',
    ].join('\n')
  }

  if (/vomit|diarrhée|diarrhee|malade|fièvre|fievre|abattu/.test(text)) {
    return [
      'Merci pour votre description. Si votre animal vomit ou a la diarrhée, surveillez en priorité : son hydratation, son appétit, son comportement et la présence de sang.',
      '',
      'Consultez rapidement un vétérinaire si les symptômes persistent plus de 24 h, s’il est abattu, s’il refuse de boire, ou s’il s’agit d’un jeune animal ou d’un animal âgé.',
      '',
      'Pouvez-vous préciser son âge, son poids et depuis quand les symptômes ont commencé ?',
      '',
      '⚠️ Ces informations ne remplacent pas une consultation vétérinaire.',
    ].join('\n')
  }

  if (/race|chaton|chiot|identifier/.test(text)) {
    return [
      'Pour identifier une race, une photo nette de face et de profil est très utile, ainsi que l’âge, le poids et le pays d’origine.',
      '',
      'En mode démo, l’analyse d’image est simulée : joignez une photo pour voir comment l’interface gère les pièces jointes, puis branchez le backend pour obtenir une vraie identification.',
      '',
      '⚠️ L’apparence seule ne permet pas de déterminer l’origine génétique avec certitude.',
    ].join('\n')
  }

  if (/nourriture|aliment|manger|croquette|régime|regime/.test(text)) {
    return [
      'Pour évaluer une alimentation, je regarde habituellement l’âge, l’espèce, le poids, les besoins spécifiques (stérilisation, croissance, allergies) et la liste des ingrédients.',
      '',
      'Vous pouvez joindre une photo de l’emballage ou indiquer la marque et la variété. Je pourrai alors vous dire si elle semble adaptée et quoi surveiller.',
      '',
      '⚠️ En cas de suspicion d’allergie ou de trouble digestif, demandez conseil à votre vétérinaire.',
    ].join('\n')
  }

  if (/vaccin|vermifuge|stéril|steril|calendrier/.test(text)) {
    return [
      'Le calendrier de prévention dépend de l’espèce, de l’âge, du mode de vie et de la région.',
      '',
      'Par exemple, chez le chiot, les premières vaccinations se font généralement vers 6-8 semaines, avec des rappels toutes les 3 à 4 semaines jusqu’à environ 16 semaines, puis un rappel annuel ou triennal selon le vaccin.',
      '',
      'Indiquez-moi l’âge et l’espèce de votre animal pour une réponse plus précise.',
      '',
      '⚠️ Seul votre vétérinaire peut valider un protocole adapté à votre animal.',
    ].join('\n')
  }

  return [
    'Bonjour ! Je suis VirtualVet, votre assistant vétérinaire IA. Je peux vous aider à mieux comprendre les symptômes de votre animal, à préparer votre consultation ou à vérifier une information de santé.',
    '',
    'Décrivez la situation : espèce, âge, symptômes, depuis quand, et n’hésitez pas à joindre une photo. Je vous répondrai en français.',
    '',
    '⚠️ Je ne remplace pas un vétérinaire : en cas d’urgence, contactez immédiatement une clinique.',
  ].join('\n')
}

export async function checkBackendHealth({ signal } = {}) {
  if (isDemoMode()) {
    return { status: 'demo', demo: true }
  }

  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), 5_000)
  const onExternalAbort = () => controller.abort()
  if (signal) {
    if (signal.aborted) controller.abort()
    else signal.addEventListener('abort', onExternalAbort, { once: true })
  }

  try {
    const response = await fetch(ENDPOINTS.health, {
      method: 'GET',
      signal: controller.signal,
    })
    if (!response.ok) {
      return { status: 'offline', demo: false }
    }
    const data = await response.json()
    return {
      status: data?.status === 'ok' ? 'online' : 'offline',
      llmBackend: data?.llm_backend || null,
      visionBackend: data?.vision_backend || null,
      ragBackend: data?.rag_backend || null,
      demo: false,
    }
  } catch {
    return { status: 'offline', demo: false }
  } finally {
    clearTimeout(timeoutId)
    if (signal) signal.removeEventListener('abort', onExternalAbort)
  }
}

/**
 * Envoie un message au backend FastAPI en multipart/form-data.
 * Champs envoyés : message, history (JSON), conversation_id (optionnel), images (fichiers).
 * Réponse attendue (ChatResponse) : { reply, conversation_id, meta }.
 */
export async function sendChatMessage({
  message,
  images = [],
  history = [],
  conversationId,
  signal,
}) {
  if (isDemoMode()) {
    await wait(700 + Math.random() * 500)
    return {
      reply: demoReply(message, images.length),
      conversationId: conversationId || null,
      meta: null,
      demo: true,
    }
  }

  const formData = new FormData()
  formData.append('message', message)
  formData.append('history', JSON.stringify(history))
  if (conversationId) formData.append('conversation_id', conversationId)
  images.forEach((image) => {
    if (image.file) formData.append('images', image.file, image.name)
  })

  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), API_TIMEOUT_MS)
  const onExternalAbort = () => controller.abort()
  if (signal) {
    if (signal.aborted) controller.abort()
    else signal.addEventListener('abort', onExternalAbort, { once: true })
  }

  let response
  try {
    response = await fetch(ENDPOINTS.chat, {
      method: 'POST',
      body: formData,
      signal: controller.signal,
    })
  } catch (error) {
    if (error?.name === 'AbortError') {
      if (!signal?.aborted) {
        const seconds = Math.round(API_TIMEOUT_MS / 1000)
        throw new Error(`Le serveur a mis trop de temps à répondre (${seconds} s).`)
      }
      throw error
    }
    throw new Error('Impossible de contacter le serveur. Vérifiez qu’il est démarré.')
  } finally {
    clearTimeout(timeoutId)
    if (signal) signal.removeEventListener('abort', onExternalAbort)
  }

  const text = await response.text()
  let body
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = text
  }

  if (!response.ok) throw new Error(extractError(response, body))
  return {
    reply: extractReply(body),
    conversationId:
      typeof body?.conversation_id === 'string' && body.conversation_id.trim()
        ? body.conversation_id
        : conversationId || null,
    meta: normalizeMeta(body?.meta),
    demo: false,
  }
}
