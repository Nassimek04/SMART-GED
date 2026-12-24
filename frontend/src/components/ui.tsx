import { useId, type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactNode } from 'react';

export function Button({
  variant = 'primary', small, loading, children, className = '', type = 'button', disabled, ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'warning' | 'success';
  small?: boolean;
  loading?: boolean;
  ref?: React.Ref<HTMLButtonElement>;
}) {
  return (
    <button {...props} type={type} disabled={disabled || loading} aria-busy={loading || undefined}
      className={`btn btn-${variant}${small ? ' btn-sm' : ''} ${className}`}>
      {loading && <span className="spinner-small" aria-hidden="true" />}
      {children}
    </button>
  );
}

export function Input({
  id, label, hint, error, labelAction, 'aria-describedby': describedBy, ...props
}: InputHTMLAttributes<HTMLInputElement> & {
  label: string;
  hint?: string;
  error?: string | null;
  labelAction?: ReactNode;
}) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const description = [describedBy, hint && `${inputId}-hint`, error && `${inputId}-error`]
    .filter(Boolean).join(' ');
  return (
    <div className="form-group">
      <div className="field-label"><label htmlFor={inputId}>{label}</label>{labelAction}</div>
      <input {...props} id={inputId} aria-invalid={error ? true : props['aria-invalid']}
        aria-describedby={description || undefined} />
      {hint && <p className="form-hint" id={`${inputId}-hint`}>{hint}</p>}
      {error && <p className="field-error" id={`${inputId}-error`} role="alert">{error}</p>}
    </div>
  );
}

export function Card({ className = '', ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div {...props} className={`ui-card ${className}`} />;
}

export function PageHeader({ title, id, level = 2, children }: {
  title: string;
  id?: string;
  level?: 1 | 2;
  children?: ReactNode;
}) {
  const Heading = level === 1 ? 'h1' : 'h2';
  return <div className={`page-header page-header-${level}`}>{children}<Heading id={id}>{title}</Heading></div>;
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="empty-state">{children}</p>;
}

export function LoadingState({ children }: { children: ReactNode }) {
  return <p className="loading-state" role="status"><span className="spinner-small" aria-hidden="true" />{children}</p>;
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="error-banner">
      <span role="alert">{message}</span>
      {onRetry && <Button variant="secondary" small onClick={onRetry}>Réessayer</Button>}
    </div>
  );
}
