import React from 'react'

interface LoadingStateProps {
  label: string
  // Show a placeholder player card (Daily / Endless) or just the label.
  variant?: 'player' | 'inline'
}

/**
 * Skeleton shaped like the content that's coming, so the card doesn't jump
 * when it arrives.
 */
const LoadingState: React.FC<LoadingStateProps> = ({ label, variant = 'player' }) => (
  <div className="loading-state" role="status" aria-live="polite">
    {variant === 'player' && (
      <div className="skeleton-card" aria-hidden="true">
        <div className="skeleton skeleton-photo" />
        <div className="skeleton skeleton-line wide" />
        <div className="skeleton skeleton-chip" />
      </div>
    )}
    <p className="rung locked loading-label">{label}</p>
  </div>
)

export default LoadingState
