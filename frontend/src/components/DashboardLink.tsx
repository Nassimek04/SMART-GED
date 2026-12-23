import { Link } from 'react-router-dom';
import { Icon, type IconName } from './Icon';

export function DashboardLink({ to, icon, title, description, action }: {
  to: string;
  icon: IconName;
  title: string;
  description: string;
  action: string;
}) {
  return (
    <Link to={to} className="nav-card">
      <span className="tile-icon"><Icon name={icon} /></span>
      <span className="nav-card-title">{title}</span>
      <span className="nav-card-desc">{description}</span>
      <span className="nav-card-cta">{action} <Icon name="arrow" /></span>
    </Link>
  );
}
