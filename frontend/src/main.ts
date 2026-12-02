import { createApp } from 'vue'
import App from './App.vue'
import { bootstrap } from './lib/store'

// The bundled file is hashed, but an already-open tab keeps the old bundle in
// memory. Exposing the stamp makes "am I looking at the new build?" checkable.
;(window as unknown as Record<string, unknown>).__BYGONE_BUILD__ = __BUILD_STAMP__
console.info('[bygone] build ' + __BUILD_STAMP__)

createApp(App).mount('#app')

// The legacy client loaded everything on DOMContentLoaded; the Vue app starts
// the same sequence right after mount so the account gate can render at once.
void bootstrap()
