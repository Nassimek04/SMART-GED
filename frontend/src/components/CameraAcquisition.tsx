import { useEffect, useRef, useState } from 'react';
import {
  cameraFile, encodePng, MAX_CAMERA_PAGES, MAX_CAPTURE_BYTES, MAX_CAPTURE_PIXELS,
  MAX_CAPTURE_SIDE, type CapturedPage,
} from './cameraFile';

function cameraError(error: unknown) {
  const name = error && typeof error === 'object' && 'name' in error ? error.name : '';
  switch (name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return "Accès à la caméra refusé. Vérifiez les autorisations du navigateur ou importez un fichier.";
    case 'NotFoundError':
    case 'OverconstrainedError':
      return "Aucune caméra compatible n'est disponible. Essayez une autre caméra ou importez un fichier.";
    case 'NotReadableError':
    case 'AbortError':
      return "La caméra n'a pas pu démarrer. Vérifiez qu'elle n'est pas utilisée ailleurs.";
    default:
      return "Impossible d'ouvrir la caméra. Vous pouvez importer un fichier.";
  }
}

export function CameraAcquisition({
  onFile, onCancel, disabled,
}: {
  onFile: (file: File | null) => void;
  onCancel: () => void;
  disabled: boolean;
}) {
  const [device, setDevice] = useState('rear');
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [pages, setPages] = useState<CapturedPage[]>([]);
  const [retake, setRetake] = useState<number | null>(null);
  const [camera, setCamera] = useState<'idle' | 'requesting' | 'live'>('idle');
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState('');
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const session = useRef(0);
  const urls = useRef(new Set<string>());

  function stopStream() {
    session.current++;
    stream.current?.getTracks().forEach(track => track.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
  }

  useEffect(() => {
    const ownedUrls = urls.current;
    return () => {
      stopStream();
      for (const url of ownedUrls) URL.revokeObjectURL(url);
      ownedUrls.clear();
    };
  }, []);

  function stopCamera() {
    stopStream();
    setCamera('idle');
    setReady(false);
  }

  async function startCamera() {
    setError('');
    if (!window.isSecureContext) {
      setError('La caméra nécessite une connexion HTTPS ou localhost. Importez un fichier à la place.');
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("Ce navigateur ne permet pas d'accéder à une caméra. Importez un fichier à la place.");
      return;
    }
    stopCamera();
    const attempt = session.current;
    setCamera('requesting');
    try {
      const constraints = device.startsWith('device:')
        ? { deviceId: { exact: device.slice(7) } }
        : { facingMode: { ideal: device === 'rear' ? 'environment' : 'user' } };
      const obtained = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { width: { ideal: 2560 }, height: { ideal: 1920 }, ...constraints },
      });
      if (attempt !== session.current || !video.current) {
        obtained.getTracks().forEach(track => track.stop());
        return;
      }
      stream.current = obtained;
      for (const track of obtained.getVideoTracks()) {
        track.addEventListener('ended', () => {
          if (session.current !== attempt) return;
          stopCamera();
          setError('La caméra a été déconnectée. Vous pouvez la rouvrir ou importer un fichier.');
        }, { once: true });
      }
      video.current.srcObject = obtained;
      await video.current.play();
      if (attempt !== session.current) return;
      setCamera('live');
      const list = await navigator.mediaDevices.enumerateDevices().catch(() => []);
      if (attempt === session.current) setDevices(list.filter(item => item.kind === 'videoinput' && item.deviceId));
    } catch (problem) {
      if (attempt !== session.current) return;
      stopCamera();
      setError(cameraError(problem));
    }
  }

  function releasePage(page: CapturedPage) {
    URL.revokeObjectURL(page.preview);
    urls.current.delete(page.preview);
  }

  async function capture() {
    const source = video.current;
    if (!source || !ready || busy || (retake === null && pages.length >= MAX_CAMERA_PAGES)) return;
    const { videoWidth: width, videoHeight: height } = source;
    if (!width || !height || Math.max(width, height) > MAX_CAPTURE_SIDE ||
        width * height > MAX_CAPTURE_PIXELS) {
      setError('Résolution hors limite : 4 000 pixels par côté et 10 mégapixels par page. Choisissez une autre caméra.');
      return;
    }
    const attempt = session.current;
    const canvas = document.createElement('canvas');
    setBusy(true);
    setError('');
    try {
      canvas.width = width;
      canvas.height = height;
      const context = canvas.getContext('2d');
      if (!context) throw new Error("Image indisponible.");
      context.drawImage(source, 0, 0);
      const blob = await encodePng(canvas);
      if (attempt !== session.current) return;
      const total = pages.reduce((sum, page, index) => sum + (index === retake ? 0 : page.blob.size), blob.size);
      if (total > MAX_CAPTURE_BYTES) {
        setError('Les captures dépassent 20 Mio. Retirez une page avant de poursuivre.');
        return;
      }
      const preview = URL.createObjectURL(blob);
      urls.current.add(preview);
      const page = { blob, width, height, preview, rotation: 0 };
      const next = [...pages];
      if (retake === null) next.push(page);
      else {
        releasePage(next[retake]);
        next[retake] = page;
      }
      setPages(next);
      setRetake(null);
    } catch {
      if (attempt === session.current) setError('Capture impossible. Réessayez ou importez un fichier.');
    } finally {
      canvas.width = canvas.height = 0;
      setBusy(false);
    }
  }

  function move(index: number, shift: number) {
    const next = [...pages];
    [next[index], next[index + shift]] = [next[index + shift], next[index]];
    setPages(next);
  }

  async function confirm() {
    stopCamera();
    const attempt = session.current;
    setBusy(true);
    setError('');
    try {
      const file = await cameraFile(pages);
      if (session.current !== attempt) return;
      onFile(file);
      setConfirmed(true);
    } catch (problem) {
      if (session.current === attempt) {
        setError(problem instanceof Error ? problem.message : 'Création du fichier impossible.');
      }
    } finally {
      setBusy(false);
    }
  }

  const editingRetake = retake !== null;
  return (
    <section className="camera-acquisition" aria-label="Capture par caméra">
      {confirmed ? (
        <p role="status">
          {pages.length} {pages.length > 1 ? 'pages prêtes (PDF)' : 'page prête (PNG)'} à importer.
        </p>
      ) : (
        <>
          <p className="form-hint">Cadrez une page entière et vérifiez sa netteté. Jusqu’à 8 pages, 20 Mio, sans réduction de résolution.</p>
          <div className="camera-controls">
            <label>
              Caméra
              <select value={device} disabled={busy} onChange={event => {
                stopCamera();
                setDevice(event.target.value);
              }}>
                <option value="rear">Arrière (si disponible)</option>
                <option value="front">Avant (si disponible)</option>
                {devices.map((item, index) => (
                  <option key={item.deviceId} value={`device:${item.deviceId}`}>
                    {item.label || `Caméra ${index + 1}`}
                  </option>
                ))}
              </select>
            </label>
            {camera === 'idle' && (
              <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void startCamera()}>
                Ouvrir la caméra
              </button>
            )}
            {camera !== 'idle' && (
              <button type="button" className="btn btn-secondary" disabled={busy} onClick={stopCamera}>
                {camera === 'requesting' ? "Annuler l'ouverture" : 'Fermer la caméra'}
              </button>
            )}
          </div>
          {camera === 'requesting' && <p role="status">En attente de la caméra…</p>}
          <video ref={video} hidden={camera !== 'live'} autoPlay playsInline muted
            aria-label="Aperçu de la caméra" onLoadedData={() => setReady(true)} />
          {camera === 'live' && (
            <button type="button" className="btn btn-primary"
              disabled={!ready || busy || (!editingRetake && pages.length === MAX_CAMERA_PAGES)} onClick={() => void capture()}>
              {editingRetake ? `Recapturer la page ${retake + 1}` : 'Capturer une page'}
            </button>
          )}
          {editingRetake && <button type="button" className="btn btn-secondary" disabled={busy}
            onClick={() => setRetake(null)}>Annuler la reprise</button>}
        </>
      )}
      {pages.length > 0 && (
        <ol className="camera-pages" aria-label="Pages dans l’ordre d’import">
          {pages.map((page, index) => (
            <li key={page.preview}>
              <div className="camera-thumb">
                <img src={page.preview} alt={`Capture de la page ${index + 1}`}
                  style={{ transform: `rotate(${page.rotation}deg)` }} />
              </div>
              <div>
                <strong>Page {index + 1}</strong>
                {!confirmed && (
                  <div className="camera-page-actions">
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy || editingRetake}
                      aria-label={`Reprendre la page ${index + 1}`} onClick={() => setRetake(index)}>Reprendre</button>
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy || editingRetake}
                      aria-label={`Pivoter la page ${index + 1}`} onClick={() => setPages(pages.map((item, i) =>
                        i === index ? { ...item, rotation: (item.rotation + 90) % 360 } : item
                      ))}>Pivoter</button>
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy || editingRetake || index === 0}
                      aria-label={`Monter la page ${index + 1}`} onClick={() => move(index, -1)}>Monter</button>
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy || editingRetake || index === pages.length - 1}
                      aria-label={`Descendre la page ${index + 1}`} onClick={() => move(index, 1)}>Descendre</button>
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy || editingRetake}
                      aria-label={`Retirer la page ${index + 1}`} onClick={() => {
                        releasePage(page);
                        setPages(pages.filter((_, i) => i !== index));
                      }}>Retirer</button>
                  </div>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="camera-controls">
        {confirmed ? (
          <button type="button" className="btn btn-secondary" disabled={disabled} onClick={() => {
            onFile(null);
            setConfirmed(false);
          }}>Modifier les pages</button>
        ) : (
          <button type="button" className="btn btn-primary" disabled={busy || editingRetake || !pages.length}
            onClick={() => void confirm()}>{busy ? 'Préparation…' : 'Utiliser ces pages'}</button>
        )}
        <button type="button" className="btn btn-secondary" disabled={disabled} onClick={onCancel}>
          Annuler la capture
        </button>
      </div>
    </section>
  );
}
