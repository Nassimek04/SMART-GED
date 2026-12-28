import { useId, useLayoutEffect, useRef, type KeyboardEvent, type ReactNode } from 'react';
import { Icon } from './Icon';

export function Modal({ title, onClose, children, wide = false, view, className }: {
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
  view?: string;
  className?: string;
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const trigger = document.activeElement;
    const overlay = dialog.current?.parentElement;
    const background = Array.from(overlay?.parentElement?.children ?? [])
      .filter(element => element !== overlay && !element.hasAttribute('inert'))
      .map(element => ({ element, hidden: element.getAttribute('aria-hidden') }));

    dialog.current?.focus();
    for (const { element } of background) {
      element.setAttribute('inert', '');
      element.setAttribute('aria-hidden', 'true');
    }
    return () => {
      for (const { element, hidden } of background) {
        element.removeAttribute('inert');
        if (hidden === null) element.removeAttribute('aria-hidden');
        else element.setAttribute('aria-hidden', hidden);
      }
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);

  useLayoutEffect(() => {
    if (view && dialog.current) {
      dialog.current.scrollTop = 0;
      dialog.current.focus({ preventScroll: true });
    }
  }, [view]);

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' && !event.defaultPrevented) {
      event.stopPropagation();
      onClose();
    }
    if (event.key !== 'Tab') return;

    const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
      'button, input, select, textarea, a[href], summary, [tabindex]',
    )).filter(control => control.tabIndex >= 0 && !control.matches(':disabled') && control.getClientRects().length > 0);
    const first = controls[0];
    const last = controls[controls.length - 1];

    if (!first) {
      event.preventDefault();
    } else if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  return (
    <div className="modal-overlay" role="presentation" onClick={event => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <div className={['modal', wide && 'modal-wide', className].filter(Boolean).join(' ')} role="dialog" aria-modal="true" aria-labelledby={titleId}
        ref={dialog} tabIndex={-1} onKeyDown={handleKeyDown}>
        <div className="modal-header">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Fermer la fenêtre">
            <Icon name="close" />
          </button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}
