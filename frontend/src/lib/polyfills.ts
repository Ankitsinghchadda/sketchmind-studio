// Feature-detected polyfills per Modern Web Guidance
export function initModernWebPolyfills() {
  if (typeof window === 'undefined') return;

  // Feature-detected Popover API polyfill per Modern Web Guidance
  if (!Object.hasOwn(HTMLElement.prototype, 'popover')) {
    import('@oddbird/popover-polyfill').catch(() => {
      /* graceful degradation */
    });
  }

  // Native <input type="checkbox" switch> fallback for Chrome/Edge/Firefox
  if (!('switch' in HTMLInputElement.prototype)) {
    import('input-switch-polyfill').catch(() => {
      /* graceful fallback to styled checkbox */
    });
  }

  // Fallback for <dialog closedby="any"> light-dismiss in Safari
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    const isOutside = (e: PointerEvent, dialog: HTMLDialogElement) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const pressedMap = new WeakMap<HTMLDialogElement, boolean>();
    document.addEventListener('pointerdown', (e) => {
      const dialog = (e.target as Element | null)?.closest?.('dialog[closedby="any"]') as HTMLDialogElement | null;
      if (dialog && dialog.open) {
        pressedMap.set(dialog, isOutside(e, dialog));
      }
    });
    document.addEventListener('pointerup', (e) => {
      for (const dialog of document.querySelectorAll<HTMLDialogElement>('dialog[closedby="any"][open]')) {
        if (pressedMap.get(dialog) && isOutside(e, dialog)) {
          dialog.close('');
        }
        pressedMap.delete(dialog);
      }
    });
  }
}
