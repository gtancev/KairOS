import { useState } from "react";
import { Logo } from "./Icon";
import { api, Session } from "../api";

/** Sign-in, and the password change that is required at first sign-in or after a reset. */
export function Login({ session, onDone }: { session: Session | null; onDone: (s: Session) => void }) {
  const mustChange = !!session?.user?.must_change;
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [newPw, setNewPw] = useState("");
  const [newPw2, setNewPw2] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      if (mustChange) {
        if (newPw !== newPw2) throw new Error("the new passwords do not match");
        await api.changePassword(password, newPw);
        onDone(await api.me());
      } else {
        onDone(await api.login(username, password));
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page">
      <form className="panel" style={{ width: 380, maxWidth: "100%", padding: "28px 28px 22px", boxShadow: "var(--shadow-l)" }} onSubmit={submit}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 14 }}>
          <Logo size={36} />
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>KairOS</h2>
            <span className="note">the right moment for every batch</span>
          </div>
        </div>
        <p className="note" style={{ marginTop: 0 }}>
          {mustChange ? `Hello ${session?.user?.name}: please set a new password before you continue.` : "Sign in to continue."}
        </p>
        {err && <div className="banner error">{err}</div>}
        {!mustChange && (
          <label className="field">
            User name
            <input type="text" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus />
          </label>
        )}
        <label className="field">
          {mustChange ? "Current password" : "Password"}
          <input type="password" autoComplete={mustChange ? "current-password" : "current-password"} value={password}
            onChange={(e) => setPassword(e.target.value)} autoFocus={mustChange} />
        </label>
        {mustChange && (
          <>
            <label className="field">
              New password
              <input type="password" autoComplete="new-password" value={newPw} onChange={(e) => setNewPw(e.target.value)} />
            </label>
            <label className="field">
              Repeat new password
              <input type="password" autoComplete="new-password" value={newPw2} onChange={(e) => setNewPw2(e.target.value)} />
            </label>
            <p className="note">At least 10 characters, with upper- and lower-case letters and a digit.</p>
          </>
        )}
        <button className="btn primary" style={{ width: "100%", marginTop: 8 }} disabled={busy || !password || (!mustChange && !username)}>
          {busy ? "…" : mustChange ? "Set password" : "Sign in"}
        </button>
      </form>
    </div>
  );
}

/** Electronic signature: password re-entry + comment, with the meaning of the signature shown. */
export function SignDialog({ title, meaning, onSign, onCancel }: {
  title: string;
  meaning: string;
  onSign: (password: string, comment: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [password, setPassword] = useState("");
  const [comment, setComment] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await onSign(password, comment);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onCancel()}>
      <form className="panel modal" onSubmit={submit}>
        <h3>{title}</h3>
        <p className="note" style={{ marginTop: 0 }}>
          Meaning of the signature: <b>{meaning}</b>. Your name, the time and the comment are recorded in the audit trail.
        </p>
        {err && <div className="banner error">{err}</div>}
        <label className="field">
          Comment
          <input type="text" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="e.g. December plan released" autoFocus />
        </label>
        <label className="field">
          Your password
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <div className="toolbar" style={{ marginBottom: 0, justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onCancel}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !password || !comment.trim()}>
            Sign and publish
          </button>
        </div>
      </form>
    </div>
  );
}
