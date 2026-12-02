<script setup lang="ts">
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { MapData } from '../lib/types'

const props = defineProps<{
  mapData: MapData | null
  active: boolean
}>()

const container = ref<HTMLDivElement | null>(null)

let map: L.Map | null = null
let markersLayer: L.LayerGroup | null = null
let latestMapData: MapData | null = null
let frame = 0
let disposed = false

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/**
 * Mirrors the legacy renderMap(): a red birth pill plus one default marker for
 * every asset that really has coordinates, then fit the bounds of all points.
 */
function renderMap(data: MapData | null): void {
  latestMapData = data
  if (!map || !markersLayer) return
  markersLayer.clearLayers()
  if (!data) return

  const latLngs: L.LatLngTuple[] = []
  const profile = data.profile
  const birthLat = profile ? profile.birth_lat : null
  const birthLon = profile ? profile.birth_lon : null

  if (profile && birthLat !== null && birthLon !== null) {
    const birthMarker = L.marker([birthLat, birthLon], {
      icon: L.divIcon({
        className: 'birth-marker',
        html:
          '<div style="background: #f43f5e; color: white; padding: 4px 8px; border-radius: 12px; font-weight: bold; font-size: 12px; white-space: nowrap; box-shadow: 0 0 10px rgba(244,63,94,0.8);">🏠 生命起点: ' +
          escapeHtml(profile.birth_place || '出生地') +
          '</div>'
      })
    })
    birthMarker.addTo(markersLayer)
    latLngs.push([birthLat, birthLon])
  }

  if (data.assets) {
    for (const asset of data.assets) {
      const latitude = asset.latitude
      const longitude = asset.longitude
      if (latitude !== null && longitude !== null) {
        const marker = L.marker([latitude, longitude])
        marker.bindPopup(
          '<b>' +
            escapeHtml(asset.file_type) +
            '</b><br>' +
            escapeHtml(asset.shooting_time || '未知时间') +
            '<br><small>' +
            escapeHtml(asset.path) +
            '</small>'
        )
        markersLayer.addLayer(marker)
        latLngs.push([latitude, longitude])
      }
    }
  }

  if (latLngs.length > 0) {
    map.fitBounds(latLngs, { padding: [50, 50], maxZoom: 15 })
  }
}

/**
 * Leaflet cannot measure a container that is still hidden, so the map is only
 * created while the details panel is open and the container has a width.
 */
function ensureMap(): void {
  const element = container.value
  if (!element || element.clientWidth === 0) return
  if (!map) {
    map = L.map(element).setView([35.0, 105.0], 3)
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors'
    }).addTo(map)
    markersLayer = L.layerGroup().addTo(map)
  } else {
    map.invalidateSize()
  }
  if (latestMapData) renderMap(latestMapData)
}

// A details element becomes visible in the same frame as the toggle event, so
// a short, bounded retry covers layout that has not settled yet.
function scheduleEnsure(retry = 0): void {
  if (disposed) return
  cancelAnimationFrame(frame)
  frame = requestAnimationFrame(() => {
    frame = 0
    if (disposed || !props.active) return
    ensureMap()
    const element = container.value
    if (retry < 5 && (!map || !element || element.clientWidth === 0)) scheduleEnsure(retry + 1)
  })
}

watch(
  () => props.mapData,
  (data) => {
    renderMap(data)
  },
  { immediate: true }
)

watch(
  () => props.active,
  (active) => {
    if (active) scheduleEnsure()
  },
  { flush: 'post' }
)

onMounted(() => {
  if (props.active) scheduleEnsure()
})

onBeforeUnmount(() => {
  disposed = true
  if (frame) cancelAnimationFrame(frame)
  if (map) {
    map.remove()
    map = null
  }
  markersLayer = null
})
</script>

<template>
  <div id="map" ref="container"></div>
</template>
