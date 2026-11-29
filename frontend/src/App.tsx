import { useEffect, useState, type FormEvent } from "react";
import SearchForm from "./SearchForm";
import { ApiError, authenticate, authStatus, loadProfile } from "./search";
import "./style.css";

type Screen = "loading" | "setup" | "login" | "search" | "error";

export default function App() {
  const [screen, setScreen] = useState<Screen>("loading");
  const [profile, setProfile] = useState<Awaited<ReturnType<typeof loadProfile>> | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function signedOut() {
    setPassword("");
    setProfile(null);
    setError("");
    setScreen("login");
  }

  async function restore() {
    try {
      const status = await authStatus();
      if (status.signed_in) {
        setProfile(await loadProfile());
        setScreen("search");
      } else setScreen(status.setup_required ? "setup" : "login");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return signedOut();
      setError(cause instanceof Error ? cause.message : "Could not load your account.");
      setScreen("error");
    }
  }

  useEffect(() => { void restore(); }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || (screen !== "setup" && screen !== "login")) return;
    setBusy(true);
    setError("");
    try {
      await authenticate(screen, { username, password });
      setPassword("");
      await restore();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setPassword("");
        await restore();
      }
      setError(cause instanceof Error ? cause.message : "Could not sign in.");
    } finally { setBusy(false); }
  }

  return <main className="workspace">
    <header className="masthead">
      <div className="orbit-art" aria-hidden="true"><i /><i /><i /><i /></div>
      <h1>Vacancy <em>search</em></h1>
    </header>
    {screen === "search" && profile && <SearchForm {...profile} signedOut={signedOut} />}
    {(screen === "setup" || screen === "login") && <form className="search-panel account" onSubmit={submit}>
      <h2>{screen === "setup" ? "Create your local profile"  : "Sign in"}</h2>
      <label className="field-label" htmlFor="username">Username</label>
      <input id="username" required maxLength={64} autoComplete="username" autoCapitalize="none" spellCheck={false}
        value={username} onChange={e => setUsername(e.target.value)} />
      <label className="field-label" htmlFor="password">{screen === "login" ? "Password" : "Password (4 characters)"}</label>
      <input id="password" type="password" required autoComplete={screen === "login" ? "current-password" : "new-password"}
        value={password} onChange={e => setPassword(e.target.value)} />
      {screen !== "setup" && <p>Three failed attempts are allowed per day. The limit resets at local midnight.</p>}
      <button id="authenticate" disabled={busy}>{screen === "setup" ? "Create profile"  : "Sign in"}</button>
    </form>}
    {screen === "loading" && <p role="status">Loading account…</p>}
    {error && <p role="alert" className="notice error">{error}</p>}
    {screen === "error" && <button id="retry" onClick={() => { setError(""); void restore(); }}>Retry</button>}
  </main>;
}
