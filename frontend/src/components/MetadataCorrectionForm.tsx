/** Formulaire dynamique de correction des metadata (types texte/nombre/date/booleen/liste). */
import { useEffect, useRef, useState, type FormEvent } from 'react';
import type { CategoryField } from '../types';

export function metaToInput(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  return String(value);
}

/** Conversion typée ; '' uniquement si vide (0/false préservés). Lève Error si invalide. */
export function convertFieldValue(field: CategoryField, raw: string): unknown {
  const trimmed = raw.trim();
  if (trimmed === '') {
    if (field.requis) throw new Error(`Le champ « ${field.libelle} » est requis.`);
    throw new Error(`Le champ « ${field.libelle} » est vide.`);
  }
  if (field.type === 'nombre') {
    const n = Number(trimmed);
    if (Number.isNaN(n)) throw new Error(`Le champ « ${field.libelle} » doit être un nombre.`);
    return n;
  }
  if (field.type === 'booleen') {
    if (trimmed !== 'true' && trimmed !== 'false') throw new Error(`Le champ « ${field.libelle} » doit être Oui ou Non.`);
    return trimmed === 'true';
  }
  if (field.type === 'date') {
    if (Number.isNaN(Date.parse(trimmed))) throw new Error(`Le champ « ${field.libelle} » doit être une date valide.`);
    return trimmed;
  }
  if (field.type === 'liste' && !field.options.includes(trimmed)) {
    throw new Error(`Le champ « ${field.libelle} » doit faire partie des options proposées.`);
  }
  return trimmed;
}

interface Props {
  champs: CategoryField[];
  metadata: Record<string, unknown>;
  disabled?: boolean;
  onSubmit: (values: Record<string, unknown>) => Promise<void>;
  /** Suggestions externes optionnelles (ex. futur OCR/NLP) — aucun endpoint présumé. */
  suggestions?: Array<{ field_name: string; value: unknown }>;
}

export function MetadataCorrectionForm({ champs, metadata, disabled, onSubmit, suggestions }: Props) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState<{ message: string; field?: string } | null>(null);
  const [unchanged, setUnchanged] = useState(false);
  const submitting = useRef(false);

  const prevInitRef = useRef<Record<string, string>>({});

  useEffect(() => {
    const v: Record<string, string> = {};
    for (const f of champs) v[f.nom] = metaToInput(metadata[f.nom]);
    const prevInit = prevInitRef.current;
    // Merge confirmed metadata without clobbering unsaved typing: fields the
    // user has not edited since the last initialization take the fresh value.
    setValues((current) => {
      const merged: Record<string, string> = {};
      for (const f of champs) {
        merged[f.nom] = current[f.nom] === prevInit[f.nom] ? v[f.nom] : current[f.nom];
      }
      return merged;
    });
    prevInitRef.current = v;
  }, [champs, metadata]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitting.current || disabled) return;
    setError(null);
    setUnchanged(false);
    const typed: Record<string, unknown> = {};
    for (const f of champs) {
      const raw = values[f.nom] ?? '';
      if (raw.trim() === '' && metaToInput(metadata[f.nom]) === '' && !f.requis) continue;
      try {
        const value = convertFieldValue(f, raw);
        if (!Object.is(value, metadata[f.nom])) typed[f.nom] = value;
      } catch (err) {
        setError({ message: err instanceof Error ? err.message : 'Valeur invalide.', field: f.nom });
        document.getElementById(`correction-${f.nom}`)?.focus();
        return;
      }
    }
    if (Object.keys(typed).length === 0) {
      setUnchanged(true);
      return;
    }
    submitting.current = true;
    try {
      await onSubmit(typed);
    } catch (err) {
      setError({ message: err instanceof Error ? err.message : 'Valeur invalide.' });
    } finally {
      submitting.current = false;
    }
  };

  return (
    <form onSubmit={handleSubmit} className="metadata-correction-form" noValidate>
      <h4>Corriger les métadonnées</h4>
      {error && !error.field && <div className="form-error" role="alert">{error.message}</div>}
      <div className="correction-fields">
        {champs.map(field => {
          const id = `correction-${field.nom}`;
          const suggestion = suggestions?.find(s => s.field_name === field.nom);
          const fieldError = error?.field === field.nom ? error.message : undefined;
          const changeValue = (value: string) => {
            setUnchanged(false);
            if (fieldError) setError(null);
            setValues(prev => ({ ...prev, [field.nom]: value }));
          };
          const common = {
            id,
            value: values[field.nom] ?? '',
            disabled,
            required: field.requis,
            'aria-invalid': fieldError ? true : undefined,
            'aria-describedby': fieldError ? `${id}-error` : undefined,
            onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
              changeValue(e.target.value),
          };
          return (
            <div className="form-group" key={field.nom}>
              <label htmlFor={id}>{field.libelle}{field.requis ? ' *' : ''}</label>
              {field.type === 'liste' ? (
                <select {...common}><option value="">— Choisir —</option>
                  {field.options.map(o => <option key={o} value={o}>{o}</option>)}
                </select>
              ) : field.type === 'booleen' ? (
                <select {...common}><option value="">— Choisir —</option><option value="true">Oui</option><option value="false">Non</option></select>
              ) : field.type === 'date' ? <input type="date" {...common} />
              : field.type === 'nombre' ? <input type="number" step="any" {...common} />
              : <input type="text" {...common} />}
              {fieldError && <p className="field-error" id={`${id}-error`} role="alert">{fieldError}</p>}
              {suggestion !== undefined && (
                <button type="button" className="btn btn-sm btn-secondary" disabled={disabled}
                  onClick={() => changeValue(metaToInput(suggestion.value))}>
                  Utiliser la suggestion : {String(suggestion.value)}
                </button>
              )}
            </div>
          );
        })}
      </div>
      {unchanged && <p className="form-hint" role="status">Aucune correction à enregistrer.</p>}
      <div className="modal-actions">
        <button type="submit" className="btn btn-primary" disabled={disabled}>
          {disabled ? 'Enregistrement…' : 'Enregistrer les corrections'}
        </button>
      </div>
    </form>
  );
}
