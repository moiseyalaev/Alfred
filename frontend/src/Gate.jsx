import useAuth from './hooks/useAuth'
import App from './App'
import SignIn from './components/SignIn'

/** Shows the app to someone who is signed in, and a form to everyone else. */
export default function Gate() {
  const { status, error, refresh, setUser, signIn, setUp, signOut } = useAuth()

  if (!status) return error ? <SignIn.Problem message={error} onRetry={refresh} /> : null
  if (!status.user) {
    return <SignIn needsSetup={status.needs_setup} onSignIn={signIn} onSetUp={setUp} />
  }
  return (
    <App
      key={status.user.id}
      user={status.user}
      onUserChange={setUser}
      onSignOut={status.home_assistant_login ? null : signOut}
    />
  )
}
