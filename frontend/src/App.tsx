import { useEffect, useState, type FormEvent } from "react";
import SearchForm from "./SearchForm";
import { ApiError, authenticate, authStatus, loadProfile } from "./search";
import "./style.css";

type Screen = "loading" | "setup" | "login" | "search" | "error";

export default function App() {
  const [screen, setScreen] = useState<Screen>("loading");
  const [profile, setProfile] = useState<Awaited<ReturnType<typeof loadProfile>> | null>(null);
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
    if (screen !== "setup" && screen !== "login") return;
    setBusy(true);
    setError("");
    try {
      await authenticate(screen, password);
      setPassword("");
      await restore();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) setScreen("login");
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
      <h2>{screen === "setup" ? "Set up your local account" : "Sign in"}</h2>
      <label className="field-label" htmlFor="password">{screen === "setup" ? "Create a password (exactly 4 characters)" : "Password"}</label>
      <input id="password" type="password" required pattern={screen === "setup" ? ".{4}" : undefined}
        autoComplete={screen === "setup" ? "new-password" : "current-password"}
        value={password} onChange={e => setPassword(e.target.value)} />
      <button id="authenticate" disabled={busy}>{screen === "setup" ? "Create account" : "Sign in"}</button>
    </form>}
    {screen === "loading" && <p role="status">Loading account…</p>}
    {error && <p role="alert" className="notice error">{error}</p>}
    {screen === "error" && <button id="retry" onClick={() => { setError(""); void restore(); }}>Retry</button>}
  </main>;
}
