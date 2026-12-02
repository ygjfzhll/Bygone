import { reactive } from 'vue'
import type { StarNode } from './types'

/**
 * Small message bus between the sky canvas, the header search box and the
 * editor drawer. The legacy client reached into the DOM from every handler;
 * these three reactive channels replace that without pulling in a store lib.
 */
export const bus = reactive({
  editorOpen: false,
  editRequest: null as StarNode | null,
  editSeq: 0,
  memoryRequest: null as StarNode | null,
  memorySeq: 0,
  jumpKey: '' as string,
  jumpSeq: 0,
  closeSearch: 0
})

export function openEditor(open?: boolean): void {
  bus.editorOpen = open ?? !bus.editorOpen
}

export function requestEdit(node: StarNode): void {
  bus.editRequest = node
  bus.editSeq += 1
  bus.editorOpen = true
}

export function requestMemory(node: StarNode): void {
  bus.memoryRequest = node
  bus.memorySeq += 1
}

export function jumpToStar(key: string): void {
  bus.jumpKey = key
  bus.jumpSeq += 1
}

export function closeSearchResults(): void {
  bus.closeSearch += 1
}
