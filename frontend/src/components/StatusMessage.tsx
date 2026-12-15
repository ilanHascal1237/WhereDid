import React from 'react'

export type StatusVariant = 'won' | 'lost' | 'info'

interface StatusMessageProps {
  variant: StatusVariant
  title: React.ReactNode
  logo?: string
  logoAlt?: string
  children?: React.ReactNode
  actions?: React.ReactNode
}

/**
 * Feedback panel after a round: correct (won), wrong (lost) or neutral
 * (info). Announced to screen readers when it appears.
 */
const StatusMessage: React.FC<StatusMessageProps> = ({
  variant,
  title,
  logo,
  logoAlt = '',
  children,
  actions,
}) => (
  <div className={`status-message ${variant}`} role="status">
    <h2>{title}</h2>
    {logo && <img className="college-logo" src={logo} alt={logoAlt} />}
    {children}
    {actions && <div className="status-actions">{actions}</div>}
  </div>
)

export default StatusMessage
