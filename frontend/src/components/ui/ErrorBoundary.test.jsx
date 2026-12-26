import React, { lazy, Suspense } from 'react'
import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import ErrorBoundary from './ErrorBoundary.jsx'

it('shows a reload option when a lazy chunk fails', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  const Broken = lazy(() => Promise.reject(new Error('chunk missing')))
  render(<ErrorBoundary><Suspense fallback="..."><Broken /></Suspense></ErrorBoundary>)
  expect(await screen.findByRole('button', { name: 'Reload' })).toBeTruthy()
})
