import { useId, useRef } from 'react';
import type { DocumentVersion, GedDocument } from '../types';
import { DocumentPreview, isPreviewableType } from './DocumentPreview';
import { Icon } from './Icon';

interface ReviewOriginalProps {
  document: GedDocument;
  versions: DocumentVersion[];
  selected: DocumentVersion | null;
  loading: boolean;
  onSelect: (version: DocumentVersion | null) => void;
  onDownloadVersion: (version: DocumentVersion) => void;
}

export function ReviewOriginal({
  document, versions, selected, loading, onSelect, onDownloadVersion,
}: ReviewOriginalProps) {
  const headingId = useId();
  const selector = useRef<HTMLSelectElement>(null);
  const historical = selected !== null && selected.version !== document.current_version;
  const file = historical ? selected : document.current_file;
  const version = historical ? selected.version : document.current_version;
  const historicalVersions = versions.filter(item => item.version < document.current_version);
  if (historical && !historicalVersions.some(item => item.version === version)) {
    historicalVersions.push(selected);
  }
  const download = () => {
    if (file) onDownloadVersion(file);
  };
  const previewable = document.statut === 'actif' && file &&
    isPreviewableType(file.content_type, file.filename);

  return (
    <section className="review-original" aria-labelledby={headingId}>
      <header className="review-original-header">
        <h3 id={headingId}><Icon name="file" /> Document original</h3>
        <div className="review-version-controls">
          <label>
            Version affichée
            <select
              ref={selector}
              value={historical ? String(version) : 'current'}
              onChange={event => onSelect(
                historicalVersions.find(item => String(item.version) === event.target.value) ?? null,
              )}
            >
              <option value="current">v{document.current_version} · Version courante</option>
              {historicalVersions.map(item => (
                <option key={item.version} value={item.version}>v{item.version} · Historique</option>
              ))}
            </select>
          </label>
          {file && (
            <button type="button" className="btn btn-sm btn-secondary" onClick={download}>
              Télécharger la version v{version}
            </button>
          )}
        </div>
        {loading && <p className="form-hint" role="status">Chargement des versions…</p>}
      </header>
      {historical && (
        <div className="review-version-warning">
          <p role="status">
            Vous consultez une version historique (v{version}). La version courante est v{document.current_version}.
          </p>
          <button type="button" className="btn btn-sm btn-secondary" onClick={() => {
            onSelect(null);
            selector.current?.focus();
          }}>
            Revenir à la version courante
          </button>
        </div>
      )}
      {previewable ? (
        <DocumentPreview
          key={`${document.id}:${version}`}
          documentId={document.id}
          version={version}
          filename={file.filename}
          onDownload={download}
          autoFocus={false}
        />
      ) : (
        <div className="review-preview-fallback">
          {file && <strong>{file.filename}</strong>}
          <p>{document.statut !== 'actif' ? 'Aperçu indisponible pour un document supprimé.'
            : file ? 'Aperçu indisponible pour ce format. Téléchargez la version pour la consulter.'
              : 'Aucun fichier disponible pour cette version.'}</p>
        </div>
      )}
    </section>
  );
}
