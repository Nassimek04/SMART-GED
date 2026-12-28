/**
 * Aperçu sécurisé d'une version de document (Phase 2).
 *
 * Les octets sont récupérés via l'endpoint authentifié
 * ``GET /documents/{id}/versions/{version}/preview`` (jamais d'URL
 * publique ni de jeton en query string) puis rendus localement :
 * PDF.js (worker local, aucune ressource externe) pour les PDF,
 * <img> natif pour PNG/JPEG. Les transformations (zoom, rotation)
 * sont purement visuelles : le fichier GridFS d'origine n'est
 * jamais modifié.
 */
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type {
  PDFDocumentProxy,
  RenderTask,
} from 'pdfjs-dist';
import { apiClient, ApiError } from '../api/client';
import { Icon } from './Icon';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

export interface DocumentPreviewProps {
  documentId: string;
  version: number;
  filename?: string;
  /** Repli téléchargement proposé quand l'aperçu est impossible. */
  onDownload?: () => void;
  onClose?: () => void;
  autoFocus?: boolean;
}

type PreviewKind = 'pdf' | 'image' | 'unsupported';

const MAX_CANVAS_DIMENSION = 4096;
const ZOOM_STEP = 25;
const MIN_ZOOM = 25;
const MAX_ZOOM = 400;

function clampZoom(value: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, value));
}

export function DocumentPreview({
  documentId,
  version,
  filename,
  onDownload,
  onClose,
  autoFocus = true,
}: DocumentPreviewProps) {
  const [blob, setBlob] = useState<Blob | null>(null);
  const [contentType, setContentType] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (!autoFocus) return;
    const frame = requestAnimationFrame(() => headingRef.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [autoFocus, documentId, version]);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError(null);
    setBlob(null);
    apiClient
      .previewDocumentVersion(documentId, version, controller.signal)
      .then((result) => {
        if (cancelled) return;
        setBlob(result.blob);
        setContentType(result.contentType);
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoading(false);
        if (err instanceof ApiError && err.status === 415) {
          setError(
            "L'aperçu n'est pas pris en charge pour ce format. " +
              'Vous pouvez télécharger le fichier pour le consulter.'
          );
        } else if (err instanceof ApiError && err.status === 404) {
          setError(
            'Aperçu indisponible : document ou version introuvable.'
          );
        } else {
          setError(
            "Impossible de charger l'aperçu de ce fichier. " +
              'Vous pouvez le télécharger pour le consulter.'
          );
        }
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [documentId, version]);

  const kind: PreviewKind =
    contentType === 'application/pdf'
      ? 'pdf'
      : contentType === 'image/png' || contentType === 'image/jpeg'
        ? 'image'
        : 'unsupported';

  return (
    <section
      className="document-preview"
      aria-label="Aperçu du document"
    >
      <div className="document-preview-heading">
        <h3 ref={headingRef} tabIndex={-1}>
          Aperçu — v{version}
          {filename ? ` · ${filename}` : ''}
        </h3>
        {onClose && (
          <button
            type="button"
            className="btn btn-sm btn-secondary"
            onClick={onClose}
          >
            Masquer l’aperçu
          </button>
        )}
      </div>

      {loading && (
        <p className="loading-state" role="status">
          <span className="spinner-small" aria-hidden="true" />
          Chargement de l’aperçu…
        </p>
      )}

      {!loading && error && (
        <div className="document-preview-error">
          <p role="alert">
            <Icon name="alert" /> {error}
          </p>
          {onDownload && (
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={onDownload}
            >
              Télécharger le fichier
            </button>
          )}
        </div>
      )}

      {!loading && !error && blob && kind === 'unsupported' && (
        <div className="document-preview-error">
          <p role="status">
            L’aperçu n’est pas pris en charge pour ce format. Vous
            pouvez télécharger le fichier pour le consulter.
          </p>
          {onDownload && (
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={onDownload}
            >
              Télécharger le fichier
            </button>
          )}
        </div>
      )}

      {!loading && !error && blob && kind === 'image' && (
        <ImagePreview
          blob={blob}
          filename={filename || 'Image prévisualisée'}
          onDownload={onDownload}
        />
      )}

      {!loading && !error && blob && kind === 'pdf' && (
        <PdfPreview blob={blob} onDownload={onDownload} />
      )}
    </section>
  );
}

function ImagePreview({
  blob,
  filename,
  onDownload,
}: {
  blob: Blob;
  filename: string;
  onDownload?: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [decodeFailed, setDecodeFailed] = useState(false);
  const [aspectRatio, setAspectRatio] = useState<number | null>(null);
  const [rotation, setRotation] = useState(0);
  // null = ajusté au conteneur ; sinon pourcentage de la largeur.
  const [zoomPct, setZoomPct] = useState<number | null>(null);

  useEffect(() => {
    const objectUrl = URL.createObjectURL(blob);
    setDecodeFailed(false);
    setAspectRatio(null);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [blob]);

  if (decodeFailed) {
    return (
      <div className="document-preview-error">
        <p role="alert">Impossible d’afficher cette image.</p>
        {onDownload && (
          <button type="button" className="btn btn-sm btn-secondary" onClick={onDownload}>
            Télécharger le fichier
          </button>
        )}
      </div>
    );
  }

  const currentZoom = zoomPct ?? 100;
  const sideways = rotation % 180 !== 0;
  const zoomIn = () => setZoomPct(clampZoom(currentZoom + ZOOM_STEP));
  const zoomOut = () => setZoomPct(clampZoom(currentZoom - ZOOM_STEP));
  const resetView = () => {
    setZoomPct(null);
    setRotation(0);
  };

  return (
    <div>
      <div className="preview-toolbar" role="toolbar" aria-label="Contrôles de l’aperçu image">
        <button type="button" className="btn btn-sm btn-secondary" onClick={zoomOut} aria-label="Dézoomer">
          − Zoom
        </button>
        <button type="button" className="btn btn-sm btn-secondary" onClick={zoomIn} aria-label="Zoomer">
          + Zoom
        </button>
        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => setRotation((r) => (r + 90) % 360)}
          aria-label="Pivoter de 90 degrés"
        >
          Pivoter
        </button>
        <button type="button" className="btn btn-sm btn-secondary" onClick={resetView}>
          Réinitialiser la vue
        </button>
        <span aria-live="polite">
          {zoomPct === null ? 'Ajusté au conteneur' : `${zoomPct} %`}
        </span>
      </div>
      <div className="preview-image-scroll">
        {url && (
          <div
            className="preview-image-stage"
            style={{
              width: `${currentZoom}%`,
              aspectRatio: aspectRatio ? (sideways ? 1 / aspectRatio : aspectRatio) : undefined,
            }}
          >
            <img
              src={url}
              alt={filename}
              onError={() => setDecodeFailed(true)}
              onLoad={({ currentTarget }) => {
                const { naturalWidth, naturalHeight } = currentTarget;
                if (naturalWidth && naturalHeight) setAspectRatio(naturalWidth / naturalHeight);
              }}
              className="preview-image"
              style={{
                width: `${sideways && aspectRatio ? 100 * aspectRatio : 100}%`,
                transform: aspectRatio ? `translate(-50%, -50%) rotate(${rotation}deg)` : undefined,
                position: aspectRatio ? 'absolute' : undefined,
              }}
            />
          </div>
        )}
      </div>
    </div>
  );
}

function PdfPreview({
  blob,
  onDownload,
}: {
  blob: Blob;
  onDownload?: () => void;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [totalPages, setTotalPages] = useState(0);
  const [pageNum, setPageNum] = useState(1);
  const [pageInput, setPageInput] = useState('1');
  const [rotation, setRotation] = useState(0);
  const [fitWidth, setFitWidth] = useState(true);
  const [zoomPct, setZoomPct] = useState(100);
  const [containerWidth, setContainerWidth] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Chargement du document (PDF.js local, worker bundlé, aucun CDN).
  useEffect(() => {
    let cancelled = false;
    let loadingTask: { promise: Promise<PDFDocumentProxy>; destroy: () => Promise<void> } | null =
      null;
    setLoading(true);
    setError(null);
    setPdfDoc(null);
    setTotalPages(0);
    setPageNum(1);
    setPageInput('1');
    setRotation(0);

    (async () => {
      try {
        const pdfjs = await import('pdfjs-dist');
        const data = new Uint8Array(await blob.arrayBuffer());
        if (cancelled) return;
        pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
        loadingTask = pdfjs.getDocument({
          data,
          disableAutoFetch: true,
          enableXfa: false,
          useWorkerFetch: false,
          stopAtErrors: true,
          // Borne mémoire par image du document.
          maxImageSize: 16_777_216,
        });
        const doc = await loadingTask.promise;
        if (cancelled) return;
        setPdfDoc(doc);
        setTotalPages(doc.numPages);
        setLoading(false);
      } catch {
        if (!cancelled) {
          setError(
            'Impossible d’afficher ce PDF. Vous pouvez le télécharger ' +
              'pour le consulter dans un lecteur externe.'
          );
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
      if (loadingTask) {
        void loadingTask.destroy().catch(() => undefined);
      }
    };
  }, [blob]);

  useEffect(() => {
    const container = containerRef.current;
    if (!pdfDoc || !container || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => setContainerWidth(container.clientWidth));
    observer.observe(container);
    return () => observer.disconnect();
  }, [pdfDoc]);

  // Rendu de la seule page courante, annulé dès qu'un nouveau rendu
  // démarre ou que le composant est démonté.
  useEffect(() => {
    if (!pdfDoc || !canvasRef.current) return;
    let cancelled = false;
    let renderTask: RenderTask | null = null;

    (async () => {
      try {
        const pdfjs = await import('pdfjs-dist');
        const page = await pdfDoc.getPage(pageNum);
        if (cancelled) return;
        const rotationDeg =
          ((page.rotate ?? 0) + rotation) % 360;
        const base = page.getViewport({ scale: 1, rotation: rotationDeg });
        const width = containerWidth || containerRef.current?.clientWidth || 800;
        const fitScale = width / base.width;
        const effectiveScale = fitWidth
          ? fitScale
          : fitScale * (zoomPct / 100);
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        let viewport = page.getViewport({
          scale: effectiveScale * dpr,
          rotation: rotationDeg,
        });
        // Bornage mémoire : aucune dimension du canvas ne dépasse le cap.
        const cap = Math.max(
          viewport.width / MAX_CANVAS_DIMENSION,
          viewport.height / MAX_CANVAS_DIMENSION,
          1
        );
        if (cap > 1) {
          viewport = page.getViewport({
            scale: (effectiveScale * dpr) / cap,
            rotation: rotationDeg,
          });
        }
        const canvas = canvasRef.current;
        if (!canvas || cancelled) return;
        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        canvas.style.width = `${viewport.width / dpr}px`;
        canvas.style.height = `${viewport.height / dpr}px`;
        renderTask = page.render({
          canvas,
          viewport,
          annotationMode: pdfjs.AnnotationMode.DISABLE,
        });
        await renderTask.promise;
      } catch (err) {
        // Annulations volontaires (navigation/démontage) : silencieuses.
        const name = (err as { name?: string } | null)?.name;
        if (!cancelled && name !== 'RenderingCancelledException') {
          setError(
            'Impossible d’afficher cette page du PDF. Vous pouvez ' +
              'télécharger le fichier pour le consulter.'
          );
        }
      }
    })();

    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [pdfDoc, pageNum, rotation, fitWidth, zoomPct, containerWidth]);

  const goToPage = (target: number) => {
    const clamped = Math.min(Math.max(1, target), Math.max(1, totalPages));
    setPageNum(clamped);
    setPageInput(String(clamped));
  };

  const submitPage = (event: FormEvent) => {
    event.preventDefault();
    const parsed = Number.parseInt(pageInput, 10);
    if (!Number.isNaN(parsed)) goToPage(parsed);
    else setPageInput(String(pageNum));
  };

  const zoomBy = (delta: number) => {
    const base = fitWidth ? 100 : zoomPct;
    setZoomPct(clampZoom(base + delta));
    setFitWidth(false);
  };

  return (
    <div>
      <div
        className="preview-toolbar"
        role="toolbar"
        aria-label="Contrôles de l’aperçu PDF"
      >
        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => goToPage(pageNum - 1)}
          disabled={pageNum <= 1}
          aria-label="Page précédente"
        >
          ← Précédente
        </button>
        <form onSubmit={submitPage} className="preview-page-form">
          <label htmlFor="preview-page-input">Page</label>
          <input
            id="preview-page-input"
            type="number"
            min={1}
            max={totalPages || 1}
            value={pageInput}
            onChange={(e) => setPageInput(e.target.value)}
            aria-label="Numéro de page"
          />
        </form>
        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => goToPage(pageNum + 1)}
          disabled={totalPages === 0 || pageNum >= totalPages}
          aria-label="Page suivante"
        >
          Suivante →
        </button>
        <span aria-live="polite">
          Page {pageNum} sur {totalPages || '—'}
        </span>
        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => zoomBy(ZOOM_STEP)}
          aria-label="Zoomer"
        >
          + Zoom
        </button>
        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => zoomBy(-ZOOM_STEP)}
          aria-label="Dézoomer"
        >
          − Zoom
        </button>
        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => setFitWidth(true)}
          aria-label="Ajuster à la largeur"
          aria-pressed={fitWidth}
        >
          Ajuster à la largeur
        </button>
        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => setRotation((r) => (r + 90) % 360)}
          aria-label="Pivoter de 90 degrés"
        >
          Pivoter
        </button>
        {!fitWidth && (
          <span aria-live="polite">{zoomPct} %</span>
        )}
      </div>

      {loading && (
        <p className="loading-state" role="status">
          <span className="spinner-small" aria-hidden="true" />
          Chargement du PDF…
        </p>
      )}

      {error && (
        <div className="document-preview-error">
          <p role="alert">
            <Icon name="alert" /> {error}
          </p>
          {onDownload && (
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={onDownload}
            >
              Télécharger le fichier
            </button>
          )}
        </div>
      )}

      <div ref={containerRef} className="preview-pdf-scroll">
        <canvas
          ref={canvasRef}
          className="preview-pdf-canvas"
          aria-label={`Page ${pageNum} du document PDF`}
        />
      </div>
    </div>
  );
}

export function isPreviewableType(
  contentType: string | null | undefined,
  filename: string | null | undefined
): boolean {
  const type = (contentType || '').trim().toLowerCase();
  if (
    type === 'application/pdf' ||
    type === 'image/png' ||
    type === 'image/jpeg'
  ) {
    return true;
  }
  const name = (filename || '').toLowerCase();
  return /\.(pdf|png|jpg|jpeg)$/.test(name);
}
