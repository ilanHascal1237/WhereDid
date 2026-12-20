/*
 * WhereDid service worker: shows the daily reminder push notification and
 * opens the game when it's tapped. See docs/push-notifications.md.
 *
 * It deliberately has no fetch handler and caches nothing, so the site
 * behaves exactly as it does without it (no stale builds, no offline
 * copies to invalidate). Chrome no longer needs a fetch handler to offer
 * "Install app", and iPhone home-screen apps never did.
 */

self.addEventListener('install', () => {
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim())
})

const DEFAULT_NOTIFICATION = {
  title: 'New WhereDid Daily',
  body: "Today's mystery player is up. Where did they go to college?",
  url: '/',
  tag: 'daily',
}

// Only same-site paths are opened, whatever the payload says.
function safeUrl(url) {
  try {
    const parsed = new URL(url || '/', self.location.origin)
    return parsed.origin === self.location.origin ? parsed.href : self.location.origin + '/'
  } catch {
    return self.location.origin + '/'
  }
}

self.addEventListener('push', (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = {}
  }
  const n = { ...DEFAULT_NOTIFICATION, ...data }
  // Every push must show a notification (Safari revokes the subscription
  // after a few silent ones), so this never returns early.
  event.waitUntil(
    self.registration.showNotification(String(n.title), {
      body: String(n.body),
      tag: String(n.tag),
      icon: '/icon-192.png',
      badge: '/icon-192.png',
      data: { url: safeUrl(n.url) },
    })
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = (event.notification.data && event.notification.data.url) || self.location.origin + '/'
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      for (const client of windows) {
        if (new URL(client.url).origin === self.location.origin && 'focus' in client) {
          await client.focus()
          if ('navigate' in client) {
            try {
              await client.navigate(url)
            } catch {
              // Uncontrolled page: focusing it is enough.
            }
          }
          return
        }
      }
      await self.clients.openWindow(url)
    })()
  )
})
