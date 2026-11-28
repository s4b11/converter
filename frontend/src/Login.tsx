import { useRef, useState, type FormEvent } from 'react'
import { Eye, EyeOff, Lock } from 'lucide-react'
import { api, ApiError, session } from './api'
import { BrandMark, Icon } from './ui/icons'
import { ThemeToggle } from './ui/theme'
import { showMessage } from './ui/Toast'

export default function Login({ onSuccess }: { onSuccess: () => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [reveal, setReveal] = useState(false)
  const [busy, setBusy] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    if (!password) {
      setError('Enter your password.')
      input.current?.focus()
      return
    }
    setBusy(true)
    setError('')
    try {
      const { token } = await api.login(password)
      session.set(token)
      onSuccess()
    } catch (err) {
      if (err instanceof ApiError && err.code === 'NETWORK') {
        showMessage('Cannot reach the server. Check your connection.', 'info')
      } else {
        setError(err instanceof ApiError ? err.message : 'Sign-in failed. Try again.')
        input.current?.focus()
      }
    } finally {
      setBusy(false)
    }
  }

  const label = reveal ? 'Hide password' : 'Show password'

  return (
    <main className="auth">
      <div className="auth-top">
        <ThemeToggle />
      </div>
      <form className="form-card" method="post" noValidate onSubmit={submit} aria-busy={busy}>
        <div className="brand">
          <BrandMark size={42} />
          <span className="brand-name">Converter</span>
        </div>
        <h1 className="form-card-title">Sign in</h1>
        <div className="fields">
          <div className={`field${error ? ' invalid' : ''}`}>
            <label className="field-label" htmlFor="password">
              Password
            </label>
            <div className="control has-lead has-trail">
              <span className="lead">
                <Icon as={Lock} size={17} />
              </span>
              <input
                id="password"
                ref={input}
                type={reveal ? 'text' : 'password'}
                autoComplete="current-password"
                autoCapitalize="none"
                spellCheck={false}
                placeholder="Enter your password"
                value={password}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? 'password-error' : undefined}
                autoFocus
                onChange={(e) => {
                  setPassword(e.target.value)
                  if (error) setError('')
                }}
              />
              <button
                type="button"
                className="trail"
                aria-label={label}
                data-tip={label}
                aria-controls="password"
                onClick={() => setReveal((v) => !v)}
              >
                <Icon as={reveal ? EyeOff : Eye} size={17} />
              </button>
            </div>
            <div id="password-error" className="field-error" aria-live="polite">
              {error}
            </div>
          </div>
        </div>
        <button type="submit" className={`btn primary block${busy ? ' is-busy' : ''}`} aria-disabled={busy || undefined}>
          {busy && <span className="spinner" aria-hidden="true" />}
          Continue
        </button>
      </form>
    </main>
  )
}
